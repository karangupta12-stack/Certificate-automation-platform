import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from .models import EmailCampaign, EmailLog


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
