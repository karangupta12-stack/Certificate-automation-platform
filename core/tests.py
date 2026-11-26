import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import EmailCampaign, EmailLog, MailSettings, Recipient, ScheduledCampaign
from .services.scheduler import schedule_campaign
from .views import execute_scheduled_campaign, inject_tracking_pixel, process_email_batch, send_bulk_emails_task


class FakeEmailBackend:
    def __init__(self, *args, **kwargs):
        self.messages = []

    def open(self):
        return True

    def close(self):
        return None

    def send_messages(self, email_messages):
        self.messages.extend(email_messages)
        return len(email_messages)


class EmailOpenTrackingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='tracking_user',
            password='password123',
        )
        self.campaign = EmailCampaign.objects.create(
            user=self.user,
            subject='Certificate',
            body='<p>Congratulations</p>',
        )

    def test_tracking_token_is_generated_and_unique(self):
        first = EmailLog.objects.create(
            campaign=self.campaign,
            recipient_name='First',
            recipient_email='first@example.com',
            status='Sent',
        )
        second = EmailLog.objects.create(
            campaign=self.campaign,
            recipient_name='Second',
            recipient_email='second@example.com',
            status='Sent',
        )

        self.assertIsInstance(first.tracking_token, uuid.UUID)
        self.assertNotEqual(first.tracking_token, second.tracking_token)

    def test_new_email_log_defaults_preserve_legacy_opened_and_tracking_fields(self):
        email_log = EmailLog.objects.create(
            campaign=self.campaign,
            recipient_name='Recipient',
            recipient_email='recipient@example.com',
            status='Sent',
        )

        self.assertFalse(email_log.opened)
        self.assertIsNone(email_log.opened_at)
        self.assertIsNone(email_log.last_opened_at)
        self.assertEqual(email_log.open_count, 0)
        self.assertIsInstance(email_log.tracking_token, uuid.UUID)

    def test_tracking_endpoint_records_first_and_repeated_opens(self):
        email_log = EmailLog.objects.create(
            campaign=self.campaign,
            recipient_name='Recipient',
            recipient_email='recipient@example.com',
            status='Sent',
        )
        self.assertFalse(email_log.opened)

        response = self.client.get(
            reverse('track_email_open', kwargs={'tracking_token': email_log.tracking_token})
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/gif')
        self.assertTrue(response.content.startswith(b'GIF89a'))

        email_log.refresh_from_db()
        first_open = email_log.opened_at
        self.assertTrue(email_log.opened)
        self.assertIsNotNone(first_open)
        self.assertIsNotNone(email_log.last_opened_at)
        self.assertEqual(email_log.open_count, 1)

        response = self.client.get(
            reverse('track_email_open', kwargs={'tracking_token': email_log.tracking_token})
        )
        self.assertEqual(response.status_code, 200)
        email_log.refresh_from_db()
        self.assertTrue(email_log.opened)
        self.assertEqual(email_log.opened_at, first_open)
        self.assertEqual(email_log.open_count, 2)
        self.assertGreaterEqual(email_log.last_opened_at, first_open)

    def test_invalid_tracking_token_returns_transparent_image(self):
        response = self.client.get(reverse('track_email_open', kwargs={'tracking_token': uuid.uuid4()}))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/gif')
        self.assertTrue(response.content.startswith(b'GIF89a'))

        response = self.client.get('/track/email-open/not-a-uuid/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/gif')

    @override_settings(EMAIL_TRACKING_BASE_URL='https://mail.example.com/')
    def test_tracking_pixel_is_injected_into_html(self):
        token = uuid.uuid4()

        content = inject_tracking_pixel('<p>Hello</p>', token)

        self.assertIn(
            f'https://mail.example.com/track/email-open/{token}/',
            content,
        )
        self.assertIn('width="1" height="1"', content)

    @override_settings(EMAIL_TRACKING_BASE_URL='')
    def test_html_is_unchanged_without_tracking_base_url(self):
        content = '<p>Hello</p>'

        self.assertEqual(inject_tracking_pixel(content, uuid.uuid4()), content)

    def test_analytics_and_sent_mail_views_expose_open_metrics(self):
        self.client.force_login(self.user)
        EmailLog.objects.create(
            campaign=self.campaign,
            recipient_name='Opened',
            recipient_email='opened@example.com',
            status='Sent',
            opened=False,
            opened_at=timezone.now(),
        )
        EmailLog.objects.create(
            campaign=self.campaign,
            recipient_name='Not opened',
            recipient_email='not-opened@example.com',
            status='Sent',
        )
        self.campaign.success_count = 2
        self.campaign.total_recipients = 2
        self.campaign.save(update_fields=['success_count', 'total_recipients'])

        analytics_response = self.client.get(reverse('analytics'))
        sent_mails_response = self.client.get(reverse('sent_mails'))

        self.assertEqual(analytics_response.status_code, 200)
        self.assertEqual(analytics_response.context['total_sent'], 2)
        self.assertEqual(analytics_response.context['total_opened'], 1)
        self.assertEqual(analytics_response.context['total_not_opened'], 1)
        self.assertEqual(analytics_response.context['open_rate'], 50.0)
        self.assertEqual(
            analytics_response.context['campaigns'][0].total_opened,
            1,
        )
        self.assertEqual(sent_mails_response.status_code, 200)
        self.assertEqual(sent_mails_response.context['total_opened'], 1)
        self.assertEqual(sent_mails_response.context['open_rate'], 50.0)

    @patch('django.db.connection.close')
    @patch('core.views.EmailBackend', FakeEmailBackend)
    def test_process_email_batch_creates_compatible_email_log(self, close_mock):
        recipient = Recipient.objects.create(
            user=self.user,
            name='Recipient',
            email='recipient@example.com',
        )
        mail_settings = MailSettings.objects.create(
            user=self.user,
            email_host='localhost',
            email_port=25,
            email_user='sender@example.com',
        )
        mail_settings.set_password('password')
        mail_settings.save()

        success_count, failed_count = process_email_batch(
            [recipient],
            'Hello',
            '<p>Hello {{name}}</p>',
            [],
            None,
            mail_settings,
            self.campaign,
        )

        self.assertEqual(success_count, 1)
        self.assertEqual(failed_count, 0)
        email_log = EmailLog.objects.get(campaign=self.campaign, recipient_email=recipient.email)
        self.assertFalse(email_log.opened)
        self.assertIsNone(email_log.opened_at)
        self.assertIsNone(email_log.last_opened_at)
        self.assertEqual(email_log.open_count, 0)
        self.assertIsInstance(email_log.tracking_token, uuid.UUID)


class SchedulerStub:
    def __init__(self):
        self.jobs = {}

    def add_job(self, func, **kwargs):
        self.jobs[kwargs['id']] = kwargs

    def remove_job(self, job_id):
        del self.jobs[job_id]

    def get_job(self, job_id):
        return self.jobs.get(job_id)


class ScheduledCampaignTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='scheduler_user',
            password='password123',
        )
        self.campaign = EmailCampaign.objects.create(
            user=self.user,
            subject='Scheduled certificate',
            body='<p>Hello {{name}}</p>',
        )
        self.recipient = Recipient.objects.create(
            user=self.user,
            name='Recipient',
            email='recipient@example.com',
        )
        self.scheduled_at = timezone.now() + timedelta(hours=1)

    def test_future_campaign_creates_record_and_registers_job(self):
        scheduler = SchedulerStub()

        scheduled = schedule_campaign(
            self.campaign,
            self.scheduled_at,
            [self.recipient.id],
            scheduler=scheduler,
        )

        self.assertEqual(scheduled.status, ScheduledCampaign.Status.SCHEDULED)
        self.assertEqual(scheduled.campaign, self.campaign)
        self.assertIn(scheduled.job_id, scheduler.jobs)
        self.assertEqual(scheduler.jobs[scheduled.job_id]['args'], [scheduled.id])

    def test_past_datetime_is_rejected(self):
        with self.assertRaises(ValidationError):
            schedule_campaign(
                self.campaign,
                timezone.now() - timedelta(minutes=1),
                [self.recipient.id],
            )

    def test_duplicate_schedule_is_rejected(self):
        schedule_campaign(self.campaign, self.scheduled_at, [self.recipient.id])

        with self.assertRaises(ValidationError):
            schedule_campaign(self.campaign, self.scheduled_at, [self.recipient.id])

    def test_cancellation_updates_status_and_removes_job(self):
        scheduler = SchedulerStub()
        scheduled = schedule_campaign(
            self.campaign,
            self.scheduled_at,
            [self.recipient.id],
            scheduler=scheduler,
        )

        from .services.scheduler import cancel_scheduled_campaign
        cancelled = cancel_scheduled_campaign(scheduled, scheduler=scheduler)

        self.assertEqual(cancelled.status, ScheduledCampaign.Status.CANCELLED)
        self.assertNotIn(scheduled.job_id, scheduler.jobs)

    @patch('core.views.send_bulk_emails_task', return_value=True)
    def test_scheduled_job_sends_once_and_marks_sent(self, send_task):
        scheduled = schedule_campaign(self.campaign, self.scheduled_at, [self.recipient.id])

        self.assertTrue(execute_scheduled_campaign(scheduled.id))
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledCampaign.Status.SENT)
        self.assertIsNotNone(scheduled.sent_at)
        send_task.assert_called_once()
        self.assertFalse(execute_scheduled_campaign(scheduled.id))
        send_task.assert_called_once()

    @patch('core.views.send_bulk_emails_task', return_value=False)
    def test_scheduled_job_failure_marks_failed(self, send_task):
        scheduled = schedule_campaign(self.campaign, self.scheduled_at, [self.recipient.id])

        self.assertFalse(execute_scheduled_campaign(scheduled.id))
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledCampaign.Status.FAILED)
        self.assertIn('sending failed', scheduled.error_message)
        send_task.assert_called_once()

    @patch('core.views.send_bulk_emails_task')
    def test_cancelled_campaign_never_sends(self, send_task):
        scheduled = schedule_campaign(self.campaign, self.scheduled_at, [self.recipient.id])
        scheduled.status = ScheduledCampaign.Status.CANCELLED
        scheduled.save(update_fields=['status'])

        self.assertFalse(execute_scheduled_campaign(scheduled.id))
        send_task.assert_not_called()

    @patch('core.views.process_email_batch', return_value=(1, 0))
    def test_immediate_send_task_still_completes(self, process_batch):
        mail_settings = MailSettings.objects.create(
            user=self.user,
            email_user='sender@example.com',
        )
        mail_settings.set_password('password')
        mail_settings.save()

        self.assertTrue(send_bulk_emails_task(
            self.campaign.subject,
            self.campaign.body,
            [self.recipient],
            self.campaign.id,
        ))
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.success_count, 1)
        process_batch.assert_called_once()

    def test_schedule_and_cancel_endpoints(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('schedule_campaign', kwargs={'campaign_id': self.campaign.id}),
            data={
                'scheduled_at': self.scheduled_at.isoformat(),
                'recipient_ids': [self.recipient.id],
            },
        )

        self.assertEqual(response.status_code, 201)
        scheduled_id = response.json()['scheduled_campaign_id']
        self.assertEqual(
            self.client.get(reverse('scheduled_campaigns')).json()['scheduled_campaigns'][0]['id'],
            scheduled_id,
        )

        response = self.client.post(
            reverse('cancel_scheduled_campaign', kwargs={'scheduled_campaign_id': scheduled_id}),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], ScheduledCampaign.Status.CANCELLED)



class MailSettingsEncryptionTests(TestCase):
    def test_password_is_encrypted_at_rest_and_round_trips(self):
        user = get_user_model().objects.create_user(
            username='smtp_user',
            password='password123',
        )
        mail_settings = MailSettings.objects.create(
            user=user,
            email_user='smtp@example.com',
        )
        mail_settings.set_password('super-secret-app-password')
        mail_settings.save()

        mail_settings.refresh_from_db()
        self.assertNotEqual(mail_settings.encrypted_password, 'super-secret-app-password')
        self.assertEqual(mail_settings.get_password(), 'super-secret-app-password')
        self.assertIsNone(mail_settings.google_refresh_token)
        self.assertFalse(hasattr(mail_settings, 'email_password'))

        mail_settings.set_password('')
        self.assertEqual(mail_settings.encrypted_password, '')
        self.assertEqual(mail_settings.get_password(), '')
