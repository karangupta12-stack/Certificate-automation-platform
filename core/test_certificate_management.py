import io
import os
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import CertificateTemplate
from .services.certificate_templates import (
    MAX_IMAGE_DIMENSION,
    MAX_IMAGE_PIXELS,
    MAX_TEMPLATE_BYTES,
    CertificateTemplateStorageError,
    create_certificate_template,
    delete_certificate_template,
    validate_template_image,
)


class IncorrectlySizedUpload:
    size = 1

    def chunks(self):
        yield b'x' * (MAX_TEMPLATE_BYTES + 1)


def image_upload(image_format='PNG', *, filename=None, content_type=None, size=(20, 12)):
    output = io.BytesIO()
    Image.new('RGB', size, 'white').save(output, format=image_format)
    extension = 'jpg' if image_format == 'JPEG' else image_format.lower()
    return SimpleUploadedFile(
        filename or f'template.{extension}',
        output.getvalue(),
        content_type or ('image/jpeg' if image_format == 'JPEG' else 'image/png'),
    )


class CertificateTemplateManagementTests(TestCase):
    def setUp(self):
        self.temporary_storage = tempfile.TemporaryDirectory()
        self.storage_override = override_settings(
            CERTIFICATE_PRIVATE_ROOT=self.temporary_storage.name
        )
        self.storage_override.enable()
        self.field_storage_patches = [
            patch.object(
                CertificateTemplate._meta.get_field('template_file').storage,
                'location',
                self.temporary_storage.name,
            ),
        ]
        for storage_patch in self.field_storage_patches:
            storage_patch.start()
            self.addCleanup(storage_patch.stop)
        self.addCleanup(self.storage_override.disable)
        self.addCleanup(self.temporary_storage.cleanup)
        self.user = get_user_model().objects.create_user(
            username='cert_mgmt_user',
            password='password123',
        )
        self.client.force_login(self.user)

    def ensure_anonymous(self):
        self.client.force_login(self.user)

    def upload(self, upload=None, name='  Completion   Certificate  ', client=None):
        client = client or self.client
        return client.post(
            reverse('upload_certificate_template'),
            {'name': name, 'template_file': upload or image_upload()},
        )

    def private_files(self):
        return [
            os.path.join(directory, filename)
            for directory, _subdirs, filenames in os.walk(self.temporary_storage.name)
            for filename in filenames
        ]

    def test_certificate_endpoints_are_available_without_login(self):
        endpoint_requests = (
            ('get', reverse('certificate_management')),
            ('post', reverse('upload_certificate_template')),
            ('get', reverse('preview_certificate_template', args=[123])),
            ('post', reverse('delete_certificate_template', args=[123])),
        )
        for method, url in endpoint_requests:
            response = getattr(self.client, method)(url)
            self.assertNotEqual(response.status_code, 302, (method, url))
            self.assertNotIn('/admin/login/', response.get('Location', ''), (method, url))
        self.assertEqual(
            self.client.get(reverse('certificate_management')).status_code,
            200,
        )

    def test_certificate_management_requires_login_instead_of_local_only(self):
        anon_client = Client()
        response = anon_client.get(
            reverse('certificate_management'),
            REMOTE_ADDR='192.0.2.10',
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.get('Location', ''))

        # Logged-in remote client is allowed
        auth_response = self.client.get(
            reverse('certificate_management'),
            REMOTE_ADDR='192.0.2.10',
        )
        self.assertEqual(auth_response.status_code, 200)

    def test_application_pages_are_available_with_login(self):
        routes = (
            'landing',
            'dashboard',
            'compose_email',
            'manage_contacts',
            'sent_mails',
            'analytics',
            'scheduled_campaigns',
            'profile',
            'certificate_management',
        )
        for route in routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 200)

        self.assertRedirects(self.client.get(reverse('settings_page')), reverse('profile'))

        response = self.client.get(
            reverse('certificate_management'),
            HTTP_X_FORWARDED_FOR='127.0.0.1',
        )
        self.assertEqual(response.status_code, 200)

    def test_local_page_lists_templates_and_navigation_is_visible(self):
        dashboard = self.client.get(reverse('dashboard'))
        self.assertContains(dashboard, reverse('certificate_management'))

        # Anonymous local access to Certificate Management is allowed.
        page = self.client.get(reverse('certificate_management'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Certificate Management')
        self.assertContains(page, reverse('upload_certificate_template'))
        self.assertContains(page, reverse('certificate_management'))
        self.assertNotContains(page, self.temporary_storage.name)

    def test_valid_png_upload_uses_opaque_name_and_private_storage(self):
        self.ensure_anonymous()
        upload = image_upload(
            filename='../../sensitive-name.jpg',
            content_type='image/jpeg',
        )

        response = self.upload(upload=upload)

        self.assertRedirects(response, reverse('certificate_management'))
        template = CertificateTemplate.objects.get()
        self.assertEqual(template.name, 'Completion Certificate')
        self.assertEqual(template.image_format, CertificateTemplate.ImageFormat.PNG)
        self.assertEqual((template.width, template.height), (20, 12))
        self.assertTrue(template.template_file.name.startswith('certificate-templates/'))
        self.assertNotIn('sensitive-name', template.template_file.name)
        self.assertTrue(template.template_file.name.endswith('.png'))
        self.assertTrue(os.path.isfile(os.path.join(
            self.temporary_storage.name,
            template.template_file.name,
        )))
        with self.assertRaises(ValueError):
            template.template_file.url

    def test_valid_jpeg_upload_is_detected_from_image_content(self):
        self.ensure_anonymous()
        response = self.upload(
            upload=image_upload(
                'JPEG',
                filename='misleading.png',
                content_type='image/png',
            )
        )

        self.assertEqual(response.status_code, 302)
        template = CertificateTemplate.objects.get()
        self.assertEqual(template.image_format, CertificateTemplate.ImageFormat.JPEG)
        self.assertTrue(template.template_file.name.endswith('.jpg'))

    def test_upload_rejects_empty_or_invalid_names(self):
        self.ensure_anonymous()
        for name in ('   ', 'bad\x00name', 'x' * 256):
            response = self.upload(name=name)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(CertificateTemplate.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_upload_rejects_oversized_images_before_decoding(self):
        oversized = SimpleUploadedFile(
            'large.png',
            b'x' * (MAX_TEMPLATE_BYTES + 1),
            content_type='image/png',
        )

        with self.assertRaises(ValidationError):
            validate_template_image(oversized)
        self.assertEqual(CertificateTemplate.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_upload_rejects_malformed_and_unsupported_images(self):
        self.ensure_anonymous()
        malformed = SimpleUploadedFile(
            'broken.png',
            b'not an image',
            content_type='image/png',
        )
        unsupported = image_upload('GIF', filename='animated.gif', content_type='image/gif')

        self.assertEqual(self.upload(upload=malformed).status_code, 400)
        self.assertEqual(self.upload(upload=unsupported).status_code, 400)
        self.assertEqual(CertificateTemplate.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_upload_rejects_excessive_dimensions_and_total_pixels(self):
        self.ensure_anonymous()
        for dimensions in (
            (MAX_IMAGE_DIMENSION + 1, 1),
            (4900, 4900),
        ):
            fake_image = type(
                'ValidatedHeader',
                (),
                {'format': 'PNG', 'size': dimensions, 'verify': lambda _self: None},
            )()
            with patch('core.services.certificate_templates.Image.open', return_value=fake_image):
                response = self.upload(upload=image_upload())
            self.assertEqual(response.status_code, 400)
        self.assertGreater(4900 * 4900, MAX_IMAGE_PIXELS)
        self.assertEqual(CertificateTemplate.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_anonymous_preview_has_private_safe_headers(self):
        self.ensure_anonymous()
        self.assertEqual(self.upload().status_code, 302)
        template = CertificateTemplate.objects.get()

        response = self.client.get(
            reverse('preview_certificate_template', args=[template.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertEqual(
            response['Content-Disposition'],
            'inline; filename="certificate-template.png"',
        )
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertEqual(response['Referrer-Policy'], 'no-referrer')
        self.assertNotIn(self.temporary_storage.name, response.content.decode('latin-1'))

    def test_preview_rejects_records_with_unrecognized_image_format(self):
        self.ensure_anonymous()
        template = CertificateTemplate.objects.create(
            user=self.user,
            name='Invalid format',
            template_file='certificate-templates/missing.gif',
            image_format='GIF',
            width=1,
            height=1,
        )

        response = self.client.get(
            reverse('preview_certificate_template', args=[template.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_upload_and_delete_require_csrf(self):
        self.ensure_anonymous()
        csrf_client = Client(enforce_csrf_checks=True)

        response = self.upload(client=csrf_client)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(CertificateTemplate.objects.count(), 0)

        self.assertEqual(self.upload().status_code, 302)
        template = CertificateTemplate.objects.get()
        response = csrf_client.post(
            reverse('delete_certificate_template', args=[template.pk])
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(CertificateTemplate.objects.filter(pk=template.pk).exists())

    def test_database_failure_during_upload_cleans_private_file(self):
        self.ensure_anonymous()
        with patch(
            'core.services.certificate_templates.CertificateTemplate.objects.create',
            side_effect=IntegrityError('database failure'),
        ):
            response = self.upload()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(CertificateTemplate.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_storage_failure_during_upload_does_not_create_database_record(self):
        self.ensure_anonymous()
        with patch(
            'core.services.certificate_templates.certificate_private_storage'
        ) as private_storage:
            private_storage.return_value.save.side_effect = OSError('storage unavailable')
            response = self.upload()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(CertificateTemplate.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_delete_removes_database_record_and_private_file(self):
        self.ensure_anonymous()
        self.assertEqual(self.upload().status_code, 302)
        template = CertificateTemplate.objects.get()
        file_path = os.path.join(self.temporary_storage.name, template.template_file.name)
        self.assertTrue(os.path.isfile(file_path))

        response = self.client.post(
            reverse('delete_certificate_template', args=[template.pk])
        )

        self.assertRedirects(response, reverse('certificate_management'))
        self.assertFalse(CertificateTemplate.objects.filter(pk=template.pk).exists())
        self.assertFalse(os.path.exists(file_path))
        self.assertEqual(self.private_files(), [])

    def test_database_failure_during_delete_restores_private_file(self):
        self.ensure_anonymous()
        self.assertEqual(self.upload().status_code, 302)
        template = CertificateTemplate.objects.get()
        file_path = os.path.join(self.temporary_storage.name, template.template_file.name)

        with patch.object(CertificateTemplate, 'delete', side_effect=IntegrityError):
            with self.assertRaises(CertificateTemplateStorageError):
                delete_certificate_template(template.pk)

        self.assertTrue(CertificateTemplate.objects.filter(pk=template.pk).exists())
        self.assertTrue(os.path.isfile(file_path))
        self.assertEqual(
            {os.path.normcase(path) for path in self.private_files()},
            {os.path.normcase(file_path)},
        )

    def test_delete_requires_post_and_missing_private_file_preserves_record(self):
        self.ensure_anonymous()
        self.assertEqual(self.upload().status_code, 302)
        template = CertificateTemplate.objects.get()
        os.remove(os.path.join(self.temporary_storage.name, template.template_file.name))

        response = self.client.get(
            reverse('delete_certificate_template', args=[template.pk])
        )
        self.assertEqual(response.status_code, 405)
        self.assertTrue(CertificateTemplate.objects.filter(pk=template.pk).exists())

        response = self.client.post(
            reverse('delete_certificate_template', args=[template.pk])
        )
        self.assertEqual(response.status_code, 500)
        self.assertTrue(CertificateTemplate.objects.filter(pk=template.pk).exists())

    def test_validate_template_image_checks_declared_and_actual_size(self):
        with self.assertRaises(ValidationError):
            validate_template_image(IncorrectlySizedUpload())
