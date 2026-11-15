import uuid

from django.db import models

from .storage import (
    certificate_generated_pdf_upload_to,
    certificate_private_storage,
    certificate_template_upload_to,
)


class Recipient(models.Model):
    name = models.CharField(max_length=255, blank=True)
    college = models.CharField(max_length=255, blank=True)
    year = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    mobile = models.CharField(max_length=20, blank=True)
    event_name = models.CharField(max_length=255, blank=True)

    # 🔥 NEW: extra excel columns store honge yahan
    extra_data = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.email

class EmailCampaign(models.Model):
    subject = models.CharField(max_length=255)
    body = models.TextField()
    sent_at = models.DateTimeField(auto_now_add=True)
    total_recipients = models.IntegerField(default=0)
    success_count = models.IntegerField(default=0)
    failed_count = models.IntegerField(default=0)

    def __str__(self):
        return f"{self.subject} ({self.sent_at})"

class EmailLog(models.Model):
    campaign = models.ForeignKey(EmailCampaign, on_delete=models.CASCADE, related_name='logs')
    recipient_name = models.CharField(max_length=255)
    recipient_email = models.EmailField()
    status = models.CharField(max_length=20, choices=[('Sent', 'Sent'), ('Failed', 'Failed')])
    error_message = models.TextField(blank=True, null=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    opened = models.BooleanField(default=False)
    tracking_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    opened_at = models.DateTimeField(null=True, blank=True)
    last_opened_at = models.DateTimeField(null=True, blank=True)
    open_count = models.PositiveIntegerField(default=0)
    
class MailSettings(models.Model):
    email_host = models.CharField(max_length=255, default='smtp.gmail.com')
    email_port = models.IntegerField(default=587)
    email_user = models.EmailField()
    email_password = models.CharField(max_length=255)
    use_tls = models.BooleanField(default=True)
    
    def __str__(self):
        return self.email_user


class ScheduledCampaign(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = 'scheduled', 'Scheduled'
        SENDING = 'sending', 'Sending'
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    campaign = models.ForeignKey(EmailCampaign, on_delete=models.CASCADE, related_name='scheduled_campaigns')
    scheduled_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED)
    job_id = models.CharField(max_length=255, unique=True, blank=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['campaign'],
                condition=models.Q(status='scheduled'),
                name='one_active_schedule_per_campaign',
            ),
        ]

    def __str__(self):
        return f'{self.campaign.subject} ({self.status})'


class CertificateTemplate(models.Model):
    class ImageFormat(models.TextChoices):
        PNG = 'PNG', 'PNG'
        JPEG = 'JPEG', 'JPEG'

    name = models.CharField(max_length=255, db_index=True)
    template_file = models.ImageField(
        storage=certificate_private_storage,
        upload_to=certificate_template_upload_to,
    )
    image_format = models.CharField(max_length=5, choices=ImageFormat.choices)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class GeneratedCertificate(models.Model):
    recipient_name = models.CharField(max_length=255, db_index=True)
    template = models.ForeignKey(
        CertificateTemplate,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='generated_certificates',
    )
    template_name_snapshot = models.CharField(max_length=255, blank=True)
    pdf_file = models.FileField(
        storage=certificate_private_storage,
        upload_to=certificate_generated_pdf_upload_to,
    )
    generation_settings = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self):
        return self.recipient_name
