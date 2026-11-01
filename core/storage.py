import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage


class CertificatePrivateFileSystemStorage(FileSystemStorage):
    def url(self, name):
        raise ValueError('Private certificate files are not accessible via a URL.')


def certificate_private_storage():
    return CertificatePrivateFileSystemStorage(
        location=settings.CERTIFICATE_PRIVATE_ROOT,
        base_url=None,
    )


def certificate_template_upload_to(instance, _filename):
    extension = {
        'PNG': 'png',
        'JPEG': 'jpg',
    }[instance.image_format]
    return f'certificate-templates/{uuid.uuid4().hex}.{extension}'


def certificate_generated_pdf_upload_to(instance, _filename):
    return f'generated-certificates/{uuid.uuid4().hex}.pdf'
