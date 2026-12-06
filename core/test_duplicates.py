import importlib
import io
import tempfile
from unittest.mock import patch

import pandas as pd
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    CertificateTemplate, ContactUpload, EmailCampaign, GeneratedCertificate,
    Recipient, RecipientDuplicateArchive, ScheduledCampaign,
)
from .services.generated_certificates import create_generated_certificate
from .test_certificate_generation import stored_template


def response_messages(response):
    return ' '.join(str(message) for message in get_messages(response.wsgi_request))


class ContactDuplicateTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='duplicate-owner')
        self.other = get_user_model().objects.create_user(username='other-owner')
        self.client.force_login(self.user)

    def upload(self, content, *, filename='contacts.xlsx', **data):
        return self.client.post(reverse('upload_excel'), {
            'excel_file': SimpleUploadedFile(filename, content), **data,
        })

    def workbook(self, rows):
        output = io.BytesIO()
        pd.DataFrame(rows).to_excel(output, index=False)
        return output.getvalue()

    def test_same_excel_uploaded_twice(self):
        content = self.workbook([{'Name': 'Ada', 'Email': ' ADA@example.com '}])
        first = self.upload(content)
        self.assertIn('Added: 1 new contacts | Skipped (Already Exists): 0 contacts', response_messages(first))
        second = self.upload(content, filename='renamed.xlsx')
        summary = response_messages(second)
        self.assertIn('Added: 0 new contacts | Skipped (Already Exists): 1 contacts', summary)
        self.assertIn('ada@example.com', summary)
        self.assertIn('This exact file was already uploaded earlier.', summary)
        self.assertEqual(Recipient.objects.count(), 1)
        self.assertEqual(ContactUpload.objects.count(), 1)
        self.assertEqual(len(ContactUpload.objects.get().file_hash), 64)

    def test_in_file_duplicates_use_first_row_by_default(self):
        content = self.workbook([
            {'Name': 'First', 'Email': 'DUP@example.com'},
            {'Name': 'Second', 'Email': ' dup@example.com '},
            {'Name': 'Third', 'Email': 'new@example.com'},
        ])
        response = self.upload(content)
        self.assertIn('Added: 2 new contacts | Skipped (Already Exists): 1 contacts', response_messages(response))
        self.assertEqual(Recipient.objects.get(email='dup@example.com').name, 'First')

    def test_same_email_and_upload_hash_are_isolated_per_user(self):
        content = self.workbook([{'Name': 'Shared', 'Email': 'shared@example.com'}])
        self.upload(content)
        self.client.force_login(self.other)
        response = self.upload(content)
        self.assertIn('Added: 1 new contacts', response_messages(response))
        self.assertEqual(Recipient.objects.filter(email='shared@example.com').count(), 2)
        self.assertEqual(ContactUpload.objects.count(), 2)
        self.assertNotIn('already uploaded earlier', response_messages(response))

    def test_csv_update_is_explicit_and_scoped_and_preserves_extra_columns(self):
        own = Recipient.objects.create(user=self.user, name='Original', email='ada@example.com')
        other = Recipient.objects.create(user=self.other, name='Other', email='ada@example.com')
        content = b'Name,Email,Department\nUpdated, ADA@example.com ,Physics\nLatest,ada@example.com,Math\n'
        skipped = self.upload(content, filename='contacts.csv')
        self.assertIn('Skipped (Already Exists): 2', response_messages(skipped))
        own.refresh_from_db()
        self.assertEqual(own.name, 'Original')
        updated = self.upload(content, filename='contacts.csv', duplicate_action='update')
        self.assertIn('Updated: 2 contacts', response_messages(updated))
        own.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(own.name, 'Latest')
        self.assertEqual(own.extra_data, {'department': 'Math'})
        self.assertEqual(other.name, 'Other')

    def test_single_add_skips_then_explicitly_updates(self):
        url = reverse('add_contact')
        self.client.post(url, {'name': 'First', 'email': 'single@example.com'})
        skipped = self.client.post(url, {'name': 'Second', 'email': ' SINGLE@example.com '})
        self.assertIn('Skipped (Already Exists): 1', response_messages(skipped))
        self.assertEqual(Recipient.objects.get().name, 'First')
        self.client.post(url, {'name': 'Updated', 'email': 'SINGLE@example.com', 'duplicate_action': 'update'})
        self.assertEqual(Recipient.objects.get().name, 'Updated')

    def test_save_normalizes_and_database_enforces_per_user_uniqueness(self):
        contact = Recipient.objects.create(user=self.user, email=' NORMAL@example.com ')
        self.assertEqual(contact.email, 'normal@example.com')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Recipient.objects.create(user=self.user, email='Normal@example.com')
        Recipient.objects.create(user=self.other, email='NORMAL@example.com')
        contact.email = ' UPDATED@example.com '
        contact.save(update_fields=['name'])
        contact.refresh_from_db()
        self.assertEqual(contact.email, 'updated@example.com')

    def test_invalid_duplicate_action_does_not_save_contacts_or_hash(self):
        response = self.upload(b'Name,Email\nAda,ada@example.com\n', filename='contacts.csv', duplicate_action='delete')
        self.assertIn('Choose skip or update', response_messages(response))
        self.assertFalse(Recipient.objects.exists())
        self.assertFalse(ContactUpload.objects.exists())

    def test_edit_to_existing_email_reports_conflict_without_changes(self):
        Recipient.objects.create(user=self.user, email='taken@example.com')
        contact = Recipient.objects.create(user=self.user, name='Original', email='own@example.com')
        response = self.client.post(reverse('edit_contact', args=[contact.pk]), {
            'name': 'Changed', 'email': ' TAKEN@example.com ',
            'college': '', 'year': '', 'mobile': '', 'event_name': '',
        })
        self.assertIn('already exists', response_messages(response))
        contact.refresh_from_db()
        self.assertEqual((contact.name, contact.email), ('Original', 'own@example.com'))


class CertificateDuplicateTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for model, field in ((CertificateTemplate, 'template_file'), (GeneratedCertificate, 'pdf_file')):
            storage_patch = patch.object(model._meta.get_field(field).storage, 'location', directory.name)
            storage_patch.start()
            self.addCleanup(storage_patch.stop)
        self.user = get_user_model().objects.create_user(username='certificate-owner')
        self.other = get_user_model().objects.create_user(username='certificate-other')
        self.client.force_login(self.user)
        self.template = stored_template(user=self.user)
        self.settings = {'x': 80, 'y': 40, 'font_size': 24, 'color': '#000000'}
        renderer = patch('core.views.generate_certificate', return_value=b'%PDF-test')
        self.renderer = renderer.start()
        self.addCleanup(renderer.stop)

    def generate(self, **data):
        return self.client.post(reverse('generate_certificates'), {
            'template_id': self.template.pk, **self.settings, **data,
        })

    def test_duplicate_certificate_names_skip_and_explicit_regenerate_works(self):
        first = self.generate(names='Ada\n ada ')
        self.assertIn('1 skipped (certificate already exists for this template)', response_messages(first))
        self.generate(names='Ada', regenerate='false')
        self.assertEqual(GeneratedCertificate.objects.count(), 1)
        self.assertEqual(self.renderer.call_count, 1)
        self.generate(names='Ada', regenerate='true')
        self.assertEqual(GeneratedCertificate.objects.count(), 2)

    def test_csv_uses_email_even_when_name_changes(self):
        for name in ('Original', 'Renamed'):
            self.generate(names_file=SimpleUploadedFile(
                'names.csv', f'Name,Email\n{name}, ADA@example.com \n'.encode(),
            ))
        certificate = GeneratedCertificate.objects.get()
        self.assertEqual(certificate.recipient_email, 'ada@example.com')
        self.assertEqual(self.renderer.call_count, 1)

    def test_service_prevents_duplicates_and_isolates_templates_and_users(self):
        args = (self.template, 'Ada', self.settings)
        self.assertIsNotNone(create_generated_certificate(*args, user=self.user, recipient_email='ada@example.com'))
        self.assertIsNone(create_generated_certificate(*args, user=self.user, recipient_email=' ADA@example.com '))
        other_template = stored_template(user=self.other)
        self.assertIsNotNone(create_generated_certificate(other_template, 'Ada', self.settings, user=self.other, recipient_email='ada@example.com'))
        new_template = stored_template(user=self.user)
        self.assertIsNotNone(create_generated_certificate(new_template, 'Ada', self.settings, user=self.user, recipient_email='ada@example.com'))
        with self.assertRaises(CertificateTemplate.DoesNotExist):
            create_generated_certificate(*args, user=self.other, regenerate=True)
        self.assertEqual(GeneratedCertificate.objects.count(), 3)

    def test_same_name_with_different_emails_is_not_a_duplicate(self):
        for email in ('one@example.com', 'two@example.com'):
            create_generated_certificate(self.template, 'Same Name', self.settings, user=self.user, recipient_email=email)
        self.assertEqual(GeneratedCertificate.objects.count(), 2)

    def test_legacy_name_only_certificate_is_detected(self):
        GeneratedCertificate.objects.create(
            user=self.user, template=self.template, recipient_name=' Ada ', pdf_file='legacy.pdf',
        )
        self.assertIsNone(create_generated_certificate(
            self.template, 'Ada', self.settings, user=self.user, recipient_email='ada@example.com',
        ))
        self.renderer.assert_not_called()


class RecipientDeduplicationMigrationTests(TransactionTestCase):
    def test_legacy_duplicates_are_archived_merged_and_scheduled_ids_repaired(self):
        historical_apps = MigrationExecutor(connection).loader.project_state([
            ('core', '0011_duplicate_tracking'),
        ]).apps
        HistoricalRecipient = historical_apps.get_model('core', 'Recipient')
        constraint = Recipient._meta.constraints[0]
        with connection.schema_editor() as editor:
            editor.remove_constraint(HistoricalRecipient, constraint)
        try:
            user = get_user_model().objects.create_user(username='legacy-owner')
            other = get_user_model().objects.create_user(username='legacy-other')
            kept = HistoricalRecipient.objects.create(user_id=user.pk, name='First', email=' ADA@example.com ', extra_data={'key': 'original'})
            duplicate = HistoricalRecipient.objects.create(user_id=user.pk, name='Second', email='ada@example.com', college='Math', extra_data={'key': 'conflict', 'new': 'value'})
            HistoricalRecipient.objects.create(user_id=other.pk, email='ADA@example.com')
            blank = HistoricalRecipient.objects.create(user_id=user.pk, email='')
            HistoricalRecipient.objects.create(user_id=user.pk, email='  ')
            campaign = EmailCampaign.objects.create(user=user, subject='Scheduled', body='Body')
            schedule = ScheduledCampaign.objects.create(campaign=campaign, scheduled_at=timezone.now(), job_id='legacy', payload={'recipient_ids': [kept.pk, duplicate.pk], 'attachments': []})
            migration = importlib.import_module('core.migrations.0012_deduplicate_recipients')
            with connection.schema_editor() as editor:
                migration.deduplicate_recipients(historical_apps, editor)
            kept.refresh_from_db()
            self.assertEqual((kept.email, kept.name, kept.college), ('ada@example.com', 'First', 'Math'))
            self.assertEqual(kept.extra_data, {'key': 'original', 'new': 'value'})
            self.assertEqual(Recipient.objects.filter(email='ada@example.com').count(), 2)
            self.assertEqual(Recipient.objects.filter(user=user, email='').get().pk, blank.pk)
            self.assertEqual(RecipientDuplicateArchive.objects.count(), 4)
            snapshot = RecipientDuplicateArchive.objects.get(original_recipient_id=duplicate.pk).data
            self.assertEqual(snapshot['name'], 'Second')
            self.assertEqual(snapshot['extra_data']['key'], 'conflict')
            schedule.refresh_from_db()
            self.assertEqual(schedule.payload['recipient_ids'], [kept.pk])
            self.assertEqual(schedule.payload['attachments'], [])
        finally:
            # Restore schema even if an assertion fails, isolating later tests.
            Recipient.objects.all().delete()
            with connection.schema_editor() as editor:
                editor.add_constraint(Recipient, constraint)
