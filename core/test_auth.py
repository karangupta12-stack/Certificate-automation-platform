import uuid
import re

from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken


from django.test import TestCase, Client
from django.urls import reverse
from core.models import MailSettings, EmailCampaign, Recipient, EmailLog

User = get_user_model()


class SessionAuthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='alice',
            email='alice@example.com',
            password='StrongPassword!234',
        )

    def test_public_routes_remain_accessible_without_login(self):
        campaign = EmailCampaign.objects.create(
            user=self.user,
            subject='Public Track',
            body='<p>Hi</p>',
        )
        log = EmailLog.objects.create(
            campaign=campaign,
            recipient_name='Bob',
            recipient_email='bob@example.com',
            status='Sent',
        )

        self.assertEqual(self.client.get(reverse('landing')).status_code, 200)
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)
        self.assertEqual(self.client.get(reverse('register')).status_code, 200)
        self.assertEqual(
            self.client.get(
                reverse('track_email_open', kwargs={'tracking_token': log.tracking_token})
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse('track_email_open', kwargs={'tracking_token': uuid.uuid4()})
            ).status_code,
            200,
        )

    def test_protected_app_views_redirect_to_login(self):
        protected_routes = (
            'dashboard',
            'compose_email',
            'manage_contacts',
            'sent_mails',
            'analytics',
            'scheduled_campaigns',
            'settings_page',
            'certificate_management',
        )
        for route in protected_routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith(reverse('login')))

    def test_session_register_login_and_logout(self):
        register_resp = self.client.post(
            reverse('register'),
            {
                'username': 'charlie',
                'email': 'charlie@example.com',
                'password': 'StrongPassword!234',
                'password_confirm': 'StrongPassword!234',
            },
        )
        self.assertRedirects(register_resp, reverse('dashboard'))
        self.assertTrue(User.objects.filter(username='charlie').exists())

        logout_resp = self.client.post(reverse('logout'))
        self.assertRedirects(logout_resp, reverse('landing'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 302)

        login_resp = self.client.post(
            reverse('login'),
            {'username': 'alice', 'password': 'StrongPassword!234'},
        )
        self.assertRedirects(login_resp, reverse('dashboard'))


class DRFAuthTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        self.existing = User.objects.create_user(
            username='existing',
            email='existing@example.com',
            password='StrongPassword!234',
        )

    def test_register_validates_password_and_unique_email_and_omits_password(self):
        weak_resp = self.api.post(
            reverse('api_auth_register'),
            {
                'username': 'newuser',
                'email': 'new@example.com',
                'password': '123',
            },
            format='json',
        )
        self.assertEqual(weak_resp.status_code, 400)
        self.assertIn('password', weak_resp.json())

        dup_email_resp = self.api.post(
            reverse('api_auth_register'),
            {
                'username': 'newuser',
                'email': 'EXISTING@example.com',
                'password': 'StrongPassword!234',
            },
            format='json',
        )
        self.assertEqual(dup_email_resp.status_code, 400)
        self.assertIn('email', dup_email_resp.json())

        ok_resp = self.api.post(
            reverse('api_auth_register'),
            {
                'username': 'newuser',
                'email': 'new@example.com',
                'password': 'StrongPassword!234',
            },
            format='json',
        )
        self.assertEqual(ok_resp.status_code, 201)
        data = ok_resp.json()
        self.assertIn('access', data)
        self.assertIn('refresh', data)
        self.assertEqual(data['user']['username'], 'newuser')
        self.assertEqual(data['user']['email'], 'new@example.com')
        self.assertNotIn('password', data['user'])
        self.assertNotIn('password', data)

    def test_login_me_refresh_and_logout_blacklist(self):
        self.assertEqual(self.api.get(reverse('api_auth_me')).status_code, 401)

        login_resp = self.api.post(
            reverse('api_auth_login'),
            {'username': 'existing', 'password': 'StrongPassword!234'},
            format='json',
        )
        self.assertEqual(login_resp.status_code, 200)
        tokens = login_resp.json()
        self.assertIn('access', tokens)
        self.assertIn('refresh', tokens)
        self.assertNotIn('password', tokens)

        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        me_resp = self.api.get(reverse('api_auth_me'))
        self.assertEqual(me_resp.status_code, 200)
        self.assertEqual(me_resp.json()['username'], 'existing')
        self.assertNotIn('password', me_resp.json())

        refresh_resp = self.api.post(
            reverse('api_auth_refresh'),
            {'refresh': tokens['refresh']},
            format='json',
        )
        self.assertEqual(refresh_resp.status_code, 200)
        rotated = refresh_resp.json()
        self.assertIn('access', rotated)
        self.assertIn('refresh', rotated)

        # Old refresh token was blacklisted on rotation
        reuse_old = self.api.post(
            reverse('api_auth_refresh'),
            {'refresh': tokens['refresh']},
            format='json',
        )
        self.assertEqual(reuse_old.status_code, 401)

        logout_resp = self.api.post(
            reverse('api_auth_logout'),
            {'refresh': rotated['refresh']},
            format='json',
        )
        self.assertEqual(logout_resp.status_code, 205)

        after_logout = self.api.post(
            reverse('api_auth_refresh'),
            {'refresh': rotated['refresh']},
            format='json',
        )
        self.assertEqual(after_logout.status_code, 401)


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SITE_URL='https://mailforge.example',
    PASSWORD_RESET_TIMEOUT=3600,
    ALLOWED_HOSTS=['attacker.example', 'testserver', '127.0.0.1', 'localhost'],
)
class PasswordResetTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        self.user = User.objects.create_user(
            username='reset-user',
            email='reset@example.com',
            password='StrongPassword!234',
        )
        cache.clear()
        mail.outbox.clear()

    def _request_reset_link(self):
        response = self.client.post(
            reverse('password_reset'),
            {'email': self.user.email},
            HTTP_HOST='attacker.example',
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('https://mailforge.example/accounts/reset/', mail.outbox[0].body)
        self.assertNotIn('attacker.example', mail.outbox[0].body)
        match = re.search(
            r'https://mailforge\.example/accounts/reset/([^/]+)/([^\s/]+)',
            mail.outbox[0].body,
        )
        self.assertIsNotNone(match)
        return match.groups()

    def test_api_reset_response_does_not_enumerate_users(self):
        valid = self.api.post(
            reverse('api_auth_password_reset'),
            {'email': self.user.email},
            format='json',
        )
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

        unknown = self.api.post(
            reverse('api_auth_password_reset'),
            {'email': 'unknown@example.com'},
            format='json',
        )
        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(unknown.json(), valid.json())
        self.assertEqual(len(mail.outbox), 1)

        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        inactive = self.api.post(
            reverse('api_auth_password_reset'),
            {'email': self.user.email},
            format='json',
        )
        self.assertEqual(inactive.status_code, 200)
        self.assertEqual(inactive.json(), valid.json())
        self.assertEqual(len(mail.outbox), 1)

    def test_template_reset_link_changes_password_once(self):
        uidb64, token = self._request_reset_link()
        reset_url = reverse(
            'password_reset_confirm',
            kwargs={'uidb64': uidb64, 'token': token},
        )
        redirect_response = self.client.get(reset_url)
        self.assertEqual(redirect_response.status_code, 302)
        confirm_url = redirect_response['Location']
        self.assertEqual(self.client.get(confirm_url).status_code, 200)

        response = self.client.post(
            confirm_url,
            {
                'new_password1': 'AnotherStrongPassword!789',
                'new_password2': 'AnotherStrongPassword!789',
            },
        )
        self.assertRedirects(response, reverse('password_reset_complete'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('AnotherStrongPassword!789'))

        reused_response = self.client.get(reset_url)
        self.assertEqual(reused_response.status_code, 200)
        self.assertFalse(reused_response.context['validlink'])

    def test_expired_template_reset_token_is_rejected(self):
        uidb64, token = self._request_reset_link()
        reset_url = reverse(
            'password_reset_confirm',
            kwargs={'uidb64': uidb64, 'token': token},
        )
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            response = self.client.get(reset_url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['validlink'])

    def test_api_rejects_weak_password_and_blacklists_refresh_token(self):
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = default_token_generator.make_token(self.user)
        weak = self.api.post(
            reverse('api_auth_password_reset_confirm'),
            {'uid': uid, 'token': token, 'new_password': '123'},
            format='json',
        )
        self.assertEqual(weak.status_code, 400)
        self.assertIn('new_password', weak.json())

        refresh_token = str(RefreshToken.for_user(self.user))
        success = self.api.post(
            reverse('api_auth_password_reset_confirm'),
            {
                'uid': uid,
                'token': token,
                'new_password': 'AnotherStrongPassword!789',
            },
            format='json',
        )
        self.assertEqual(success.status_code, 200)
        refresh_response = self.api.post(
            reverse('api_auth_refresh'),
            {'refresh': refresh_token},
            format='json',
        )
        self.assertEqual(refresh_response.status_code, 401)

        reused = self.api.post(
            reverse('api_auth_password_reset_confirm'),
            {
                'uid': uid,
                'token': token,
                'new_password': 'DifferentStrongPassword!456',
            },
            format='json',
        )
        self.assertEqual(reused.status_code, 400)
        self.assertIn('token', reused.json())

    def test_api_password_reset_is_throttled(self):
        route = reverse('api_auth_password_reset')
        for attempt in range(5):
            response = self.api.post(
                route,
                {'email': 'unknown@example.com'},
                format='json',
            )
            self.assertEqual(response.status_code, 200, msg=f'attempt {attempt + 1}')
        throttled = self.api.post(
            route,
            {'email': 'unknown@example.com'},
            format='json',
        )
        self.assertEqual(throttled.status_code, 429)

    def test_template_password_reset_is_throttled(self):
        route = reverse('password_reset')
        for attempt in range(5):
            response = self.client.post(route, {'email': 'unknown@example.com'})
            self.assertEqual(response.status_code, 302, msg=f'attempt {attempt + 1}')
        throttled = self.client.post(route, {'email': 'unknown@example.com'})
        self.assertEqual(throttled.status_code, 200)
        self.assertContains(throttled, 'Too many password reset requests')
        self.assertEqual(len(mail.outbox), 0)

    def test_settings_password_change_requires_current_password(self):
        self.client.force_login(self.user)
        wrong_password = self.client.post(
            reverse('change_password'),
            {
                'old_password': 'incorrect',
                'new_password1': 'AnotherStrongPassword!789',
                'new_password2': 'AnotherStrongPassword!789',
            },
        )
        self.assertEqual(wrong_password.status_code, 200)
        self.assertContains(wrong_password, 'Your old password was entered incorrectly')

        changed = self.client.post(
            reverse('change_password'),
            {
                'old_password': 'StrongPassword!234',
                'new_password1': 'AnotherStrongPassword!789',
                'new_password2': 'AnotherStrongPassword!789',
            },
        )
        self.assertRedirects(changed, reverse('settings_page'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('AnotherStrongPassword!789'))


class CrossUserIsolationTests(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(
            username="user_a", email="a@example.com", password="StrongPassword123!"
        )
        self.user_b = User.objects.create_user(
            username="user_b", email="b@example.com", password="StrongPassword123!"
        )

        self.settings_a = MailSettings.objects.create(
            user=self.user_a, email_user="sender_a@example.com"
        )
        self.settings_a.set_password("super-secret-app-pass")
        self.settings_a.save()

        self.campaign_a = EmailCampaign.objects.create(
            user=self.user_a,
            subject="User A Campaign",
        )
        self.recipient_a = Recipient.objects.create(
            user=self.user_a,
            name="Alice",
            email="alice@example.com",
        )
        self.log_a = EmailLog.objects.create(
            campaign=self.campaign_a,
            recipient_name="Alice",
            recipient_email="alice@example.com",
            status="Sent",
        )

        self.client_b = Client()
        self.client_b.login(username="user_b", password="StrongPassword123!")

    def test_password_encryption_round_trip(self):
        refreshed = MailSettings.objects.get(user=self.user_a)
        self.assertNotIn("super-secret-app-pass", refreshed.encrypted_password)
        self.assertEqual(refreshed.get_password(), "super-secret-app-pass")

    def test_user_b_cannot_view_user_a_campaigns_or_contacts(self):
        dashboard_res = self.client_b.get(reverse("dashboard"))
        self.assertNotContains(dashboard_res, "User A Campaign")

        analytics_res = self.client_b.get(reverse("analytics"))
        self.assertNotContains(analytics_res, "User A Campaign")

    def test_user_b_cannot_delete_user_a_campaign_or_contact(self):
        del_campaign = self.client_b.post(
            reverse("delete_campaign", args=[self.campaign_a.id])
        )
        self.assertIn(del_campaign.status_code, [403, 404])
        self.assertTrue(EmailCampaign.objects.filter(id=self.campaign_a.id).exists())

        del_contact = self.client_b.post(
            reverse("delete_contact", args=[self.recipient_a.id])
        )
        self.assertIn(del_contact.status_code, [302, 403, 404])
        self.assertTrue(Recipient.objects.filter(id=self.recipient_a.id).exists())

    def test_open_tracking_works_anonymously(self):
        anon_client = Client()
        token = getattr(self.log_a, "tracking_token", getattr(self.log_a, "tracking_id", self.log_a.id))
        res = anon_client.get(reverse("track_email_open", args=[token]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "image/gif")
        self.log_a.refresh_from_db()
        self.assertTrue(self.log_a.opened)
        self.assertIsNotNone(self.log_a.opened_at)