import base64
import hashlib
import importlib
from concurrent.futures import Future
from email import policy
from email.parser import BytesParser
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.apps import apps
from django.db import connection
from django.utils import timezone
from google.auth.exceptions import RefreshError
from rest_framework_simplejwt.tokens import RefreshToken

from .google_oauth import GMAIL_SCOPE, resolve_identity
from .models import GoogleIdentity, GoogleOAuthAttempt, MailSettings, Recipient, EmailCampaign, EmailLog, ScheduledCampaign
from .services.scheduler import serialize_payload
from .services.google_mail import GmailBackend, RECONNECT_MESSAGE
from .views import process_email_batch, execute_scheduled_campaign


@override_settings(GOOGLE_CLIENT_ID='test-client', GOOGLE_CLIENT_SECRET='test-secret')
class GoogleOAuthTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('local', email='local@example.com', password='password')

    def start(self, purpose='login'):
        response = self.client.get(reverse('google_' + purpose))
        self.assertEqual(response.status_code, 302)
        return self.client.session['google_oauth'], parse_qs(urlparse(response.url).query)

    def callback(self, attempt, *, refresh_token='private-refresh-token', granted_scopes=None, **claims):
        flow = Mock()
        flow.credentials.id_token = 'id-token'
        flow.credentials.refresh_token = refresh_token
        flow.credentials.granted_scopes = [GMAIL_SCOPE] if granted_scopes is None else granted_scopes
        payload = {'sub': 'google-subject', 'email': 'local@example.com', 'email_verified': True, 'nonce': attempt['nonce'], **claims}
        with patch('core.google_oauth.make_flow', return_value=flow), patch('core.google_oauth.verify_oauth2_token', return_value=payload):
            return self.client.get(reverse('google_callback'), {'state': attempt['state'], 'code': 'authorization-code'})

    def test_pkce_state_nonce_and_minimal_separate_scopes(self):
        attempt, query = self.start()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt['verifier'].encode()).digest()).rstrip(b'=').decode()
        self.assertEqual(query['code_challenge'], [challenge])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(query['nonce'], [attempt['nonce']])
        self.assertEqual(set(query['scope'][0].split()), {
            'openid', 'https://www.googleapis.com/auth/userinfo.email',
            'https://www.googleapis.com/auth/userinfo.profile', GMAIL_SCOPE,
        })
        self.assertEqual(query['access_type'], ['offline'])
        self.assertEqual(query['prompt'], ['consent'])
        self.client.force_login(self.user)
        _, query = self.start('connect')
        self.assertIn(GMAIL_SCOPE, query['scope'][0])
        self.assertNotIn('userinfo.profile', query['scope'][0])

    def test_missing_invalid_and_replayed_state_are_rejected(self):
        self.assertEqual(self.client.get(reverse('google_callback')).status_code, 400)
        attempt, _ = self.start()
        with patch('core.google_oauth.make_flow') as flow:
            response = self.client.get(reverse('google_callback'), {'state': 'wrong', 'code': 'code'})
            self.assertEqual(response.status_code, 400)
            flow.assert_not_called()
        self.assertFalse(GoogleOAuthAttempt.objects.exists())
        self.assertEqual(self.callback(attempt).status_code, 400)

    def test_expired_state_and_missing_gmail_consent_are_rejected(self):
        attempt, _ = self.start()
        session = self.client.session
        session['google_oauth'] = {**attempt, 'created': 0}
        session.save()
        self.assertEqual(self.callback(attempt).status_code, 400)
        self.client.force_login(self.user)
        attempt, _ = self.start('connect')
        with patch('core.google_oauth.make_flow') as flow:
            flow.return_value.credentials.granted_scopes = ['openid']
            flow.return_value.credentials.scopes = ['openid']
            with patch('core.google_oauth.verify_oauth2_token', return_value={'nonce': attempt['nonce'], 'email_verified': True}):
                result = self.client.get(reverse('google_callback'), {'state': attempt['state'], 'code': 'code'})
        self.assertEqual(result.status_code, 400)
        self.assertFalse(MailSettings.objects.exists())

    def test_verified_email_links_existing_user(self):
        attempt, _ = self.start()
        response = self.callback(attempt)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(GoogleIdentity.objects.get().user, self.user)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)
        self.assertEqual(self.callback(attempt).status_code, 400)

    def test_login_automatically_connects_gmail_and_clears_onboarding(self):
        session = self.client.session
        session['google_onboarding_dismissed'] = True
        session.save()
        attempt, _ = self.start()
        response = self.callback(attempt, email=' LOCAL@example.com ')
        self.assertRedirects(response, reverse('dashboard'))
        mail = MailSettings.objects.get(user=self.user)
        self.assertEqual(mail.auth_method, 'oauth')
        self.assertEqual(mail.email_user, 'local@example.com')
        self.assertEqual(mail.get_google_refresh_token(), 'private-refresh-token')
        self.assertNotIn('private-refresh-token', mail.google_refresh_token)
        self.assertNotIn('google_onboarding_dismissed', self.client.session)

    def test_login_without_refresh_token_preserves_existing_connection(self):
        mail = MailSettings.objects.create(user=self.user, auth_method='oauth', email_user='local@example.com')
        mail.set_google_refresh_token('older-token')
        mail.save()
        original = mail.google_refresh_token
        attempt, _ = self.start()
        self.assertEqual(self.callback(attempt, refresh_token=None).status_code, 302)
        mail.refresh_from_db()
        self.assertEqual(mail.google_refresh_token, original)
        self.assertEqual(mail.auth_method, 'oauth')
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)

    def test_login_without_refresh_token_or_gmail_grant_still_succeeds(self):
        for options in ({'refresh_token': None}, {'granted_scopes': []}, {'email': ''}):
            with self.subTest(options=options):
                self.client.logout()
                attempt, _ = self.start()
                self.assertEqual(self.callback(attempt, **options).status_code, 302)
                self.assertIn('_auth_user_id', self.client.session)
                self.assertFalse(MailSettings.objects.exists())

    def test_unverified_email_creates_separate_unusable_password_user(self):
        attempt, _ = self.start()
        self.callback(attempt, email_verified=False)
        new_user = GoogleIdentity.objects.get().user
        self.assertNotEqual(new_user.pk, self.user.pk)
        self.assertFalse(new_user.has_usable_password())
        self.assertEqual(new_user.email, '')
        self.assertFalse(MailSettings.objects.exists())

    def test_new_verified_google_user_has_unusable_password(self):
        user = resolve_identity({'sub': 'new', 'email': 'new@example.com', 'email_verified': True})
        self.assertEqual(user.email, 'new@example.com')
        self.assertFalse(user.has_usable_password())

    def test_nonce_and_inactive_account_rejected(self):
        attempt, _ = self.start()
        self.assertEqual(self.callback(attempt, nonce='wrong').status_code, 400)
        self.user.is_active = False
        self.user.save()
        attempt, _ = self.start()
        self.assertEqual(self.callback(attempt).status_code, 400)
        self.assertFalse(GoogleIdentity.objects.exists())

    def test_connect_encrypts_token_and_is_owner_scoped(self):
        self.client.force_login(self.user)
        attempt, _ = self.start('connect')
        self.assertEqual(self.callback(attempt).status_code, 302)
        mail = MailSettings.objects.get(user=self.user)
        self.assertEqual(mail.auth_method, 'oauth')
        self.assertNotIn('private-refresh-token', mail.google_refresh_token)
        self.assertEqual(mail.get_google_refresh_token(), 'private-refresh-token')
        self.client.post(reverse('google_disconnect'))
        mail.refresh_from_db()
        self.assertEqual(mail.google_refresh_token, '')
        self.assertEqual(mail.auth_method, 'smtp')

    def test_connect_rejects_changed_session_user_and_unverified_email(self):
        self.client.force_login(self.user)
        attempt, _ = self.start('connect')
        self.assertEqual(self.callback(attempt, email_verified=False).status_code, 400)
        attempt, _ = self.start('connect')
        other = get_user_model().objects.create_user('other')
        self.client.force_login(other)
        self.assertEqual(self.callback(attempt).status_code, 400)
        self.assertFalse(MailSettings.objects.exists())

    def test_disconnect_requires_post_and_csrf(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('google_disconnect')).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(reverse('google_disconnect')).status_code, 403)
        self.assertEqual(csrf_client.post('/api/v1/auth/google/disconnect/').status_code, 403)

    def test_api_login_and_callback_and_protected_connect(self):
        response = self.client.get('/api/v1/auth/google/login/')
        self.assertIn('authorization_url', response.json())
        attempt = self.client.session['google_oauth']
        result = self.callback(attempt)
        self.assertIn('access', result.json())
        self.assertIn('refresh', result.json())
        self.assertEqual(MailSettings.objects.get(user=self.user).auth_method, 'oauth')
        self.client.logout()
        self.assertIn(self.client.get('/api/v1/auth/google/connect/').status_code, (401, 403))

    def test_jwt_connect_binds_callback_to_owner_and_disconnect_is_scoped(self):
        token = str(RefreshToken.for_user(self.user).access_token)
        result = self.client.get('/api/v1/auth/google/connect/', HTTP_AUTHORIZATION='Bearer ' + token)
        self.assertEqual(result.status_code, 200)
        attempt = self.client.session['google_oauth']
        self.assertEqual(attempt['user_id'], self.user.pk)
        response = self.callback(attempt)
        self.assertEqual(response.json(), {'connected': True})
        other = get_user_model().objects.create_user('other-sender')
        other_mail = MailSettings.objects.create(user=other, auth_method='oauth')
        other_mail.set_google_refresh_token('other-token')
        other_mail.save()
        self.client.post('/api/v1/auth/google/disconnect/')
        other_mail.refresh_from_db()
        self.assertEqual(other_mail.get_google_refresh_token(), 'other-token')
        self.assertEqual(MailSettings.objects.get(user=self.user).get_google_refresh_token(), '')

    def test_onboarding_dismissal_and_login_buttons(self):
        for name in ('login', 'register'):
            self.assertContains(self.client.get(reverse(name)), 'Continue with Google')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('dashboard')), 'Connect with Google for Seamless Work')
        self.assertNotContains(self.client.get(reverse('compose_email')), 'Connect with Google for Seamless Work')
        self.client.post(reverse('google_dismiss'))
        self.assertNotContains(self.client.get(reverse('dashboard')), 'Connect with Google for Seamless Work')
        self.assertRedirects(self.client.get(reverse('settings_page')), reverse('profile'))
        self.assertContains(self.client.get(reverse('profile')), 'Email Connection &amp; SMTP Settings')


@override_settings(EMAIL_TRACKING_BASE_URL='https://mail.example.com')
class GmailSendingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('sender')
        self.mail = MailSettings.objects.create(user=self.user, auth_method='oauth', email_user='sender@example.com')
        self.mail.set_google_refresh_token('private-token')
        self.mail.save()
        self.recipient = Recipient.objects.create(user=self.user, name='Recipient', email='recipient@example.com')
        self.campaign = EmailCampaign.objects.create(user=self.user, subject='Subject', body='Body')

    def batch(self):
        with patch('django.db.backends.base.base.BaseDatabaseWrapper.close'), patch('core.views.generate_certificate', return_value=b'%PDF-test'):
            return process_email_batch(
                [self.recipient], 'Subject', '<p>Hello</p>',
                [{'name': 'notes.txt', 'content': b'notes', 'content_type': 'text/plain'}],
                {'template_bytes': b'image', 'x': 1, 'y': 1, 'font_size': 20, 'color': '#000000'},
                self.mail, self.campaign,
            )

    @patch('core.services.google_mail.build')
    @patch('core.services.google_mail.Credentials')
    def test_gmail_sends_complete_mime_with_tracking_and_attachments(self, credentials, build):
        self.assertEqual(self.batch(), (1, 0))
        raw = build.return_value.users.return_value.messages.return_value.send.call_args.kwargs['body']['raw']
        message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))
        self.assertEqual(message['To'], 'recipient@example.com')
        html = message.get_body(preferencelist=('html',)).get_content()
        self.assertIn('/track/email-open/', html)
        self.assertEqual({part.get_filename() for part in message.iter_attachments()}, {'notes.txt', 'Certificate_Recipient.pdf'})
        credentials.return_value.refresh.assert_called_once()

    @patch('core.services.google_mail.Credentials')
    def test_revoked_token_is_actionable_and_does_not_leak(self, credentials):
        credentials.return_value.refresh.side_effect = RefreshError('private-token sensitive-provider-response')
        self.assertEqual(self.batch(), (0, 1))
        self.assertEqual(EmailLog.objects.get().error_message, RECONNECT_MESSAGE)

    def test_smtp_fallback(self):
        self.mail.auth_method = 'smtp'
        with patch('core.views.EmailBackend') as smtp, patch('core.views.GmailBackend') as gmail:
            smtp.return_value.send_messages.return_value = 1
            self.assertEqual(self.batch(), (1, 0))
            smtp.assert_called_once()
            gmail.assert_not_called()

    def test_missing_token_does_not_silently_fallback(self):
        self.mail.google_refresh_token = ''
        with self.assertRaisesMessage(RuntimeError, RECONNECT_MESSAGE):
            GmailBackend(self.mail).send_messages([])

    def test_legacy_token_migration_encrypts_plaintext_and_keeps_ciphertext(self):
        migration = importlib.import_module('core.migrations.0013_google_oauth')
        MailSettings.objects.filter(pk=self.mail.pk).update(google_refresh_token='legacy-secret')
        editor = Mock(connection=connection)
        migration.encrypt_existing_refresh_tokens(apps, editor)
        self.mail.refresh_from_db()
        self.assertEqual(self.mail.get_google_refresh_token(), 'legacy-secret')
        ciphertext = self.mail.google_refresh_token
        migration.encrypt_existing_refresh_tokens(apps, editor)
        self.mail.refresh_from_db()
        self.assertEqual(self.mail.google_refresh_token, ciphertext)

    @patch('core.services.google_mail.build')
    @patch('core.services.google_mail.Credentials')
    def test_scheduled_campaign_uses_gmail(self, credentials, build):
        class ImmediateExecutor:
            def __init__(self, **kwargs):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def submit(self, fn, *args):
                future = Future()
                future.set_result(fn(*args))
                return future
        schedule = ScheduledCampaign.objects.create(
            campaign=self.campaign, scheduled_at=timezone.now(), job_id='google-scheduled',
            payload=serialize_payload([self.recipient.pk]),
        )
        with patch('core.views.concurrent.futures.ThreadPoolExecutor', ImmediateExecutor), patch('django.db.backends.base.base.BaseDatabaseWrapper.close'), patch('core.views.EmailBackend') as smtp:
            self.assertTrue(execute_scheduled_campaign(schedule.pk))
            smtp.assert_not_called()
        build.return_value.users.return_value.messages.return_value.send.assert_called_once()
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, ScheduledCampaign.Status.SENT)
