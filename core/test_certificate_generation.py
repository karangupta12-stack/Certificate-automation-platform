import io
import os
import tempfile
import zipfile
from datetime import timedelta
from unittest.mock import PropertyMock, patch

import pandas as pd
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import (
    CertificateTemplate,
    EmailCampaign,
    GeneratedCertificate,
    MailSettings,
    Recipient,
    ScheduledCampaign,
)
from .services.scheduler import deserialize_payload
from .services.recipient_import import parse_recipient_upload
from .views import generate_certificate, process_email_batch
from .certificate_views import MAX_ZIP_BYTES


def png_content():
    output = io.BytesIO()
    Image.new('RGB', (160, 90), 'white').save(output, format='PNG')
    return output.getvalue()


def stored_template(user=None):
    if user is None:
        user, _ = get_user_model().objects.get_or_create(
            username='cert_gen_default_user',
            defaults={'password': 'password123'},
        )
    template = CertificateTemplate(
        user=user,
        name='Completion',
        image_format=CertificateTemplate.ImageFormat.PNG,
        width=160,
        height=90,
    )
    template.template_file.save(
        'template.png',
        ContentFile(png_content()),
        save=False,
    )
    template.save()
    return template


class FakeCertificateEmailBackend:
    def __init__(self):
        self.messages = []

    def open(self):
        return True

    def close(self):
        return None

    def send_messages(self, messages):
        self.messages.extend(messages)
        return len(messages)


class SharedRecipientImportTests(TestCase):
    def test_csv_and_excel_use_the_same_mapping_without_persisting_recipients(self):
        csv_upload = SimpleUploadedFile(
            'recipients.csv',
            b' Name , E-mail ID ,Course\nAda Lovelace,ada@example.com,Math\n',
            content_type='text/csv',
        )
        csv_recipients = parse_recipient_upload(csv_upload, allow_csv=True)

        workbook = io.BytesIO()
        pd.DataFrame(
            [{' Name ': 'Grace Hopper', 'Email ID': 'grace@example.com', 'Event Name': 'Navy'}]
        ).to_excel(workbook, index=False)
        excel_upload = SimpleUploadedFile(
            'recipients.xlsx',
            workbook.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        excel_recipients = parse_recipient_upload(excel_upload, allow_csv=True)

        self.assertEqual(
            [(recipient.name, recipient.email, recipient.college) for recipient in csv_recipients],
            [('Ada Lovelace', 'ada@example.com', 'Math')],
        )
        self.assertEqual(
            [(recipient.name, recipient.email, recipient.event_name) for recipient in excel_recipients],
            [('Grace Hopper', 'grace@example.com', 'Navy')],
        )
        self.assertEqual(Recipient.objects.count(), 0)

    def test_existing_excel_upload_still_bulk_creates_contacts(self):
        user = get_user_model().objects.create_user(
            username='excel_import_user',
            password='password123',
        )
        self.client.force_login(user)
        workbook = io.BytesIO()
        pd.DataFrame(
            [{'Name': 'Existing Import', 'Email': 'existing@example.com', 'Course': 'CS'}]
        ).to_excel(workbook, index=False)
        upload = SimpleUploadedFile(
            'contacts.xlsx',
            workbook.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )

        response = self.client.post(reverse('upload_excel'), {'excel_file': upload})

        self.assertEqual(response.status_code, 302)
        recipient = Recipient.objects.get()
        self.assertEqual(
            (recipient.name, recipient.email, recipient.college),
            ('Existing Import', 'existing@example.com', 'CS'),
        )


class GeneratedCertificateWorkflowTests(TestCase):
    def setUp(self):
        self.temporary_storage = tempfile.TemporaryDirectory()
        self.storage_override = override_settings(
            CERTIFICATE_PRIVATE_ROOT=self.temporary_storage.name
        )
        self.storage_override.enable()
        for model, field_name in (
            (CertificateTemplate, 'template_file'),
            (GeneratedCertificate, 'pdf_file'),
        ):
            storage = model._meta.get_field(field_name).storage
            storage_patch = patch.object(storage, 'location', self.temporary_storage.name)
            storage_patch.start()
            self.addCleanup(storage_patch.stop)
        self.addCleanup(self.storage_override.disable)
        self.addCleanup(self.temporary_storage.cleanup)
        self.user = get_user_model().objects.create_user(
            username='cert_gen_user',
            password='password123',
        )
        self.template = stored_template(user=self.user)

    def ensure_anonymous(self):
        self.client.force_login(self.user)

    def private_files(self):
        return [
            os.path.join(directory, filename)
            for directory, _subdirectories, filenames in os.walk(self.temporary_storage.name)
            for filename in filenames
        ]

    def generation_data(self, **overrides):
        data = {
            'template_id': str(self.template.pk),
            'x': '80',
            'y': '45',
            'font_size': '24',
            'color': '#000000',
        }
        data.update(overrides)
        return data

    def test_library_select_all_targets_only_certificates_on_current_page(self):
        self.ensure_anonymous()
        for index in range(26):
            GeneratedCertificate.objects.create(
                user=self.user,
                recipient_name=f'Page recipient {index}',
                template=self.template,
                template_name_snapshot='Completion',
                pdf_file=f'generated-certificates/{index}.pdf',
            )

        page = self.client.get(reverse('certificate_management'), {'page': 2})

        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(page.context['certificates']), 1)
        self.assertContains(page, 'id="certificateSelectAll"')
        self.assertNotContains(page, 'id="certificateSelectAll" type="checkbox" aria-label="Select all certificates on this page" disabled')
        self.assertEqual(page.content.count(b'class="certificate-select"'), 1)
        self.assertContains(page, 'selectAll.addEventListener')
        self.assertContains(page, 'certificateCheckboxes.every')

    def test_library_select_all_is_disabled_when_current_page_is_empty(self):
        self.ensure_anonymous()

        page = self.client.get(reverse('certificate_management'))

        self.assertEqual(page.status_code, 200)
        self.assertContains(
            page,
            'id="certificateSelectAll" type="checkbox" aria-label="Select all certificates on this page" disabled',
        )
        self.assertEqual(page.content.count(b'class="form-check-input certificate-select"'), 0)

    def test_bulk_form_disables_turbo_for_native_zip_download(self):
        self.ensure_anonymous()

        page = self.client.get(reverse('certificate_management'))

        self.assertContains(page, 'id="certificateBulkForm"')
        self.assertContains(page, 'data-turbo="false"')

    def test_manual_generation_saves_pdfs_without_creating_contacts_or_campaigns(self):
        self.ensure_anonymous()

        with patch('core.views.send_bulk_emails_task') as send_task:
            response = self.client.post(
                reverse('generate_certificates'),
                self.generation_data(names='Ada Lovelace\nGrace Hopper'),
            )

        self.assertRedirects(response, reverse('certificate_management'))
        certificates = list(GeneratedCertificate.objects.order_by('recipient_name'))
        self.assertEqual([certificate.recipient_name for certificate in certificates], [
            'Ada Lovelace',
            'Grace Hopper',
        ])
        self.assertEqual(Recipient.objects.count(), 0)
        self.assertEqual(EmailCampaign.objects.count(), 0)
        send_task.assert_not_called()
        self.assertEqual(len(self.private_files()), 3)
        for certificate in certificates:
            self.assertEqual(certificate.template, self.template)
            self.assertEqual(certificate.template_name_snapshot, 'Completion')
            self.assertEqual(certificate.generation_settings['font_size'], 24)
            with certificate.pdf_file.open('rb') as pdf_file:
                self.assertTrue(pdf_file.read().startswith(b'%PDF-'))

    def test_csv_generation_does_not_create_or_modify_recipient_records(self):
        existing = Recipient.objects.create(user=self.user, name='Existing', email='existing@example.com')
        upload = SimpleUploadedFile(
            'names.csv',
            b'Name,Email\nCSV Recipient,recipient@example.com\n',
            content_type='text/csv',
        )
        self.ensure_anonymous()

        response = self.client.post(
            reverse('generate_certificates'),
            self.generation_data(names_file=upload),
        )

        self.assertRedirects(response, reverse('certificate_management'))
        self.assertEqual(
            list(GeneratedCertificate.objects.values_list('recipient_name', flat=True)),
            ['CSV Recipient'],
        )
        self.assertEqual(list(Recipient.objects.values_list('pk', 'name')), [(existing.pk, 'Existing')])

    def test_excel_generation_accepts_names_without_contact_side_effects(self):
        workbook = io.BytesIO()
        pd.DataFrame(
            [{'Name': 'Excel Recipient', 'Email': 'excel@example.com'}]
        ).to_excel(workbook, index=False)
        upload = SimpleUploadedFile(
            'names.xlsx',
            workbook.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        self.ensure_anonymous()

        response = self.client.post(
            reverse('generate_certificates'),
            self.generation_data(names_file=upload),
        )

        self.assertRedirects(response, reverse('certificate_management'))
        self.assertEqual(
            list(GeneratedCertificate.objects.values_list('recipient_name', flat=True)),
            ['Excel Recipient'],
        )
        self.assertEqual(Recipient.objects.count(), 0)

    def test_generation_rejects_empty_or_excessive_name_input(self):
        self.ensure_anonymous()
        for names in (
            ' \n ',
            '\n'.join(f'Recipient {index}' for index in range(201)),
        ):
            response = self.client.post(
                reverse('generate_certificates'),
                self.generation_data(names=names),
            )
            self.assertEqual(response.status_code, 400)
        self.assertEqual(GeneratedCertificate.objects.count(), 0)

    def test_partial_generation_failure_preserves_successful_certificates(self):
        self.ensure_anonymous()
        with patch(
            'core.views.generate_certificate',
            side_effect=[b'%PDF-success', None],
        ):
            response = self.client.post(
                reverse('generate_certificates'),
                self.generation_data(names='Success\nFailure'),
            )

        self.assertRedirects(response, reverse('certificate_management'))
        self.assertEqual(
            list(GeneratedCertificate.objects.values_list('recipient_name', flat=True)),
            ['Success'],
        )
        self.assertEqual(len(self.private_files()), 2)

    def test_database_failure_during_pdf_persistence_cleans_private_file(self):
        self.ensure_anonymous()
        with patch.object(GeneratedCertificate, 'save', side_effect=IntegrityError('database failure')):
            response = self.client.post(
                reverse('generate_certificates'),
                self.generation_data(names='Recipient'),
            )

        self.assertRedirects(response, reverse('certificate_management'))
        self.assertEqual(GeneratedCertificate.objects.count(), 0)
        self.assertEqual(len(self.private_files()), 1)

    def test_preview_uses_existing_renderer_and_private_response_headers(self):
        self.ensure_anonymous()
        with patch('core.views.generate_certificate', return_value=b'png-preview') as renderer:
            response = self.client.post(
                reverse('preview_certificate_generation'),
                self.generation_data(preview_name='Preview Recipient'),
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        renderer.assert_called_once()
        self.assertEqual(GeneratedCertificate.objects.count(), 0)

    def test_existing_email_certificate_attachment_still_uses_shared_renderer(self):
        recipient = Recipient.objects.create(
            user=self.user,
            name='Email Recipient',
            email='email-recipient@example.com',
        )
        campaign = EmailCampaign.objects.create(user=self.user, subject='Existing campaign', body='Hello')
        mail_settings = MailSettings.objects.create(
            user=self.user,
            email_host='localhost',
            email_port=25,
            email_user='sender@example.com',
        )
        mail_settings.set_password('test-password')
        mail_settings.save()
        backend = FakeCertificateEmailBackend()
        cert_data = {
            'template_bytes': png_content(),
            'x': 80,
            'y': 45,
            'font_size': 24,
            'color': '#000000',
        }

        with patch('core.views.EmailBackend', return_value=backend), patch(
            'core.views.generate_certificate',
            return_value=b'%PDF-existing-email-certificate',
        ) as renderer, patch('django.db.backends.base.base.BaseDatabaseWrapper.close'):
            counts = process_email_batch(
                [recipient],
                'Existing subject',
                'Existing message',
                [],
                cert_data,
                mail_settings,
                campaign,
            )

        self.assertEqual(counts, (1, 0))
        renderer.assert_called_once()
        email_message = backend.messages[0]
        self.assertEqual(
            email_message.attachments[0][2],
            'application/pdf',
        )
        self.assertEqual(
            email_message.attachments[0][1],
            b'%PDF-existing-email-certificate',
        )
        self.assertEqual(GeneratedCertificate.objects.count(), 0)

    def test_existing_direct_upload_certificate_preview_still_works(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('preview_certificate'),
            {
                'cert_template': SimpleUploadedFile(
                    'existing.png',
                    png_content(),
                    content_type='image/png',
                ),
                'x': '80',
                'y': '45',
                'font_size': '24',
                'color': '#000000',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'success')
        self.assertTrue(response.json()['image'])
        self.assertEqual(GeneratedCertificate.objects.count(), 0)

    def test_existing_scheduled_certificate_snapshot_remains_unchanged(self):
        self.client.force_login(self.user)
        recipient = Recipient.objects.create(
            user=self.user,
            name='Scheduled Recipient',
            email='scheduled@example.com',
        )
        campaign = EmailCampaign.objects.create(user=self.user, subject='Scheduled', body='Hello')
        template_bytes = png_content()
        upload = SimpleUploadedFile(
            'direct-template.png',
            template_bytes,
            content_type='image/png',
        )

        response = self.client.post(
            reverse('schedule_campaign', args=[campaign.pk]),
            {
                'scheduled_at': (timezone.now() + timedelta(days=1)).isoformat(),
                'recipient_ids': [recipient.pk],
                'cert_template': upload,
                'cert_x': '80',
                'cert_y': '45',
                'cert_font_size': '24',
                'cert_color': '#000000',
            },
        )

        self.assertEqual(response.status_code, 201)
        scheduled = ScheduledCampaign.objects.get(pk=response.json()['scheduled_campaign_id'])
        recipient_ids, attachments, cert_data = deserialize_payload(scheduled.payload)
        self.assertEqual(recipient_ids, [recipient.pk])
        self.assertEqual(attachments, [])
        self.assertEqual(cert_data['template_bytes'], template_bytes)
        self.assertEqual(
            {key: cert_data[key] for key in ('x', 'y', 'font_size', 'color')},
            {'x': '80', 'y': '45', 'font_size': '24', 'color': '#000000'},
        )

    def test_certificate_library_search_pagination_and_private_pdf_delivery(self):
        self.ensure_anonymous()
        certificates = []
        for index in range(26):
            certificate = GeneratedCertificate(
                user=self.user,
                recipient_name=f'Person {index:02d}',
                template=self.template,
                template_name_snapshot='Completion',
                generation_settings={'x': 80},
            )
            certificate.pdf_file.save(
                f'{index}.pdf',
                ContentFile(b'%PDF-library'),
                save=False,
            )
            certificate.save()
            certificates.append(certificate)

        page = self.client.get(
            reverse('certificate_management'),
            {'q': 'Person', 'template': self.template.pk, 'page': 2},
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['page_obj'].number, 2)
        self.assertEqual(len(page.context['certificates']), 1)

        certificate = certificates[0]
        for route, disposition in (
            ('preview_generated_certificate', 'inline'),
            ('download_generated_certificate', 'attachment'),
        ):
            response = self.client.get(reverse(route, args=[certificate.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'application/pdf')
            self.assertEqual(
                response['Content-Disposition'],
                f'{disposition}; filename="Completion.pdf"',
            )
            self.assertNotIn('Person', response['Content-Disposition'])
            self.assertIn('no-store', response['Cache-Control'])
            self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
            self.assertNotIn(self.temporary_storage.name, response['Content-Disposition'])
            response._resource_closers[0]()

    def test_pdf_download_filename_sanitizes_special_and_unicode_template_names(self):
        self.ensure_anonymous()
        certificate = GeneratedCertificate(
            user=self.user,
            recipient_name='Private Recipient Name',
            template=self.template,
            template_name_snapshot='Name/日本語:*?',
        )
        certificate.pdf_file.save('special.pdf', ContentFile(b'%PDF-special'), save=False)
        certificate.save()

        response = self.client.get(
            reverse('download_generated_certificate', args=[certificate.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("filename*=UTF-8''", response['Content-Disposition'])
        self.assertIn('Name_%E6%97%A5%E6%9C%AC%E8%AA%9E.pdf', response['Content-Disposition'])
        self.assertNotIn('Private', response['Content-Disposition'])
        response._resource_closers[0]()

    def test_pdf_download_uses_fallback_when_template_name_is_missing(self):
        self.ensure_anonymous()
        certificate = GeneratedCertificate(
            user=self.user,
            recipient_name='Private Recipient Name',
            template_name_snapshot='',
        )
        certificate.pdf_file.save('unnamed.pdf', ContentFile(b'%PDF-unnamed'), save=False)
        certificate.save()

        response = self.client.get(
            reverse('download_generated_certificate', args=[certificate.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="certificate.pdf"')
        self.assertNotIn('Private', response['Content-Disposition'])
        response._resource_closers[0]()

    def test_pdf_download_falls_back_to_linked_template_name(self):
        self.ensure_anonymous()
        certificate = GeneratedCertificate(
            user=self.user,
            recipient_name='Private Recipient Name',
            template=self.template,
            template_name_snapshot='',
        )
        certificate.pdf_file.save('linked-template.pdf', ContentFile(b'%PDF-linked'), save=False)
        certificate.save()

        response = self.client.get(
            reverse('download_generated_certificate', args=[certificate.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="Completion.pdf"')
        self.assertNotIn('Private', response['Content-Disposition'])
        response._resource_closers[0]()

    def test_zip_export_uses_sanitized_template_names_and_unique_duplicate_entries(self):
        self.ensure_anonymous()
        certificates = []
        for recipient_name in (
            'Private Recipient One',
            'Private Recipient Two',
            'Unselected Recipient',
        ):
            certificate = GeneratedCertificate(
                user=self.user,
                recipient_name=recipient_name,
                template=self.template,
                template_name_snapshot='Saturday_Sparks_Certificate',
            )
            certificate.pdf_file.save(
                f'{recipient_name}.pdf',
                ContentFile(b'%PDF-zip'),
                save=False,
            )
            certificate.save()
            certificates.append(certificate)

        selected_certificates = certificates[:2]
        response = self.client.post(
            reverse('export_generated_certificates_zip'),
            {'certificate_ids': [certificate.pk for certificate in selected_certificates]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertEqual(
            response['Content-Disposition'],
            'attachment; filename="certificates.zip"',
        )
        self.assertEqual(response.content[:4], b'PK\x03\x04')
        self.assertIn('no-store', response['Cache-Control'])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(
                archive.namelist(),
                ['Saturday_Sparks_Certificate.pdf', 'Saturday_Sparks_Certificate_2.pdf'],
            )
            self.assertEqual(
                [archive.read(name) for name in archive.namelist()],
                [b'%PDF-zip', b'%PDF-zip'],
            )
            self.assertFalse(any('Private' in name for name in archive.namelist()))
            self.assertFalse(any('Unselected' in name for name in archive.namelist()))

        over_limit = self.client.post(
            reverse('export_generated_certificates_zip'),
            {'certificate_ids': [str(index) for index in range(1, 52)]},
        )
        self.assertEqual(over_limit.status_code, 400)
        with patch(
            'django.db.models.fields.files.FieldFile.size',
            new_callable=PropertyMock,
            return_value=MAX_ZIP_BYTES + 1,
        ):
            oversized = self.client.post(
                reverse('export_generated_certificates_zip'),
                {'certificate_ids': [certificates[0].pk]},
            )
        self.assertEqual(oversized.status_code, 413)

    def test_zip_export_errors_are_not_attachment_downloads(self):
        self.ensure_anonymous()
        endpoint = reverse('export_generated_certificates_zip')

        for data, expected_status in (({}, 400), ({'certificate_ids': ['999999']}, 404)):
            with self.subTest(data=data):
                response = self.client.post(endpoint, data)
                self.assertEqual(response.status_code, expected_status)
                self.assertNotEqual(response['Content-Type'], 'application/zip')
                self.assertNotIn('Content-Disposition', response)
                self.assertTrue(response.content)

    def test_individual_and_bulk_delete_remove_private_files_and_records(self):
        self.ensure_anonymous()
        certificates = []
        for index in range(2):
            certificate = GeneratedCertificate(
                user=self.user,
                recipient_name=f'Delete {index}',
                template=self.template,
                template_name_snapshot='Completion',
            )
            certificate.pdf_file.save(
                f'{index}.pdf',
                ContentFile(b'%PDF-delete'),
                save=False,
            )
            certificate.save()
            certificates.append(certificate)

        individual_file = certificates[0].pdf_file.path
        individual_response = self.client.post(
            reverse('delete_generated_certificate', args=[certificates[0].pk])
        )
        self.assertRedirects(individual_response, reverse('certificate_management'))
        self.assertFalse(os.path.exists(individual_file))
        self.assertFalse(GeneratedCertificate.objects.filter(pk=certificates[0].pk).exists())

        bulk_file = certificates[1].pdf_file.path
        bulk_response = self.client.post(
            reverse('bulk_delete_generated_certificates'),
            {'certificate_ids': [certificates[1].pk]},
        )
        self.assertRedirects(bulk_response, reverse('certificate_management'))
        self.assertFalse(os.path.exists(bulk_file))
        self.assertFalse(GeneratedCertificate.objects.filter(pk=certificates[1].pk).exists())

    def test_database_failure_during_bulk_delete_restores_quarantined_pdf(self):
        self.ensure_anonymous()
        certificate = GeneratedCertificate(
            user=self.user,
            recipient_name='Keep on failure',
            template=self.template,
            template_name_snapshot='Completion',
        )
        certificate.pdf_file.save('keep.pdf', ContentFile(b'%PDF-keep'), save=False)
        certificate.save()
        pdf_path = certificate.pdf_file.path

        with patch('django.db.models.query.QuerySet.delete', side_effect=IntegrityError('database failure')):
            response = self.client.post(
                reverse('bulk_delete_generated_certificates'),
                {'certificate_ids': [certificate.pk]},
            )

        self.assertRedirects(response, reverse('certificate_management'))
        self.assertTrue(GeneratedCertificate.objects.filter(pk=certificate.pk).exists())
        self.assertTrue(os.path.isfile(pdf_path))
        self.assertEqual(len(self.private_files()), 2)

    def test_all_certificate_endpoints_require_login_and_allow_remote_when_authenticated(self):
        certificate = GeneratedCertificate.objects.create(
            user=self.user,
            recipient_name='Private',
            template=self.template,
            template_name_snapshot='Completion',
            pdf_file='generated-certificates/private.pdf',
        )
        requests = (
            ('get', reverse('certificate_management')),
            ('post', reverse('upload_certificate_template')),
            ('get', reverse('preview_certificate_template', args=[self.template.pk])),
            ('post', reverse('delete_certificate_template', args=[999999])),
            ('post', reverse('preview_certificate_generation')),
            ('post', reverse('generate_certificates')),
            ('get', reverse('preview_generated_certificate', args=[certificate.pk])),
            ('get', reverse('download_generated_certificate', args=[certificate.pk])),
            ('post', reverse('delete_generated_certificate', args=[999999])),
            ('post', reverse('bulk_delete_generated_certificates')),
            ('post', reverse('export_generated_certificates_zip')),
        )
        # Authenticated remote client is allowed (local_only replaced by login + ownership)
        for method, url in requests:
            remote_response = getattr(self.client, method)(
                url,
                REMOTE_ADDR='192.0.2.10',
            )
            self.assertNotEqual(remote_response.status_code, 403, (method, url))

        # Unauthenticated client redirects to /login/
        anon_client = Client()
        for method, url in requests:
            anon_response = getattr(anon_client, method)(url)
            self.assertEqual(anon_response.status_code, 302, (method, url))
            self.assertIn('/login/', anon_response.get('Location', ''), (method, url))

    def test_state_changing_certificate_endpoints_require_csrf_without_login(self):
        certificate = GeneratedCertificate.objects.create(
            user=self.user,
            recipient_name='Private',
            template=self.template,
            template_name_snapshot='Completion',
            pdf_file='generated-certificates/private.pdf',
        )
        csrf_client = Client(enforce_csrf_checks=True)
        requests = (
            (
                'post',
                reverse('preview_certificate_generation'),
                self.generation_data(preview_name='Preview'),
            ),
            ('post', reverse('generate_certificates'), self.generation_data(names='Recipient')),
            ('post', reverse('delete_generated_certificate', args=[certificate.pk]), {}),
            ('post', reverse('bulk_delete_generated_certificates'), {'certificate_ids': [certificate.pk]}),
            ('post', reverse('export_generated_certificates_zip'), {'certificate_ids': [certificate.pk]}),
        )
        for method, url, data in requests:
            self.assertEqual(getattr(csrf_client, method)(url, data).status_code, 403)
        self.assertTrue(GeneratedCertificate.objects.filter(pk=certificate.pk).exists())
