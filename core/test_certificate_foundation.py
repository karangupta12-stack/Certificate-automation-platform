import importlib
from pathlib import Path
from uuid import UUID

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, migrations
from django.test import TestCase

from .models import (
    CertificateTemplate,
    EmailCampaign,
    EmailLog,
    GeneratedCertificate,
    MailSettings,
    Recipient,
    ScheduledCampaign,
)
from .storage import (
    certificate_generated_pdf_upload_to,
    certificate_private_storage,
    certificate_template_upload_to,
)


class CertificateFoundationModelTests(TestCase):
    def test_private_storage_is_outside_the_project_and_has_no_public_url(self):
        private_root = Path(settings.CERTIFICATE_PRIVATE_ROOT).resolve()
        project_root = Path(settings.BASE_DIR).resolve()

        self.assertNotEqual(private_root, project_root)
        self.assertNotIn(project_root, private_root.parents)

        storage = certificate_private_storage()
        self.assertEqual(Path(storage.location).resolve(), private_root)
        with self.assertRaises(ValueError):
            storage.url('certificate-templates/private.png')

    def test_upload_paths_are_opaque_and_use_expected_extensions(self):
        template = CertificateTemplate(image_format=CertificateTemplate.ImageFormat.PNG)
        template_path = certificate_template_upload_to(template, '../../user.png')
        generated_path = certificate_generated_pdf_upload_to(
            GeneratedCertificate(),
            '../../recipient.pdf',
        )

        self.assertEqual(Path(template_path).parent.as_posix(), 'certificate-templates')
        self.assertEqual(Path(template_path).suffix, '.png')
        self.assertEqual(Path(generated_path).parent.as_posix(), 'generated-certificates')
        self.assertEqual(Path(generated_path).suffix, '.pdf')
        self.assertEqual(len(Path(template_path).stem), 32)
        self.assertEqual(len(Path(generated_path).stem), 32)
        UUID(hex=Path(template_path).stem)
        UUID(hex=Path(generated_path).stem)
        self.assertNotIn('user', template_path)
        self.assertNotIn('recipient', generated_path)

    def test_generated_certificate_template_deletion_preserves_snapshot(self):
        user = get_user_model().objects.create_user(
            username='foundation_user',
            password='password123',
        )
        template = CertificateTemplate.objects.create(
            user=user,
            name='Completion',
            template_file='certificate-templates/template.png',
            image_format=CertificateTemplate.ImageFormat.PNG,
            width=1920,
            height=1080,
        )
        certificate = GeneratedCertificate.objects.create(
            user=user,
            recipient_name='A Recipient',
            template=template,
            template_name_snapshot=template.name,
            pdf_file='generated-certificates/certificate.pdf',
            generation_settings={'font_size': 60},
        )

        template.delete()
        certificate.refresh_from_db()

        self.assertIsNone(certificate.template)
        self.assertEqual(certificate.template_name_snapshot, 'Completion')
        self.assertEqual(certificate.generation_settings, {'font_size': 60})
        self.assertIsNotNone(certificate.created_at)

    def test_certificate_indexes_and_private_storage_are_configured(self):
        self.assertTrue(CertificateTemplate._meta.get_field('name').db_index)
        self.assertTrue(CertificateTemplate._meta.get_field('created_at').db_index)
        self.assertTrue(GeneratedCertificate._meta.get_field('recipient_name').db_index)
        self.assertTrue(GeneratedCertificate._meta.get_field('created_at').db_index)
        self.assertIs(
            CertificateTemplate._meta.get_field('template_file').storage.__class__,
            certificate_private_storage().__class__,
        )
        self.assertIs(
            GeneratedCertificate._meta.get_field('pdf_file').storage.__class__,
            certificate_private_storage().__class__,
        )

    def test_migration_only_creates_the_two_additive_models(self):
        migration_module = importlib.import_module(
            'core.migrations.0007_certificate_management'
        )
        operations = migration_module.Migration.operations

        self.assertTrue(
            all(
                isinstance(operation, migrations.CreateModel)
                for operation in operations
            )
        )
        self.assertEqual(
            {operation.name for operation in operations},
            {'CertificateTemplate', 'GeneratedCertificate'},
        )

    def test_legacy_model_columns_remain_present_in_test_database(self):
        legacy_models = (
            Recipient,
            EmailCampaign,
            EmailLog,
            MailSettings,
            ScheduledCampaign,
        )
        with connection.cursor() as cursor:
            for model in legacy_models:
                actual_columns = {
                    column.name
                    for column in connection.introspection.get_table_description(
                        cursor,
                        model._meta.db_table,
                    )
                }
                expected_columns = {field.column for field in model._meta.local_fields}
                self.assertEqual(actual_columns, expected_columns, model.__name__)
