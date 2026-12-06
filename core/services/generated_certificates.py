import logging
import os
import uuid
from pathlib import Path

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower, Trim

from ..models import CertificateTemplate, GeneratedCertificate


logger = logging.getLogger(__name__)


class GeneratedCertificateError(Exception):
    pass


class GeneratedCertificateCleanupError(GeneratedCertificateError):
    pass


@transaction.atomic
def create_generated_certificate(
    template, recipient_name, settings_snapshot, user=None, *, recipient_email='', regenerate=False,
):
    owner = user or template.user
    # Lock the template so concurrent requests cannot both issue the same recipient.
    template = CertificateTemplate.objects.select_for_update().get(pk=template.pk, user=owner)
    recipient_name = recipient_name.strip()
    recipient_email = (recipient_email or '').strip().lower()
    existing = GeneratedCertificate.objects.filter(user=owner, template=template).annotate(
        normalized_name=Lower(Trim('recipient_name')),
    )
    if recipient_email:
        # Older certificates have no email; retain name matching for those records.
        identity = Q(recipient_email=recipient_email) | Q(
            recipient_email='', normalized_name=recipient_name.lower(),
        )
    else:
        identity = Q(normalized_name=recipient_name.lower())
    if regenerate is not True and existing.filter(identity).exists():
        return None
    return _create_generated_certificate(template, recipient_name, settings_snapshot, owner, recipient_email)


def _create_generated_certificate(template, recipient_name, settings_snapshot, user, recipient_email):
    certificate = GeneratedCertificate(
        user=user,
        recipient_name=recipient_name,
        recipient_email=recipient_email,
        template=template,
        template_name_snapshot=template.name,
        generation_settings=settings_snapshot,
    )
    try:
        with template.template_file.storage.open(template.template_file.name, 'rb') as image_file:
            template_bytes = image_file.read()
        from ..views import generate_certificate

        pdf_bytes = generate_certificate(
            template_bytes,
            recipient_name,
            settings_snapshot['x'],
            settings_snapshot['y'],
            settings_snapshot['font_size'],
            settings_snapshot['color'],
        )
        if not pdf_bytes:
            raise GeneratedCertificateError('Certificate rendering failed.')
        if not pdf_bytes.startswith(b'%PDF-'):
            raise GeneratedCertificateError('Certificate renderer returned an invalid PDF.')

        pdf_field = GeneratedCertificate._meta.get_field('pdf_file')
        pdf_storage = pdf_field.storage
        expected_name = pdf_field.generate_filename(certificate, 'certificate.pdf')
        saved_name = None
        try:
            saved_name = pdf_storage.save(expected_name, ContentFile(pdf_bytes))
            certificate.pdf_file = saved_name
        except Exception:
            try:
                pdf_storage.delete(saved_name or expected_name)
            except Exception as cleanup_exc:
                logger.exception('Could not clean up a generated PDF after storage failure.')
                raise GeneratedCertificateCleanupError(
                    'The PDF could not be saved and private-file cleanup failed.'
                ) from cleanup_exc
            raise
        with transaction.atomic():
            certificate.save()
        return certificate
    except GeneratedCertificateError:
        raise
    except Exception as exc:
        pdf_name = certificate.pdf_file.name
        if pdf_name:
            try:
                certificate.pdf_file.storage.delete(pdf_name)
            except Exception as cleanup_exc:
                logger.exception('Could not clean up a generated PDF after a database failure.')
                raise GeneratedCertificateCleanupError(
                    'The record could not be saved and private-file cleanup failed.'
                ) from cleanup_exc
        logger.exception('Could not generate or save a certificate.')
        raise GeneratedCertificateError('The certificate could not be generated or saved.') from exc


def delete_generated_certificates(certificate_ids):
    storage = GeneratedCertificate._meta.get_field('pdf_file').storage
    quarantined = []
    try:
        with transaction.atomic():
            certificates = list(
                GeneratedCertificate.objects.select_for_update()
                .filter(pk__in=certificate_ids)
                .order_by('pk')
            )
            if len(certificates) != len(set(certificate_ids)):
                raise GeneratedCertificate.DoesNotExist

            for certificate in certificates:
                original_path = Path(storage.path(certificate.pdf_file.name))
                if not original_path.is_file():
                    raise GeneratedCertificateError(
                        'A private PDF is missing; no selected records were deleted.'
                    )
                quarantine_path = original_path.with_name(
                    f'.{uuid.uuid4().hex}.deleting'
                )
                os.replace(original_path, quarantine_path)
                quarantined.append((original_path, quarantine_path))

            GeneratedCertificate.objects.filter(
                pk__in=certificate_ids
            ).delete()
    except Exception as exc:
        restore_errors = []
        for original_path, quarantine_path in reversed(quarantined):
            if quarantine_path.exists():
                try:
                    os.replace(quarantine_path, original_path)
                except OSError as restore_exc:
                    restore_errors.append(restore_exc)
        if restore_errors:
            logger.exception('Could not restore a quarantined generated certificate file.')
            raise GeneratedCertificateCleanupError(
                'Deletion failed and at least one private PDF could not be restored.'
            ) from restore_errors[0]
        if isinstance(exc, (GeneratedCertificate.DoesNotExist, GeneratedCertificateError)):
            raise
        logger.exception('Could not delete generated certificates.')
        raise GeneratedCertificateError('The selected certificates could not be deleted.') from exc

    cleanup_errors = []
    for _original_path, quarantine_path in quarantined:
        try:
            quarantine_path.unlink()
        except OSError as exc:
            cleanup_errors.append(exc)
    if cleanup_errors:
        logger.error(
            'Deleted generated certificates remain in private quarantine (%s).',
            type(cleanup_errors[0]).__name__,
        )
        raise GeneratedCertificateCleanupError(
            'The records were deleted, but private-file cleanup needs administrator attention.'
        ) from cleanup_errors[0]
    return len(quarantined)
