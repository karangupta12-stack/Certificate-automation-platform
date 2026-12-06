"""Session-bound, single-use Google authentication and Gmail consent."""
import base64
import hashlib
import hmac
import secrets
import time
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.cache import never_cache
from google.auth.transport.requests import Request
from google.oauth2.id_token import verify_oauth2_token
from google_auth_oauthlib.flow import Flow
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken

from .models import GoogleIdentity, GoogleOAuthAttempt, MailSettings
from .display_names import email_prefix_name

GMAIL_SCOPE = 'https://www.googleapis.com/auth/gmail.send'
EMAIL_SCOPE = 'https://www.googleapis.com/auth/userinfo.email'
PROFILE_SCOPE = 'https://www.googleapis.com/auth/userinfo.profile'


def oauth_error(request, message):
    template = 'notification_error.html' if request.user.is_authenticated else 'login.html'
    return render(request, template, {'error': message}, status=400)


def make_flow(attempt):
    return Flow.from_client_config({'web': {
        'client_id': settings.GOOGLE_CLIENT_ID,
        'client_secret': settings.GOOGLE_CLIENT_SECRET,
        'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
        'token_uri': 'https://oauth2.googleapis.com/token',
    }}, scopes=attempt['scopes'], redirect_uri=settings.GOOGLE_REDIRECT_URI,
        code_verifier=attempt['verifier'])


def begin(request, purpose, *, api=False):
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        return oauth_error(request, 'Google sign-in is not configured yet.')
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    attempt = {
        'state': state, 'verifier': verifier, 'nonce': secrets.token_urlsafe(32),
        'created': time.time(), 'purpose': purpose, 'api': api,
        'user_id': request.user.pk if request.user.is_authenticated else None,
        'scopes': (['openid', EMAIL_SCOPE, PROFILE_SCOPE, GMAIL_SCOPE]
                   if purpose == 'login' else ['openid', EMAIL_SCOPE, GMAIL_SCOPE]),
    }
    old = request.session.pop('google_oauth', None)
    if old:
        GoogleOAuthAttempt.objects.filter(state_digest=hashlib.sha256(old['state'].encode()).hexdigest()).delete()
    GoogleOAuthAttempt.objects.filter(created_at__lt=timezone.now() - timedelta(minutes=10)).delete()
    GoogleOAuthAttempt.objects.create(state_digest=hashlib.sha256(state.encode()).hexdigest())
    request.session['google_oauth'] = attempt
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    url, _ = make_flow(attempt).authorization_url(
        state=state, nonce=attempt['nonce'], code_challenge=challenge,
        code_challenge_method='S256', access_type='offline', prompt='consent',
    )
    return JsonResponse({'authorization_url': url}) if api else redirect(url)


@require_GET
def google_login(request):
    return begin(request, 'login')


@require_GET
@login_required
def google_connect(request):
    return begin(request, 'connect')


def resolve_identity(claims):
    subject = claims.get('sub')
    if not isinstance(subject, str) or not subject:
        raise ValueError('Missing identity')
    with transaction.atomic():
        given = str(claims.get('given_name') or '').strip()[:150]
        family = str(claims.get('family_name') or '').strip()[:150]
        email = str(claims.get('email') or '').strip().lower()
        first = given or email_prefix_name(email)
        identity = GoogleIdentity.objects.select_related('user').filter(subject=subject).first()
        if identity:
            user = identity.user
        else:
            verified = claims.get('email_verified') is True
            matches = list(get_user_model().objects.select_for_update().filter(email__iexact=email)[:2]) if verified and email else []
            if len(matches) > 1:
                raise ValueError('Ambiguous account')
            if matches:
                user = matches[0]
            else:
                # Unverified addresses must never become password-reset identities.
                user = get_user_model().objects.create_user(
                    username='google_' + secrets.token_hex(16),
                    email=email if verified else '', password=None,
                    first_name=first, last_name=family,
                )
            GoogleIdentity.objects.create(subject=subject, user=user)
        if not user.is_active:
            raise ValueError('Inactive account')
        fields = []
        if not user.first_name and first:
            user.first_name = first
            fields.append('first_name')
        if not user.last_name and family:
            user.last_name = family
            fields.append('last_name')
        if fields:
            user.save(update_fields=fields)
        return user


@require_GET
@never_cache
def google_callback(request):
    attempt = request.session.pop('google_oauth', None)
    state = request.GET.get('state', '')
    if not attempt:
        return oauth_error(request, 'Invalid or expired Google sign-in state.')
    valid_state = hmac.compare_digest(state.encode(), attempt['state'].encode())
    digest = hashlib.sha256(attempt['state'].encode()).hexdigest()
    # A database claim also prevents concurrent callback replay across workers.
    claimed, _ = GoogleOAuthAttempt.objects.filter(state_digest=digest).delete()
    current_user = request.user.pk if request.user.is_authenticated else None
    if (not valid_state or not claimed or time.time() - attempt['created'] > 600
            or current_user != attempt['user_id'] or not request.GET.get('code')
            or request.GET.get('error')):
        return oauth_error(request, 'Invalid or expired Google sign-in state.')
    try:
        flow = make_flow(attempt)
        flow.fetch_token(code=request.GET['code'])
        credentials = flow.credentials
        claims = verify_oauth2_token(credentials.id_token, Request(), settings.GOOGLE_CLIENT_ID)
        nonce = claims.get('nonce', '')
        if not isinstance(nonce, str) or not hmac.compare_digest(nonce.encode(), attempt['nonce'].encode()):
            raise ValueError('Invalid nonce')
        if attempt['purpose'] == 'connect':
            if not request.user.is_authenticated or claims.get('email_verified') is not True:
                raise ValueError('Verified account required')
            granted = credentials.granted_scopes or credentials.scopes or []
            if GMAIL_SCOPE not in granted or not credentials.refresh_token or not claims.get('email'):
                raise ValueError('Gmail consent required')
            with transaction.atomic():
                mail, _ = MailSettings.objects.get_or_create(user=request.user)
                mail.set_google_refresh_token(credentials.refresh_token)
                mail.auth_method = 'oauth'
                mail.email_user = claims['email'].strip().lower()
                mail.save()
            request.session.pop('google_onboarding_dismissed', None)
            if attempt['api']:
                return JsonResponse({'connected': True})
            messages.success(request, 'Google connected. You can send with Gmail now.')
            return redirect('settings_page')
        user = resolve_identity(claims)
        login(request, user, backend='django.contrib.auth.backends.ModelBackend')
        granted = credentials.granted_scopes
        if granted is None:
            granted = credentials.scopes or []
        if (claims.get('email_verified') is True and claims.get('email')
                and GMAIL_SCOPE in granted and credentials.refresh_token):
            with transaction.atomic():
                mail, _ = MailSettings.objects.get_or_create(user=user)
                mail.set_google_refresh_token(credentials.refresh_token)
                mail.auth_method = 'oauth'
                mail.email_user = claims['email'].strip().lower()
                mail.save()
            request.session.pop('google_onboarding_dismissed', None)
        if attempt['api']:
            refresh = RefreshToken.for_user(user)
            return JsonResponse({'refresh': str(refresh), 'access': str(refresh.access_token)})
        return redirect('dashboard')
    except Exception:
        # Provider exceptions can contain authorization codes, tokens and secrets.
        return oauth_error(request, 'Google authorization failed. Please try again or reconnect in Settings.')


@require_POST
@login_required
def google_disconnect(request):
    MailSettings.objects.filter(user=request.user).update(google_refresh_token='', auth_method='smtp')
    messages.success(request, 'Google disconnected. Configure SMTP to continue sending.')
    return redirect('settings_page')


@require_POST
@login_required
def dismiss_google_onboarding(request):
    request.session['google_onboarding_dismissed'] = True
    return redirect('dashboard')


class GoogleLoginAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = [SessionAuthentication, JWTAuthentication]

    def get(self, request):
        return begin(request, 'login', api=True)


class GoogleConnectAPIView(GoogleLoginAPIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Bind the JWT owner to the browser session used for the callback.
        login(request._request, request.user, backend='django.contrib.auth.backends.ModelBackend')
        return begin(request, 'connect', api=True)


class GoogleCallbackAPIView(GoogleLoginAPIView):
    def get(self, request):
        return google_callback(request._request)


class GoogleDisconnectAPIView(GoogleConnectAPIView):
    def get(self, request):
        return JsonResponse({'detail': 'Use POST.'}, status=405)

    def post(self, request):
        MailSettings.objects.filter(user=request.user).update(google_refresh_token='', auth_method='smtp')
        return JsonResponse({'connected': False})
