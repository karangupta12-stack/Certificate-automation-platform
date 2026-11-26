import io
import logging
import os
import re
import unicodedata
import uuid
import warnings
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from PIL import Image, UnidentifiedImageError

from ..models import CertificateTemplate
from ..storage import certificate_private_storage


logger = logging.getLogger(__name__)

MAX_TEMPLATE_BYTES = 25 * 1024 * 1024
MAX_IMAGE_DIMENSION = 8000
MAX_IMAGE_PIXELS = 24_000_000
ALLOWED_IMAGE_FORMATS = {
    'PNG': CertificateTemplate.ImageFormat.PNG,
    'JPEG': CertificateTemplate.ImageFormat.JPEG,
}


class CertificateTemplateStorageError(Exception):
    pass


class CertificateTemplateCleanupError(CertificateTemplateStorageError):
    pass


def normalize_template_name(value):
    name = re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', value or '')).strip()
    if not name:
        raise ValidationError('Enter a template name.')
    if len(name) > 255:
        raise ValidationError('Template names must be 255 characters or fewer.')
    if any(unicodedata.category(character) in {'Cc', 'Cf', 'Cs'} for character in name):
        raise ValidationError('Template names cannot contain control characters.')
    return name


def validate_template_image(upload):
    if not upload or upload.size > MAX_TEMPLATE_BYTES:
        raise ValidationError('Choose an image no larger than 25 MB.')

    image_bytes = bytearray()
    for chunk in upload.chunks():
        image_bytes.extend(chunk)
        if len(image_bytes) > MAX_TEMPLATE_BYTES:
            raise ValidationError('Choose an image no larger than 25 MB.')
    if not image_bytes:
        raise ValidationError('The uploaded image is empty.')

    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(image_bytes))
            image_format = image.format
            width, height = image.size
            if image_format not in ALLOWED_IMAGE_FORMATS:
                raise ValidationError('Only PNG and JPEG images are supported.')
            if getattr(image, 'n_frames', 1) != 1:
                raise ValidationError('Animated or multi-frame images are not supported.')
            if (
                width <= 0
                or height <= 0
                or width > MAX_IMAGE_DIMENSION
                or height > MAX_IMAGE_DIMENSION
                or width * height > MAX_IMAGE_PIXELS
            ):
                raise ValidationError(
                    'Image dimensions must be at most 8,000 pixels per side '
                    'and 24 million pixels total.'
                )
            image.verify()
    except ValidationError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        UnidentifiedImageError,
        OSError,
        SyntaxError,
        ValueError,
    ) as exc:
        raise ValidationError('The uploaded file is not a valid PNG or JPEG image.') from exc

    return bytes(image_bytes), ALLOWED_IMAGE_FORMATS[image_format], width, height


def create_certificate_template(upload, name, user=None):
    normalized_name = normalize_template_name(name)
    image_bytes, image_format, width, height = validate_template_image(upload)
    extension = 'png' if image_format == CertificateTemplate.ImageFormat.PNG else 'jpg'
    storage = certificate_private_storage()
    storage_name = f'certificate-templates/{uuid.uuid4().hex}.{extension}'

    try:
        saved_name = storage.save(storage_name, ContentFile(image_bytes))
        with transaction.atomic():
            return CertificateTemplate.objects.create(
                user=user,
                name=normalized_name,
                template_file=saved_name,
                image_format=image_format,
                width=width,
                height=height,
            )
    except Exception as exc:
        try:
            if 'saved_name' in locals():
                storage.delete(saved_name)
        except Exception:
            logger.exception('Failed to clean up a certificate template after upload failure.')
            raise CertificateTemplateCleanupError(
                'The template could not be saved and private-file cleanup failed.'
            ) from exc
        logger.exception('Failed to save a certificate template.')
        raise CertificateTemplateStorageError(
            'The template could not be saved.'
        ) from exc


def delete_certificate_template(template_id, user=None):
    storage = certificate_private_storage()
    quarantine_path = None

    try:
        with transaction.atomic():
            qs = CertificateTemplate.objects.select_for_update()
            if user is not None:
                qs = qs.filter(user=user)
            template = qs.get(pk=template_id)
            original_path = Path(storage.path(template.template_file.name))
            if not original_path.is_file():
                raise CertificateTemplateStorageError(
                    'The private template file is missing; the record was not deleted.'
                )
            quarantine_path = original_path.with_name(
                f'.{uuid.uuid4().hex}.deleting'
            )
            os.replace(original_path, quarantine_path)
            template.delete()
    except CertificateTemplateStorageError:
        raise
    except CertificateTemplate.DoesNotExist:
        raise
    except Exception as exc:
        if quarantine_path and quarantine_path.exists():
            try:
                os.replace(quarantine_path, original_path)
            except Exception as restore_exc:
                logger.exception('Failed to restore a certificate template after deletion failure.')
                raise CertificateTemplateCleanupError(
                    'Deletion failed and the private template file could not be restored.'
                ) from restore_exc
        logger.exception('Failed to delete a certificate template.')
        raise CertificateTemplateStorageError(
            'The template could not be deleted.'
        ) from exc

    try:
        quarantine_path.unlink()
    except Exception as exc:
        logger.exception('A deleted certificate template remains in private quarantine.')
        raise CertificateTemplateCleanupError(
            'The template record was deleted, but private-file cleanup is pending.'
        ) from exc
