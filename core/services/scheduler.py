import base64
import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django_apscheduler.jobstores import DjangoJobStore

from ..models import EmailCampaign, ScheduledCampaign


logger = logging.getLogger(__name__)


def build_scheduler(scheduler_class=BackgroundScheduler):
    return scheduler_class(
        timezone=ZoneInfo(settings.TIME_ZONE),
        jobstores={'default': DjangoJobStore()},
    )


def serialize_payload(recipient_ids, attachments=None, cert_data=None):
    payload = {
        'recipient_ids': [int(recipient_id) for recipient_id in recipient_ids],
        'attachments': [
            {
                'name': attachment['name'],
                'content': base64.b64encode(attachment['content']).decode('ascii'),
                'content_type': attachment['content_type'],
            }
            for attachment in (attachments or [])
        ],
        'cert_data': None,
    }
    if cert_data:
        payload['cert_data'] = {
            **{key: cert_data[key] for key in ('x', 'y', 'font_size', 'color')},
            'template_bytes': base64.b64encode(cert_data['template_bytes']).decode('ascii'),
        }
    return payload


def deserialize_payload(payload):
    attachments = [
        {
            'name': attachment['name'],
            'content': base64.b64decode(attachment['content']),
            'content_type': attachment['content_type'],
        }
        for attachment in payload.get('attachments', [])
    ]
    cert_data = payload.get('cert_data')
    if cert_data:
        cert_data = {
            **{key: cert_data[key] for key in ('x', 'y', 'font_size', 'color')},
            'template_bytes': base64.b64decode(cert_data['template_bytes']),
        }
    return payload.get('recipient_ids', []), attachments, cert_data


def register_scheduled_job(scheduler, scheduled_campaign):
    # The scheduled entry point uses send_bulk_emails_task/process_email_batch,
    # which selects Gmail OAuth or SMTP from the campaign owner's MailSettings.
    from ..views import execute_scheduled_campaign

    logger.info(
        '[SCHEDULE_TIMING] event=job_registered scheduled_campaign=%s scheduled_at=%s job_id=%s',
        scheduled_campaign.id,
        scheduled_campaign.scheduled_at.isoformat(),
        scheduled_campaign.job_id,
        extra={
            'timing_event': 'job_registered',
            'scheduled_campaign_id': scheduled_campaign.id,
            'scheduled_at': scheduled_campaign.scheduled_at.isoformat(),
            'job_id': scheduled_campaign.job_id,
        },
    )
    scheduler.add_job(
        execute_scheduled_campaign,
        trigger='date',
        run_date=scheduled_campaign.scheduled_at,
        args=[scheduled_campaign.id],
        id=scheduled_campaign.job_id,
        replace_existing=True,
        misfire_grace_time=300,
    )


def schedule_campaign(campaign, scheduled_at, recipient_ids, attachments=None, cert_data=None, scheduler=None):
    if timezone.is_naive(scheduled_at):
        scheduled_at = timezone.make_aware(scheduled_at, ZoneInfo(settings.TIME_ZONE))
    scheduled_at = scheduled_at.astimezone(timezone.get_current_timezone())
    if scheduled_at <= timezone.now():
        raise ValidationError('Scheduled time must be in the future.')
    if not isinstance(campaign, EmailCampaign):
        raise ValidationError('A valid campaign is required.')
    if not recipient_ids:
        raise ValidationError('At least one recipient is required.')
    if campaign.success_count or campaign.failed_count:
        raise ValidationError('This campaign has already been sent.')

    with transaction.atomic():
        if ScheduledCampaign.objects.select_for_update().filter(
            campaign=campaign,
            status=ScheduledCampaign.Status.SCHEDULED,
        ).exists():
            raise ValidationError('This campaign is already scheduled.')
        scheduled_campaign = ScheduledCampaign.objects.create(
            campaign=campaign,
            scheduled_at=scheduled_at,
            job_id=f'scheduled-campaign-{campaign.pk}-{timezone.now().timestamp()}',
            payload=serialize_payload(recipient_ids, attachments, cert_data),
        )
        if scheduler is not None:
            register_scheduled_job(scheduler, scheduled_campaign)
    return scheduled_campaign


def cancel_scheduled_campaign(scheduled_campaign, scheduler=None):
    with transaction.atomic():
        scheduled_campaign = ScheduledCampaign.objects.select_for_update().get(pk=scheduled_campaign.pk)
        if scheduled_campaign.status != ScheduledCampaign.Status.SCHEDULED:
            raise ValidationError('Only scheduled campaigns can be cancelled.')
        scheduled_campaign.status = ScheduledCampaign.Status.CANCELLED
        scheduled_campaign.save(update_fields=['status', 'updated_at'])
    if scheduler is not None:
        from apscheduler.jobstores.base import JobLookupError
        try:
            scheduler.remove_job(scheduled_campaign.job_id)
        except JobLookupError:
            pass
    return scheduled_campaign


def reconcile_scheduled_campaigns(scheduler):
    from apscheduler.jobstores.base import JobLookupError

    logger.info(
        '[SCHEDULE_TIMING] event=reconciliation_start timestamp=%s',
        timezone.now().isoformat(),
    )
    removed_count = 0
    registered_count = 0
    for cancelled_campaign in ScheduledCampaign.objects.filter(status=ScheduledCampaign.Status.CANCELLED):
        if scheduler.get_job(cancelled_campaign.job_id) is not None:
            try:
                scheduler.remove_job(cancelled_campaign.job_id)
                removed_count += 1
            except JobLookupError:
                pass

    for scheduled_campaign in ScheduledCampaign.objects.filter(
        status=ScheduledCampaign.Status.SCHEDULED,
    ):
        if scheduler.get_job(scheduled_campaign.job_id) is None:
            register_scheduled_job(scheduler, scheduled_campaign)
            registered_count += 1
    logger.info(
        '[SCHEDULE_TIMING] event=reconciliation_complete timestamp=%s removed_count=%s registered_count=%s',
        timezone.now().isoformat(),
        removed_count,
        registered_count,
    )
