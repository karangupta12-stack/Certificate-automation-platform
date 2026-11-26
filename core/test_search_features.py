from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import CertificateTemplate, GeneratedCertificate, Recipient


User = get_user_model()


class ComposeRecipientSearchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='search_user', password='password123')
        self.client.force_login(self.user)

    def test_compose_page_renders_searchable_name_email_and_empty_state(self):
        recipient = Recipient.objects.create(
            user=self.user,
            name='Ada Lovelace',
            email='ada@example.com',
        )

        response = self.client.get(reverse('compose_email'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="contactSearch"')
        self.assertContains(response, f'id="recipient-{recipient.pk}"')
        self.assertContains(response, 'class="compose-recipient-name">Ada Lovelace</span>')
        self.assertContains(response, 'class="compose-recipient-email">ada@example.com</span>')
        self.assertContains(response, 'id="recipientSearchEmpty" hidden>No recipients found.</p>')
        self.assertContains(response, '.compose-recipient-row[hidden]')
        self.assertContains(response, 'display: none !important')
        self.assertContains(response, 'searchableText.toLowerCase().includes(query)')
        self.assertContains(response, 'window.updateCount()')


class CertificateLibrarySearchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='cert_search_user', password='password123')
        self.client.force_login(self.user)
        self.template = CertificateTemplate.objects.create(
            user=self.user,
            name='Completion',
            template_file='certificate-templates/completion.png',
            image_format=CertificateTemplate.ImageFormat.PNG,
            width=160,
            height=90,
        )
        self.other_template = CertificateTemplate.objects.create(
            user=self.user,
            name='Attendance',
            template_file='certificate-templates/attendance.png',
            image_format=CertificateTemplate.ImageFormat.PNG,
            width=160,
            height=90,
        )
        self.ada = GeneratedCertificate.objects.create(
            user=self.user,
            recipient_name='Ada Lovelace',
            template=self.template,
            template_name_snapshot='Completion',
            pdf_file='generated-certificates/ada.pdf',
        )
        self.grace = GeneratedCertificate.objects.create(
            user=self.user,
            recipient_name='Grace Hopper',
            template=self.other_template,
            template_name_snapshot='Attendance',
            pdf_file='generated-certificates/grace.pdf',
        )
        self.url = reverse('certificate_management')
        self.ajax_headers = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}

    def test_ajax_search_matches_recipient_case_insensitively_and_returns_results_only(self):
        response = self.client.get(
            self.url,
            {'q': 'aDa'},
            **self.ajax_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ada Lovelace')
        self.assertNotContains(response, 'Grace Hopper')
        self.assertNotContains(response, 'Certificate Management')
        self.assertContains(response, 'certificateBulkForm')
        self.assertContains(response, f'href="{reverse("preview_generated_certificate", args=[self.ada.pk])}"')
        self.assertContains(response, f'href="{reverse("download_generated_certificate", args=[self.ada.pk])}"')
        self.assertContains(response, 'certificate-pagination')

    def test_ajax_search_matches_template_and_preserves_template_filter(self):
        response = self.client.get(
            self.url,
            {'q': 'completion', 'template': str(self.template.pk)},
            **self.ajax_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ada Lovelace')
        self.assertNotContains(response, 'Grace Hopper')
        self.assertEqual(response.context['selected_template'], str(self.template.pk))

    def test_ajax_search_clear_and_empty_results_render_gracefully(self):
        cleared = self.client.get(
            self.url,
            {'q': '', 'template': str(self.template.pk)},
            **self.ajax_headers,
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertContains(cleared, 'Ada Lovelace')
        self.assertNotContains(cleared, 'Grace Hopper')

        empty = self.client.get(
            self.url,
            {'q': 'no matching certificate'},
            **self.ajax_headers,
        )
        self.assertEqual(empty.status_code, 200)
        self.assertContains(empty, 'No saved certificates match these filters.')
        self.assertNotContains(empty, 'Ada Lovelace')

    def test_search_script_cancels_stale_requests_and_handles_pagination_with_ajax(self):
        response = self.client.get(self.url)

        self.assertContains(response, 'AbortController')
        self.assertContains(response, 'requestId !== window.certificateLibraryRequestId')
        self.assertContains(response, "event.key !== 'Enter'")
        self.assertContains(response, 'certificateLibraryResults .certificate-pagination a')
        self.assertContains(response, "window.history.pushState(null, '', url.pathname + url.search + '#library')")

    def test_ajax_pagination_returns_the_requested_page_and_retains_actions(self):
        for index in range(25):
            GeneratedCertificate.objects.create(
                user=self.user,
                recipient_name=f'Additional recipient {index}',
                template=self.template,
                template_name_snapshot='Completion',
                pdf_file=f'generated-certificates/additional-{index}.pdf',
            )

        response = self.client.get(
            self.url,
            {'q': 'a', 'template': str(self.template.pk), 'page': 2},
            **self.ajax_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Page 2 of 2')
        self.assertContains(response, 'certificateSelectAll')
        self.assertContains(response, 'certificateBulkForm')
        self.assertContains(response, 'Preview')
        self.assertContains(response, 'Download')
