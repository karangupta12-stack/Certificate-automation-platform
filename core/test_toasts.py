from django import forms
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse


class ToastTests(TestCase):
    def assert_toast(self, response, text):
        self.assertContains(response, 'id="mf-toast-stack"')
        self.assertContains(response, 'data-toast-type="error"')
        self.assertContains(response, text)
        self.assertNotContains(response, '<div class="auth-error"')

    def test_invalid_login_uses_toast(self):
        response = self.client.post(reverse('login'), {'username': 'missing', 'password': 'wrong'})
        self.assert_toast(response, 'Invalid')

    def test_registration_duplicate_username_and_weak_password(self):
        get_user_model().objects.create_user(username='taken', email='taken@example.com')
        response = self.client.post(reverse('register'), {
            'username': 'taken', 'email': 'new@example.com', 'password': '123', 'password_confirm': '123',
        })
        self.assert_toast(response, 'already')
        self.assertContains(response, 'password')

    def test_django_success_messages_render_once(self):
        user = get_user_model().objects.create_user(username='contact-owner')
        self.client.force_login(user)
        response = self.client.post(reverse('add_contact'), {'name': 'Ada', 'email': 'ada@example.com'}, follow=True)
        self.assertContains(response, 'data-toast-type="success"')
        self.assertContains(response, 'Added: 1 new contacts', count=1)
        self.assertNotContains(response, '<div class="flash-banner')

    def test_form_and_context_errors_are_escaped(self):
        class ExampleForm(forms.Form):
            email = forms.EmailField(label='Email')
        form = ExampleForm({'email': 'invalid'})
        form.is_valid()
        form.add_error(None, '<script>alert(1)</script>')
        html = render_to_string('partials/toast.html', {'form': form, 'error': '<img src=x onerror=alert(1)>'})
        self.assertIn('Email: Enter a valid email address.', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<img src=x', html)
        self.assertIn('body.textContent = text', html)
        self.assertIn('duration = 4500', html)
        self.assertIn("'mouseenter'", html)
        self.assertIn("'mouseleave'", html)

    def test_password_reset_validation_uses_toast(self):
        response = self.client.post(reverse('password_reset'), {'email': 'invalid'})
        self.assert_toast(response, 'Enter a valid email address.')
