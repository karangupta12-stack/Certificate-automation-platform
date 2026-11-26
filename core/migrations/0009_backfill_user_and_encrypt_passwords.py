from cryptography.fernet import Fernet
from django.conf import settings
from django.db import migrations


def _get_fernet():
    key = settings.ENCRYPTION_KEY
    if isinstance(key, str):
        key = key.encode('utf-8')
    return Fernet(key)


def backfill_user_and_encrypt_passwords(apps, schema_editor):
    app_label, model_name = settings.AUTH_USER_MODEL.split('.')
    User = apps.get_model(app_label, model_name)
    Recipient = apps.get_model('core', 'Recipient')
    EmailCampaign = apps.get_model('core', 'EmailCampaign')
    CertificateTemplate = apps.get_model('core', 'CertificateTemplate')
    GeneratedCertificate = apps.get_model('core', 'GeneratedCertificate')
    MailSettings = apps.get_model('core', 'MailSettings')

    target_user = (
        User.objects.filter(is_superuser=True).order_by('id').first()
        or User.objects.order_by('id').first()
    )

    has_rows = any(
        model.objects.filter(user__isnull=True).exists()
        for model in (
            Recipient,
            EmailCampaign,
            CertificateTemplate,
            GeneratedCertificate,
            MailSettings,
        )
    )
    if not has_rows:
        return

    if target_user is None:
        raise RuntimeError(
            'Cannot assign existing records: no user exists in the database.'
        )

    Recipient.objects.filter(user__isnull=True).update(user=target_user)
    EmailCampaign.objects.filter(user__isnull=True).update(user=target_user)
    CertificateTemplate.objects.filter(user__isnull=True).update(user=target_user)
    GeneratedCertificate.objects.filter(user__isnull=True).update(user=target_user)

    fernet = _get_fernet()
    unassigned_settings = list(
        MailSettings.objects.filter(user__isnull=True).order_by('id')
    )
    if unassigned_settings:
        existing_for_user = MailSettings.objects.filter(user=target_user).first()
        if existing_for_user is None:
            primary = unassigned_settings[0]
            if primary.email_password and not primary.encrypted_password:
                primary.encrypted_password = fernet.encrypt(
                    primary.email_password.encode('utf-8')
                ).decode('utf-8')
            primary.user = target_user
            primary.save(update_fields=['user', 'encrypted_password'])
            duplicates = unassigned_settings[1:]
        else:
            duplicates = unassigned_settings

        if duplicates:
            MailSettings.objects.filter(
                pk__in=[item.pk for item in duplicates]
            ).delete()


def reverse_backfill(apps, schema_editor):
    MailSettings = apps.get_model('core', 'MailSettings')
    fernet = _get_fernet()
    for ms in MailSettings.objects.all():
        if ms.encrypted_password and not ms.email_password:
            ms.email_password = fernet.decrypt(
                ms.encrypted_password.encode('utf-8')
            ).decode('utf-8')
            ms.save(update_fields=['email_password'])


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_add_user_and_encrypted_password_fields'),
    ]

    operations = [
        migrations.RunPython(backfill_user_and_encrypt_passwords, reverse_backfill),
    ]
