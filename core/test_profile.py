from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .display_names import display_name
from .google_oauth import resolve_identity
from .models import GoogleIdentity, MailSettings


class GoogleNameTests(TestCase):
    def test_new_google_user_gets_full_name(self):
        user = resolve_identity({'sub': 'first', 'email': 'ada@example.com', 'email_verified': True,
                                 'given_name': 'Ada', 'family_name': 'Lovelace'})
        self.assertEqual(user.get_full_name(), 'Ada Lovelace')
        self.assertNotIn('google_', display_name(user))

    def test_email_prefix_fallback_and_subsequent_backfill(self):
        user = resolve_identity({'sub': 'second', 'email': 'grace.hopper@example.com', 'email_verified': True})
        self.assertEqual(user.first_name, 'Grace Hopper')
        user.first_name = ''
        user.last_name = ''
        user.save(update_fields=['first_name', 'last_name'])
        again = resolve_identity({'sub': 'second', 'email': 'grace.hopper@example.com', 'email_verified': True,
                                  'given_name': 'Grace', 'family_name': 'Hopper'})
        self.assertEqual(again.pk, user.pk)
        self.assertEqual(again.get_full_name(), 'Grace Hopper')

    def test_existing_local_user_blank_names_are_backfilled_without_overwriting(self):
        user = get_user_model().objects.create_user('local', 'local@example.com')
        resolve_identity({'sub': 'third', 'email': user.email, 'email_verified': True,
                          'given_name': 'Local', 'family_name': 'Person'})
        user.refresh_from_db()
        self.assertEqual(user.get_full_name(), 'Local Person')
        resolve_identity({'sub': 'third', 'email': user.email, 'email_verified': True,
                          'given_name': 'Changed', 'family_name': 'Name'})
        user.refresh_from_db()
        self.assertEqual(user.get_full_name(), 'Local Person')

    def test_generated_username_never_renders_on_dashboard_or_sidebar(self):
        user = get_user_model().objects.create_user('google_' + 'a' * 32, email='jane.doe@example.com')
        self.client.force_login(user)
        for page in ('dashboard', 'profile', 'compose_email', 'manage_contacts', 'certificate_management'):
            with self.subTest(page=page):
                response = self.client.get(reverse(page))
                self.assertNotContains(response, user.username)
                self.assertContains(response, 'Jane Doe')
        self.assertEqual(display_name(user), 'Jane Doe')


class ProfileTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('google_' + 'b' * 32, email='user@example.com', password=None)
        self.client.force_login(self.user)

    def test_profile_requires_login_and_shows_email_and_connection(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'user@example.com')
        self.assertContains(response, 'Google not connected')
        mail = MailSettings.objects.create(user=self.user, auth_method='oauth')
        mail.set_google_refresh_token('secret')
        mail.save()
        self.assertContains(self.client.get(reverse('profile')), 'Google connected')
        self.client.logout()
        self.assertEqual(self.client.get(reverse('profile')).status_code, 302)

    def test_dashboard_only_onboarding_and_smtp_connection_hides_it(self):
        self.assertContains(self.client.get(reverse('dashboard')), 'aria-label="Connect Google"')
        self.assertNotContains(self.client.get(reverse('compose_email')), 'aria-label="Connect Google"')
        mail = MailSettings.objects.create(user=self.user, auth_method='smtp', email_user='sender@example.com')
        mail.set_password('app-password')
        mail.save()
        self.assertNotContains(self.client.get(reverse('dashboard')), 'aria-label="Connect Google"')

    def test_profile_and_settings_show_password_modal_and_email_controls(self):
        profile = self.client.get(reverse('profile'))
        self.assertContains(profile, 'Personal Info')
        self.assertContains(profile, 'Password &amp; Security')
        self.assertContains(profile, 'Email Connection &amp; SMTP Settings')
        self.assertContains(profile, 'Google not connected')
        self.assertContains(profile, 'SMTP host')
        self.assertContains(profile, 'data-bs-target="#passwordModal"')
        self.assertContains(profile, 'Set password')
        markup = profile.content.decode()
        self.assertLess(markup.index('class="profile-hub"'), markup.index('Personal Info'))
        self.assertLess(markup.index('Password &amp; Security'), markup.index('Email Connection &amp; SMTP Settings'))
        self.assertLess(markup.index('</main>'), markup.index('id="passwordModal"'))
        self.assertEqual(markup.count('aria-label="Close password dialog"'), 1)
        self.assertRedirects(self.client.get(reverse('settings_page')), reverse('profile'))

    def test_name_update_and_invalid_action_toasts(self):
        response = self.client.post(reverse('profile'), {'action': 'name', 'first_name': 'Jane', 'last_name': 'Doe'}, follow=True)
        self.assertContains(response, 'Profile name updated.')
        self.assertContains(response, 'data-toast-type="success"')
        self.user.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), 'Jane Doe')
        invalid = self.client.post(reverse('profile'), {'action': 'other'})
        self.assertContains(invalid, 'Choose a valid profile action.')
        self.assertContains(invalid, 'data-toast-type="error"')

    def test_google_user_can_set_password_with_validation(self):
        invalid = self.client.post(reverse('profile'), {'action': 'password', 'new_password1': '123', 'new_password2': '123'})
        self.assertContains(invalid, 'data-toast-type="error"')
        self.assertContains(invalid, "new window.MailForgeModal(modal)).show()")
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())
        good = self.client.post(reverse('profile'), {'action': 'password', 'new_password1': 'LongUniquePassphrase!493',
                                                       'new_password2': 'LongUniquePassphrase!493'}, follow=True)
        self.assertContains(good, 'Password updated.')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('LongUniquePassphrase!493'))
        self.assertIn('_auth_user_id', self.client.session)

    def test_existing_password_requires_old_password(self):
        self.user.set_password('OldPassphrase!123')
        self.user.save()
        self.client.force_login(self.user)
        bad = self.client.post(reverse('profile'), {'action': 'password', 'old_password': 'wrong',
                                                     'new_password1': 'NewPassphrase!987', 'new_password2': 'NewPassphrase!987'})
        self.assertContains(bad, 'data-toast-type="error"')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('OldPassphrase!123'))
        good = self.client.post(reverse('profile'), {'action': 'password', 'old_password': 'OldPassphrase!123',
                                                      'new_password1': 'NewPassphrase!987', 'new_password2': 'NewPassphrase!987'}, follow=True)
        self.assertContains(good, 'Password updated.')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewPassphrase!987'))
