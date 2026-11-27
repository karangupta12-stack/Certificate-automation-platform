import hashlib
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.views import (
    PasswordResetConfirmView as DjangoPasswordResetConfirmView,
    PasswordResetView as DjangoPasswordResetView,
)
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from rest_framework.throttling import SimpleRateThrottle
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken


PASSWORD_RESET_MESSAGE = (
    'If an account exists for the email address, a password reset link has been sent.'
)
PASSWORD_RESET_THROTTLE_MESSAGE = (
    'Too many password reset requests. Please try again later.'
)
PASSWORD_RESET_INVALID_MESSAGE = 'Invalid or expired reset link.'


def blacklist_user_refresh_tokens(user):
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def _consume_template_reset_limit(kind, value):
    digest = hashlib.sha256(value.encode('utf-8')).hexdigest()
    key = f'password-reset-template:{kind}:{digest}'
    if cache.add(key, 1, timeout=3600):
        return True
    try:
        return cache.incr(key) <= 5
    except ValueError:
        return cache.add(key, 1, timeout=3600)


class SitePasswordResetForm(PasswordResetForm):
    def save(self, *args, **kwargs):
        site_url = urlsplit(settings.SITE_URL)
        if not site_url.scheme or not site_url.netloc:
            raise ImproperlyConfigured('SITE_URL must be an absolute URL.')
        kwargs.update(
            domain_override=site_url.netloc,
            use_https=site_url.scheme.lower() == 'https',
            request=None,
            from_email=settings.DEFAULT_FROM_EMAIL,
        )
        return super().save(*args, **kwargs)


class RateLimitedPasswordResetForm(SitePasswordResetForm):
    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = self.cleaned_data['email']
        if self.request and self.request.method == 'POST':
            ip = self.request.META.get('REMOTE_ADDR', '')
            ip_allowed = _consume_template_reset_limit('ip', ip)
            email_allowed = _consume_template_reset_limit('email', email.lower())
            if not ip_allowed or not email_allowed:
                raise ValidationError(PASSWORD_RESET_THROTTLE_MESSAGE)
        return email


class RateLimitedPasswordResetView(DjangoPasswordResetView):
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs


class PasswordResetIPThrottle(SimpleRateThrottle):
    scope = 'password_reset_ip'

    def get_cache_key(self, request, view):
        ident = hashlib.sha256(self.get_ident(request).encode('utf-8')).hexdigest()
        return self.cache_format % {'scope': self.scope, 'ident': ident}


class PasswordResetEmailThrottle(SimpleRateThrottle):
    scope = 'password_reset_email'

    def get_cache_key(self, request, view):
        email = request.data.get('email', '')
        if not isinstance(email, str) or not email.strip():
            return None
        ident = hashlib.sha256(email.strip().lower().encode('utf-8')).hexdigest()
        return self.cache_format % {'scope': self.scope, 'ident': ident}


class PasswordResetAccountThrottle(SimpleRateThrottle):
    scope = 'password_reset_account'

    def get_cache_key(self, request, view):
        uid = request.data.get('uid', '')
        if not isinstance(uid, str) or not uid:
            return None
        ident = hashlib.sha256(uid.encode('utf-8')).hexdigest()
        return self.cache_format % {'scope': self.scope, 'ident': ident}


class BlacklistingPasswordResetConfirmView(DjangoPasswordResetConfirmView):
    def form_valid(self, form):
        with transaction.atomic():
            response = super().form_valid(form)
            blacklist_user_refresh_tokens(self.user)
            return response
