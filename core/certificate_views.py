import io
import ipaddress
import logging
import math
import re
import unicodedata
import zipfile
from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import (
    FileResponse,
    HttpResponse,
    HttpResponseForbidden,
    HttpResponseNotFound,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST
from PIL import ImageColor

from .models import CertificateTemplate, GeneratedCertificate
from .services.generated_certificates import (
    GeneratedCertificateCleanupError,
    GeneratedCertificateError,
    create_generated_certificate,
    delete_generated_certificates,
)
from .services.recipient_import import parse_recipient_upload
from .services.certificate_templates import (
    CertificateTemplateCleanupError,
    CertificateTemplateStorageError,
    MAX_TEMPLATE_BYTES,
    create_certificate_template,
    delete_certificate_template,
)


logger = logging.getLogger(__name__)
MAX_CERTIFICATE_NAMES = 200
MAX_NAME_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ZIP_CERTIFICATES = 50
MAX_ZIP_BYTES = 50 * 1024 * 1024
CERTIFICATE_PAGE_SIZE = 25


def local_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        remote_addr = request.META.get('REMOTE_ADDR', '')
        forwarded_headers = ('HTTP_FORWARDED', 'HTTP_X_FORWARDED_FOR', 'HTTP_X_REAL_IP')
        try:
            is_loopback = ipaddress.ip_address(remote_addr).is_loopback
        except ValueError:
            is_loopback = False
        if not is_loopback or any(request.META.get(header) for header in forwarded_headers):
            return HttpResponseForbidden('Certificate management is available only locally.')
        return view(request, *args, **kwargs)
    return wrapped


def _management_page(request, *, status=200, extra_context=None):
    search = request.GET.get('q', '').strip()[:100]
    template_id = request.GET.get('template', '').strip()
    certificates = GeneratedCertificate.objects.filter(user=request.user)
    if search:
        certificates = certificates.filter(
            Q(recipient_name__icontains=search)
            | Q(template_name_snapshot__icontains=search)
        )
    if template_id:
        if not template_id.isdecimal():
            return HttpResponse('Invalid template filter.', status=400)
        certificates = certificates.filter(template_id=int(template_id))
    page_obj = Paginator(
        certificates.order_by('-created_at', '-id'),
        CERTIFICATE_PAGE_SIZE,
    ).get_page(request.GET.get('page'))
    context = {
        'templates': CertificateTemplate.objects.filter(user=request.user).order_by('-created_at', '-id'),
        'certificates': page_obj.object_list,
        'page_obj': page_obj,
        'search': search,
        'selected_template': template_id,
        'max_certificate_names': MAX_CERTIFICATE_NAMES,
    }
    if extra_context:
        context.update(extra_context)
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(
            request,
            'partials/certificate_library_results.html',
            context,
            status=status,
        )
    return render(
        request,
        'certificate_management.html',
        context,
        status=status,
    )


@require_GET
@login_required
def certificate_management(request):
    return _management_page(request)


@require_POST
@login_required
def upload_certificate_template(request):
    try:
        create_certificate_template(
            request.FILES.get('template_file'),
            request.POST.get('name', ''),
            user=request.user,
        )
    except ValidationError as exc:
        for error in exc.messages:
            messages.error(request, error)
        return _management_page(request, status=400)
    except CertificateTemplateCleanupError:
        messages.error(
            request,
            'Upload failed and private-file cleanup needs administrator attention.',
        )
        return _management_page(request, status=500)
    except CertificateTemplateStorageError:
        messages.error(request, 'The template could not be saved.')
        return _management_page(request, status=500)

    messages.success(request, 'Certificate template uploaded successfully.')
    return redirect('certificate_management')


@require_GET
@login_required
def preview_certificate_template(request, template_id):
    template = get_object_or_404(CertificateTemplate, pk=template_id, user=request.user)
    response_metadata = {
        CertificateTemplate.ImageFormat.PNG: ('png', 'image/png'),
        CertificateTemplate.ImageFormat.JPEG: ('jpg', 'image/jpeg'),
    }.get(template.image_format)
    if response_metadata is None:
        return HttpResponseNotFound('Template preview is unavailable.')
    extension, content_type = response_metadata

    try:
        if template.template_file.size > MAX_TEMPLATE_BYTES:
            return HttpResponseNotFound('Template preview is unavailable.')
        with template.template_file.storage.open(template.template_file.name, 'rb') as image_file:
            content = image_file.read()
    except OSError:
        logger.exception('Could not read a stored certificate template for preview.')
        return HttpResponseNotFound('Template preview is unavailable.')

    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = f'inline; filename="certificate-template.{extension}"'
    response['Cache-Control'] = 'private, no-store, max-age=0, must-revalidate'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    response['X-Content-Type-Options'] = 'nosniff'
    response['X-Frame-Options'] = 'DENY'
    response['Content-Security-Policy'] = "default-src 'none'; sandbox"
    response['Referrer-Policy'] = 'no-referrer'
    return response


@require_POST
@login_required
def delete_certificate_template_view(request, template_id):
    try:
        delete_certificate_template(template_id, user=request.user)
    except CertificateTemplate.DoesNotExist:
        return HttpResponseNotFound('Certificate template not found.')
    except CertificateTemplateCleanupError as exc:
        logger.error('Certificate template deletion needs private-file reconciliation.')
        messages.error(request, str(exc))
        return _management_page(request, status=500)
    except CertificateTemplateStorageError as exc:
        messages.error(request, str(exc))
        return _management_page(request, status=500)

    messages.success(request, 'Certificate template deleted.')
    return redirect('certificate_management')


def _certificate_recipients(request):
    manual_names = request.POST.get('names', '')
    names_upload = request.FILES.get('names_file')
    if manual_names.strip() and names_upload:
        raise ValidationError('Enter names manually or upload a file, not both.')
    if names_upload:
        if names_upload.size > MAX_NAME_UPLOAD_BYTES:
            raise ValidationError('The names file must be no larger than 5 MB.')
        if not names_upload.name.lower().endswith(('.csv', '.xlsx', '.xlsm', '.xls')):
            raise ValidationError('Upload a CSV or Excel file.')
        try:
            recipients = parse_recipient_upload(names_upload, allow_csv=True)
            entries = [(recipient.name, recipient.email) for recipient in recipients]
        except Exception as exc:
            logger.warning(
                'Certificate names file could not be parsed (%s).',
                type(exc).__name__,
            )
            raise ValidationError('The names file could not be parsed.') from exc
    else:
        entries = [(name.strip(), '') for name in manual_names.splitlines() if name.strip()]
    names = [name for name, email in entries]
    if not names:
        raise ValidationError('Provide at least one recipient name.')
    if len(names) > MAX_CERTIFICATE_NAMES:
        raise ValidationError(
            f'Generate no more than {MAX_CERTIFICATE_NAMES} certificates per request.'
        )
    for name in names:
        if len(name) > 255:
            raise ValidationError('Recipient names must be 255 characters or fewer.')
    if any(not name.strip() for name in names):
        raise ValidationError('Every imported row must contain a recipient name.')
    return entries


def _generation_settings(data, template):
    try:
        x = float(data.get('x', ''))
        y = float(data.get('y', ''))
        font_size = int(data.get('font_size', ''))
        color = data.get('color', '')
        ImageColor.getrgb(color)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValidationError('Enter valid position, font size, and text color settings.') from exc
    if (
        not math.isfinite(x)
        or not math.isfinite(y)
        or not 0 <= x <= template.width
        or not 0 <= y <= template.height
        or not 1 <= font_size <= 512
    ):
        raise ValidationError(
            'Position must be within the template and font size must be from 1 to 512.'
        )
    return {'x': x, 'y': y, 'font_size': font_size, 'color': color}


def _private_pdf_response(certificate, *, attachment):
    try:
        pdf_file = certificate.pdf_file.storage.open(certificate.pdf_file.name, 'rb')
    except (OSError, ValueError):
        logger.exception('Could not open a stored generated certificate PDF.')
        return HttpResponseNotFound('Certificate PDF is unavailable.')

    disposition = 'attachment' if attachment else 'inline'
    filename = _certificate_download_filename(certificate)
    encoded_filename = quote(filename, safe='')
    content_disposition = f'{disposition}; filename="certificate.pdf"'
    if filename.isascii():
        content_disposition = f'{disposition}; filename="{filename}"'
    else:
        content_disposition += f"; filename*=UTF-8''{encoded_filename}"
    response = FileResponse(
        pdf_file,
        content_type='application/pdf',
        as_attachment=False,
        filename='certificate.pdf',
    )
    response['Content-Disposition'] = content_disposition
    response['Cache-Control'] = 'private, no-store, max-age=0, must-revalidate'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    response['X-Content-Type-Options'] = 'nosniff'
    response['X-Frame-Options'] = 'DENY'
    response['Content-Security-Policy'] = "default-src 'none'; sandbox"
    response['Referrer-Policy'] = 'no-referrer'
    return response


def _certificate_download_filename(certificate):
    template_name = certificate.template_name_snapshot
    if not template_name and certificate.template_id:
        template_name = certificate.template.name
    normalized_name = unicodedata.normalize('NFC', template_name or '')
    safe_characters = []
    for character in normalized_name:
        category = unicodedata.category(character)
        if category[0] in {'L', 'M', 'N'} or character in {' ', '_', '-'}:
            safe_characters.append(character)
        else:
            safe_characters.append('_')

    safe_name = re.sub(r'[_\s]+', '_', ''.join(safe_characters)).strip('_')
    safe_name = safe_name[:150].rstrip('_')
    if not safe_name:
        return 'certificate.pdf'
    if safe_name.upper() in {
        'CON', 'PRN', 'AUX', 'NUL',
        *(f'COM{number}' for number in range(1, 10)),
        *(f'LPT{number}' for number in range(1, 10)),
    }:
        safe_name = f'_{safe_name}'
    return f'{safe_name}.pdf'


def _unique_zip_filename(filename, used_names):
    normalized_name = filename.casefold()
    if normalized_name not in used_names:
        used_names.add(normalized_name)
        return filename
    stem, extension = filename.rsplit('.', 1)
    suffix = 2
    candidate = f'{stem}_{suffix}.{extension}'
    while candidate.casefold() in used_names:
        suffix += 1
        candidate = f'{stem}_{suffix}.{extension}'
    used_names.add(candidate.casefold())
    return candidate


@require_POST
@login_required
def preview_certificate_generation(request):
    try:
        template = CertificateTemplate.objects.get(pk=request.POST.get('template_id'), user=request.user)
        settings_snapshot = _generation_settings(request.POST, template)
        preview_name = request.POST.get('preview_name', '').strip()[:255]
        if not preview_name:
            raise ValidationError('Enter a preview name.')
        with template.template_file.storage.open(template.template_file.name, 'rb') as image_file:
            template_bytes = image_file.read()
        from .views import generate_certificate

        image_bytes = generate_certificate(
            template_bytes,
            preview_name,
            settings_snapshot['x'],
            settings_snapshot['y'],
            settings_snapshot['font_size'],
            settings_snapshot['color'],
            output_format='PNG',
        )
        if not image_bytes:
            raise ValidationError('The certificate preview could not be rendered.')
    except CertificateTemplate.DoesNotExist:
        return HttpResponseNotFound('Certificate template not found.')
    except ValidationError as exc:
        return HttpResponse('; '.join(exc.messages), status=400)
    except (OSError, ValueError):
        logger.exception('Could not read a certificate template for preview.')
        return HttpResponseNotFound('Certificate template preview is unavailable.')

    response = HttpResponse(image_bytes, content_type='image/png')
    response['Cache-Control'] = 'private, no-store, max-age=0, must-revalidate'
    response['X-Content-Type-Options'] = 'nosniff'
    response['X-Frame-Options'] = 'DENY'
    response['Content-Security-Policy'] = "default-src 'none'; sandbox"
    response['Referrer-Policy'] = 'no-referrer'
    return response


@require_POST
@login_required
def generate_certificates(request):
    try:
        template = CertificateTemplate.objects.get(pk=request.POST.get('template_id'), user=request.user)
        recipients = _certificate_recipients(request)
        settings_snapshot = _generation_settings(request.POST, template)
    except CertificateTemplate.DoesNotExist:
        return _management_page(
            request,
            status=404,
            extra_context={'generation_error': 'Select an available certificate template.'},
        )
    except ValidationError as exc:
        return _management_page(
            request,
            status=400,
            extra_context={'generation_error': '; '.join(exc.messages)},
        )
    except (ValueError, TypeError):
        return _management_page(
            request,
            status=400,
            extra_context={'generation_error': 'The names file could not be parsed.'},
        )

    generated_count = 0
    skipped_count = 0
    regenerate = request.POST.get('regenerate', '').lower() in {'true', '1', 'on'}
    failures = []
    cleanup_failed = False
    for name, email in recipients:
        try:
            certificate = create_generated_certificate(
                template, name, settings_snapshot, user=request.user,
                recipient_email=email, regenerate=regenerate,
            )
            if certificate is None:
                skipped_count += 1
            else:
                generated_count += 1
        except GeneratedCertificateError as exc:
            logger.error('Certificate generation failed for a recipient: %s', exc)
            failures.append(name)
            cleanup_failed = cleanup_failed or isinstance(
                exc,
                GeneratedCertificateCleanupError,
            )

    if generated_count:
        messages.success(
            request,
            f'Generated and saved {generated_count} certificate(s); no email was sent.',
        )
    if skipped_count:
        messages.info(request, f'{skipped_count} skipped (certificate already exists for this template).')
    if failures:
        messages.error(
            request,
            f'{len(failures)} certificate(s) failed. First failed name: {failures[0]}',
        )
    if cleanup_failed:
        messages.error(
            request,
            'Private-file cleanup failed; administrator attention is required.',
        )
    return redirect('certificate_management')


@require_GET
@login_required
def preview_generated_certificate(request, certificate_id):
    certificate = get_object_or_404(GeneratedCertificate, pk=certificate_id, user=request.user)
    return _private_pdf_response(certificate, attachment=False)


@require_GET
@login_required
def download_generated_certificate(request, certificate_id):
    certificate = get_object_or_404(GeneratedCertificate, pk=certificate_id, user=request.user)
    return _private_pdf_response(certificate, attachment=True)


def _certificate_ids(values, *, limit):
    if not values or len(values) > limit:
        raise ValidationError(f'Select between 1 and {limit} certificates.')
    try:
        identifiers = list(dict.fromkeys(int(value) for value in values))
    except (TypeError, ValueError) as exc:
        raise ValidationError('Invalid certificate selection.') from exc
    if any(identifier <= 0 for identifier in identifiers):
        raise ValidationError('Invalid certificate selection.')
    return identifiers


@require_POST
@login_required
def delete_generated_certificate_view(request, certificate_id):
    try:
        # Verify ownership first
        get_object_or_404(GeneratedCertificate, pk=certificate_id, user=request.user)
        delete_generated_certificates([certificate_id])
    except GeneratedCertificate.DoesNotExist:
        return HttpResponseNotFound('Certificate not found.')
    except GeneratedCertificateCleanupError as exc:
        messages.error(request, str(exc))
        return redirect('certificate_management')
    except GeneratedCertificateError as exc:
        messages.error(request, str(exc))
        return redirect('certificate_management')
    messages.success(request, 'Certificate deleted.')
    return redirect('certificate_management')


@require_POST
@login_required
def bulk_delete_generated_certificates(request):
    try:
        identifiers = _certificate_ids(
            request.POST.getlist('certificate_ids'),
            limit=MAX_ZIP_CERTIFICATES,
        )
        # Verify all selected certs belong to this user
        owned_ids = list(
            GeneratedCertificate.objects.filter(pk__in=identifiers, user=request.user)
            .values_list('pk', flat=True)
        )
        if set(identifiers) - set(owned_ids):
            messages.error(request, 'One or more selected certificates were not found.')
            return redirect('certificate_management')
        deleted_count = delete_generated_certificates(identifiers)
    except ValidationError as exc:
        messages.error(request, '; '.join(exc.messages))
    except GeneratedCertificate.DoesNotExist:
        messages.error(request, 'One or more selected certificates no longer exist.')
    except GeneratedCertificateCleanupError as exc:
        messages.error(request, str(exc))
    except GeneratedCertificateError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f'Deleted {deleted_count} certificate(s).')
    return redirect('certificate_management')


@require_POST
@login_required
def export_generated_certificates_zip(request):
    try:
        identifiers = _certificate_ids(
            request.POST.getlist('certificate_ids'),
            limit=MAX_ZIP_CERTIFICATES,
        )
    except ValidationError as exc:
        return HttpResponse('; '.join(exc.messages), status=400)
    certificates = list(
        GeneratedCertificate.objects.filter(pk__in=identifiers, user=request.user).order_by('pk')
    )
    if len(certificates) != len(identifiers):
        return HttpResponseNotFound('One or more selected certificates were not found.')
    try:
        selected_size = sum(certificate.pdf_file.size for certificate in certificates)
    except (OSError, ValueError):
        logger.exception('Could not determine the size of a stored certificate PDF.')
        return HttpResponseNotFound('A selected certificate PDF is unavailable.')
    if selected_size > MAX_ZIP_BYTES:
        return HttpResponse('Selected PDFs exceed the 50 MB ZIP limit.', status=413)

    archive = io.BytesIO()
    try:
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as zip_file:
            total_bytes = 0
            used_filenames = set()
            for certificate in certificates:
                with certificate.pdf_file.storage.open(certificate.pdf_file.name, 'rb') as pdf_file:
                    content = pdf_file.read(MAX_ZIP_BYTES - total_bytes + 1)
                total_bytes += len(content)
                if total_bytes > MAX_ZIP_BYTES:
                    return HttpResponse('Selected PDFs exceed the 50 MB ZIP limit.', status=413)
                filename = _unique_zip_filename(
                    _certificate_download_filename(certificate),
                    used_filenames,
                )
                zip_file.writestr(filename, content)
        if archive.tell() > MAX_ZIP_BYTES + 1024 * 1024:
            return HttpResponse('Generated ZIP exceeds the export size limit.', status=413)
    except OSError:
        logger.exception('Could not read a private PDF for ZIP export.')
        return HttpResponseNotFound('A selected certificate PDF is unavailable.')
    except zipfile.BadZipFile:
        logger.exception('Could not create a generated certificate ZIP.')
        return HttpResponse('The ZIP export could not be created.', status=500)

    response = HttpResponse(archive.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename="certificates.zip"'
    response['Cache-Control'] = 'private, no-store, max-age=0, must-revalidate'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Referrer-Policy'] = 'no-referrer'
    return response
