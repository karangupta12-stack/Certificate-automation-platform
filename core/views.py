import re
import json
import logging
import time
from datetime import datetime
from urllib import request
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    get_user_model,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.http import url_has_allowed_host_and_scheme
from django.core.mail import EmailMultiAlternatives, get_connection
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from .models import Recipient, EmailCampaign, EmailLog
from .models import ScheduledCampaign
from .services.scheduler import (
    cancel_scheduled_campaign,
    deserialize_payload,
    schedule_campaign,
)
import threading
import hashlib
import uuid
import csv
from django.core.files.storage import default_storage
from PIL import Image, ImageDraw, ImageFont, ImageColor
import io, base64
from django.db.models import Count, Q, Sum
import traceback
from django.core.mail.backends.smtp import EmailBackend
from .models import MailSettings
from .services.google_mail import GmailBackend
import concurrent.futures
import zipfile
from django.db import connection as db_conn
from .services.recipient_import import import_recipients, parse_recipient_upload


logger = logging.getLogger(__name__)


def _timing_timestamp():
    return timezone.now().isoformat()


def _log_email_timing(event, campaign_id, **fields):
    details = ' '.join(
        f'{key}={value}' for key, value in {
            'campaign': campaign_id,
            'timestamp': _timing_timestamp(),
            **fields,
        }.items()
    )
    logger.info(
        '[EMAIL_TIMING] event=%s %s',
        event,
        details,
        extra={
            'timing_event': event,
            'campaign_id': campaign_id,
            'timing_timestamp': _timing_timestamp(),
            **fields,
        },
    )


def _log_schedule_timing(event, scheduled_campaign_id, **fields):
    details = ' '.join(
        f'{key}={value}' for key, value in {
            'scheduled_campaign': scheduled_campaign_id,
            'timestamp': _timing_timestamp(),
            **fields,
        }.items()
    )
    logger.info(
        '[SCHEDULE_TIMING] event=%s %s',
        event,
        details,
        extra={
            'timing_event': event,
            'scheduled_campaign_id': scheduled_campaign_id,
            'timing_timestamp': _timing_timestamp(),
            **fields,
        },
    )


TRANSPARENT_GIF = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==')


def inject_tracking_pixel(content, tracking_token):
    base_url = getattr(settings, 'EMAIL_TRACKING_BASE_URL', '').strip()
    if not base_url:
        return content

    tracking_url = f"{base_url.rstrip('/')}/track/email-open/{tracking_token}/"
    pixel = (
        f'<img src="{tracking_url}" width="1" height="1" alt="" '
        'style="display:block;width:1px;height:1px;border:0;" />'
    )
    return f'{content}{pixel}'


@require_GET
def track_email_open(request, tracking_token):
    try:
        tracking_token = uuid.UUID(str(tracking_token))
    except (TypeError, ValueError, AttributeError):
        return HttpResponse(TRANSPARENT_GIF, content_type='image/gif')

    with transaction.atomic():
        email_log = (
            EmailLog.objects.select_for_update()
            .filter(tracking_token=tracking_token, status='Sent')
            .first()
        )
        if email_log:
            now = timezone.now()
            update_fields = ['last_opened_at', 'open_count']
            email_log.last_opened_at = now
            email_log.open_count = F('open_count') + 1
            if not email_log.opened:
                email_log.opened = True
                update_fields.append('opened')
            if email_log.opened_at is None:
                email_log.opened_at = now
                update_fields.append('opened_at')
            email_log.save(update_fields=update_fields)

    return HttpResponse(TRANSPARENT_GIF, content_type='image/gif')


# --- CERTIFICATE GENERATION ---
def generate_certificate(template_bytes, student_name, x, y, font_size, color_hex, output_format='PDF'):
    try:
        img = Image.open(io.BytesIO(template_bytes))
        draw = ImageDraw.Draw(img)

        # Font Logic
        try:
            # Linux server ke liye path adjust karna pad sakta hai
            font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", size=int(font_size))
        except IOError:
            font = ImageFont.load_default()

        # Text Centering Logic
        text_bbox = draw.textbbox((0, 0), student_name, font=font)
        text_width = text_bbox[2] - text_bbox[0]
        text_height = text_bbox[3] - text_bbox[1]
        
        final_x = int(x) - (text_width / 2)
        final_y = int(y) - (text_height / 2)

        rgb_color = ImageColor.getrgb(color_hex)
        draw.text((final_x, final_y), student_name, fill=rgb_color, font=font)

        output_stream = io.BytesIO()
        
        # --- CHANGE IS HERE: Support PNG for Preview ---
        if output_format == 'PNG':
            img.save(output_stream, format='PNG')
        else:
            img.convert('RGB').save(output_stream, format='PDF')
            
        output_stream.seek(0)
        return output_stream.read()
    except Exception as e:
        print(f"Cert Error: {e}")
        return None



def process_email_batch(batch, subject, final_content, attachments, cert_data, mail_settings, campaign):
    from django.db import connection as db_conn

    batch_start_monotonic = time.perf_counter()
    _log_email_timing(
        'batch_start',
        campaign.id,
        batch_size=len(batch),
        attachment_count=len(attachments),
        has_certificate=bool(cert_data),
    )

    custom_backend = GmailBackend(mail_settings) if mail_settings.auth_method == 'oauth' else EmailBackend(
        host=mail_settings.email_host,
        port=mail_settings.email_port,
        username=mail_settings.email_user,
        password=mail_settings.get_password(),
        use_tls=mail_settings.use_tls,
        fail_silently=False
    )
    smtp_open_start = time.perf_counter()
    _log_email_timing('smtp_open_start', campaign.id, batch_size=len(batch))
    custom_backend.open()
    smtp_open_duration = time.perf_counter() - smtp_open_start
    _log_email_timing(
        'smtp_open_success',
        campaign.id,
        batch_size=len(batch),
        smtp_open_duration_ms=round(smtp_open_duration * 1000, 2),
    )
    
    success_count = 0
    failed_count = 0
    logs_to_save = []

    for recipient in batch:
        content = final_content
        status = 'Failed'
        error_msg = ''
        tracking_token = uuid.uuid4()
        send_start = None
        
        try:
            r_name = str(recipient.name).strip() if recipient.name else ''
            content = content.replace('{{name}}', r_name).replace('@Name', r_name).replace('@name', r_name)

            r_college = str(recipient.college).strip() if recipient.college else ''
            content = content.replace('{{college}}', r_college).replace('@College', r_college).replace('@college', r_college)

            r_year = str(recipient.year).strip() if recipient.year else ''
            content = content.replace('{{year}}', r_year).replace('@Year', r_year).replace('@year', r_year)

            r_event = str(recipient.event_name).strip() if recipient.event_name else ''
            content = content.replace('{{event_name}}', r_event).replace('@Event', r_event).replace('@event', r_event)
            
            r_mobile = str(recipient.mobile).strip() if recipient.mobile else ''
            content = content.replace('{{mobile}}', r_mobile).replace('@Mobile', r_mobile).replace('@mobile', r_mobile)
            content = inject_tracking_pixel(content, tracking_token)

            plain_text = re.sub(r'<[^>]+>', '', content)
            msg = EmailMultiAlternatives(
                subject, plain_text, mail_settings.email_user,
                [recipient.email], connection=custom_backend
            )
            msg.attach_alternative(content, "text/html")

            for att in attachments:
                msg.attach(att['name'], att['content'], att['content_type'])

            if cert_data:
                cert_pdf_bytes = generate_certificate(
                    cert_data['template_bytes'], r_name, cert_data['x'],
                    cert_data['y'], cert_data['font_size'], cert_data['color']
                )
                if cert_pdf_bytes:
                    filename = f"Certificate_{r_name.replace(' ', '_')}.pdf"
                    msg.attach(filename, cert_pdf_bytes, 'application/pdf')

            send_start = time.perf_counter()
            _log_email_timing(
                'send_start',
                campaign.id,
                recipient_id=recipient.id,
                has_attachment=bool(attachments),
                has_certificate=bool(cert_data),
            )
            msg.send()
            send_duration = time.perf_counter() - send_start
            _log_email_timing(
                'send_success',
                campaign.id,
                recipient_id=recipient.id,
                smtp_send_duration_ms=round(send_duration * 1000, 2),
            )
            status = 'Sent'
            success_count += 1
        
        except Exception as e:
            error_msg = str(e)
            failed_count += 1
            _log_email_timing(
                'send_failed',
                campaign.id,
                recipient_id=recipient.id,
                smtp_send_duration_ms=(
                    round((time.perf_counter() - send_start) * 1000, 2)
                    if send_start is not None else None
                ),
                error_type=type(e).__name__,
            )
            print(f"Failed: {recipient.email} - {e}")

        logs_to_save.append(EmailLog(
            campaign=campaign, 
            recipient_name=recipient.name, 
            recipient_email=recipient.email, 
            status=status, 
            error_message=error_msg,
            opened=False,
            tracking_token=tracking_token,
        ))

    custom_backend.close()
    
    # ✅ Batch complete hone pe turant DB save karo
    EmailLog.objects.bulk_create(logs_to_save)
    email_log_created_at = _timing_timestamp()
    for recipient in batch:
        _log_email_timing(
            'email_log_created',
            campaign.id,
            recipient_id=recipient.id,
            email_log_created_at=email_log_created_at,
        )
    
    # ✅ Thread ka DB connection free karo
    try:
        db_conn.close()
    except:
        pass
    
    _log_email_timing(
        'batch_complete',
        campaign.id,
        batch_size=len(batch),
        success_count=success_count,
        failed_count=failed_count,
        batch_duration_ms=round((time.perf_counter() - batch_start_monotonic) * 1000, 2),
    )
    return success_count, failed_count

# ---------------------------------------------------------
# MAIN TASK: Ye function Multi-Threading chalu karega
# ---------------------------------------------------------
def send_bulk_emails_task(subject, body, recipients, campaign_id, attachments=[], cert_data=None):
    task_start_monotonic = time.perf_counter()
    _log_email_timing(
        'task_start',
        campaign_id,
        recipient_count=len(recipients),
        attachment_count=len(attachments),
        has_certificate=bool(cert_data),
    )
    try:
        campaign = EmailCampaign.objects.get(id=campaign_id)
        BATCH_SIZE = 10  # Ek chunk mein 20 emails
        
        mail_settings = MailSettings.objects.filter(user=campaign.user).first()
        if not mail_settings or not mail_settings.email_user:
            print("ERROR: Settings page par email configure nahi hai!")
            return False

        unique_id = str(uuid.uuid4()).split('-')[0]
        clean_body = body.replace("<p>", "<div style='margin:0; padding:0; line-height:1.2;'>").replace("</p>", "</div>")
        clean_body = clean_body.replace("<p><br></p>", "<br>")
        email_footer = f"<br><br><div style='border-top:1px solid #ddd; color:#999; font-size:11px;'>Ref ID: {unique_id}</div>"
        final_content = clean_body + email_footer

        total_sent = 0
        total_failed = 0
        all_logs = []
        
        # Recipients ko batches mein todo
        chunks = [recipients[i:i + BATCH_SIZE] for i in range(0, len(recipients), BATCH_SIZE)]

        # 🔥 MAGIC HAPPENS HERE: Multi-Threading (4 workers ek sath kaam karenge)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = []
            for chunk in chunks:
                # 4 workers ko alag-alag batches de do
                futures.append(executor.submit(
                    process_email_batch, chunk, subject, final_content, attachments, cert_data, mail_settings, campaign
                ))
            
            # Jaise-jaise batches complete honge, result collect karo
            for future in concurrent.futures.as_completed(futures):
                # s_count, f_count, logs = future.result()
                s_count, f_count = future.result()
                total_sent += s_count
                total_failed += f_count
                # all_logs.extend(logs) # Saare logs ek badi list mein jod lo

        # 🔥 DATABASE MAGIC: 1000 logs ko bhi sirf 1 second mein save kar dega!
        EmailLog.objects.bulk_create(all_logs)  

        # Update Campaign final stats
        campaign.success_count = total_sent
        campaign.failed_count = total_failed
        campaign.save()
        _log_email_timing(
            'task_complete',
            campaign_id,
            success_count=total_sent,
            failed_count=total_failed,
            total_duration_ms=round((time.perf_counter() - task_start_monotonic) * 1000, 2),
        )
        return not (total_failed and total_sent == 0)

    except Exception as e:
        import traceback
        print(f"CRITICAL ERROR: {e}")
        traceback.print_exc()
        _log_email_timing(
            'task_failed',
            campaign_id,
            error_type=type(e).__name__,
            total_duration_ms=round((time.perf_counter() - task_start_monotonic) * 1000, 2),
        )
        return False


def execute_scheduled_campaign(scheduled_campaign_id):
    job_started_at = timezone.now()
    job_start_monotonic = time.perf_counter()
    _log_schedule_timing('job_started', scheduled_campaign_id)
    try:
        with transaction.atomic():
            scheduled_campaign = ScheduledCampaign.objects.select_for_update().select_related('campaign').get(
                pk=scheduled_campaign_id
            )
            if scheduled_campaign.status != ScheduledCampaign.Status.SCHEDULED:
                _log_schedule_timing(
                    'job_skipped',
                    scheduled_campaign_id,
                    status=scheduled_campaign.status,
                )
                return False
            scheduled_campaign.status = ScheduledCampaign.Status.SENDING
            scheduled_campaign.save(update_fields=['status', 'updated_at'])
            _log_schedule_timing(
                'execution_started',
                scheduled_campaign_id,
                scheduled_at=scheduled_campaign.scheduled_at.isoformat(),
                scheduler_delay_ms=round(
                    (job_started_at - scheduled_campaign.scheduled_at).total_seconds() * 1000,
                    2,
                ),
            )

        recipient_ids, attachments, cert_data = deserialize_payload(scheduled_campaign.payload)
        campaign_user = scheduled_campaign.campaign.user
        recipients = list(Recipient.objects.filter(id__in=recipient_ids, user=campaign_user))
        if len(recipients) != len(set(recipient_ids)):
            raise ValueError('One or more scheduled recipients no longer exist.')
        if not send_bulk_emails_task(
            scheduled_campaign.campaign.subject,
            scheduled_campaign.campaign.body,
            recipients,
            scheduled_campaign.campaign_id,
            attachments,
            cert_data,
        ):
            raise RuntimeError('Campaign sending failed.')
    except Exception as exc:
        _log_schedule_timing(
            'execution_failed',
            scheduled_campaign_id,
            error_type=type(exc).__name__,
            total_execution_time_ms=round(
                (time.perf_counter() - job_start_monotonic) * 1000,
                2,
            ),
        )
        ScheduledCampaign.objects.filter(pk=scheduled_campaign_id).update(
            status=ScheduledCampaign.Status.FAILED,
            error_message=str(exc)[:1000],
            updated_at=timezone.now(),
        )
        return False

    now = timezone.now()
    ScheduledCampaign.objects.filter(pk=scheduled_campaign_id).update(
        status=ScheduledCampaign.Status.SENT,
        sent_at=now,
        updated_at=now,
    )
    _log_schedule_timing(
        'execution_complete',
        scheduled_campaign_id,
        sent_at=now.isoformat(),
        total_execution_time_ms=round(
            (time.perf_counter() - job_start_monotonic) * 1000,
            2,
        ),
    )
    return True

# --- MAIN VIEWS ---
def landing(request):
    return render(request, 'landing.html')


def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    next_url = request.POST.get('next') or request.GET.get('next') or ''
    error = None
    username_input = ''

    if request.method == 'POST':
        username_input = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        auth_username = username_input
        if '@' in username_input:
            User = get_user_model()
            matched_user = User.objects.filter(email__iexact=username_input).first()
            if matched_user:
                auth_username = matched_user.get_username()
        user = authenticate(request, username=auth_username, password=password)
        if user is not None:
            login(request, user)
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            return redirect('dashboard')
        error = 'Invalid username or password.'

    return render(
        request,
        'login.html',
        {'error': error, 'username': username_input, 'next': next_url},
    )


def register_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    errors = []
    username = ''
    email = ''

    if request.method == 'POST':
        User = get_user_model()
        username = request.POST.get('username', '').strip()
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')
        password_confirm = request.POST.get('password_confirm', '')

        if not username:
            errors.append('Username is required.')
        elif User.objects.filter(username__iexact=username).exists():
            errors.append('A user with that username already exists.')

        if not email:
            errors.append('Email is required.')
        elif User.objects.filter(email__iexact=email).exists():
            errors.append('A user with that email already exists.')

        if password != password_confirm:
            errors.append('Passwords do not match.')

        if not errors:
            candidate = User(username=username, email=email)
            try:
                validate_password(password, user=candidate)
            except ValidationError as exc:
                errors.extend(exc.messages)

        if not errors:
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
            )
            login(request, user)
            return redirect('dashboard')

    return render(
        request,
        'register.html',
        {'errors': errors, 'username': username, 'email': email},
    )


@require_POST
def logout_view(request):
    logout(request)
    return redirect('landing')


def _request_data(request):
    if request.content_type == 'application/json':
        try:
            return json.loads(request.body or '{}')
        except json.JSONDecodeError:
            return {}
    return request.POST


@login_required
@require_GET
def scheduled_campaigns(request):
    campaigns = ScheduledCampaign.objects.select_related('campaign').filter(campaign__user=request.user).order_by('scheduled_at')
    if 'text/html' in request.headers.get('Accept', ''):
        return render(request, 'scheduled_campaigns.html', {'scheduled_campaigns': campaigns})

    response_data = {
        'scheduled_campaigns': [
            {
                'id': scheduled.id,
                'campaign_id': scheduled.campaign_id,
                'subject': scheduled.campaign.subject,
                'scheduled_at': scheduled.scheduled_at.isoformat(),
                'status': scheduled.status,
                'created_at': scheduled.created_at.isoformat(),
                'sent_at': scheduled.sent_at.isoformat() if scheduled.sent_at else None,
                'error_message': scheduled.error_message,
            }
            for scheduled in campaigns
        ]
    }
    return JsonResponse(response_data)


@login_required
@require_POST
def schedule_campaign_view(request, campaign_id):
    data = _request_data(request)
    try:
        scheduled_at = datetime.fromisoformat(str(data.get('scheduled_at', '')).replace('Z', '+00:00'))
        if hasattr(data, 'getlist'):
            recipient_ids = data.getlist('recipient_ids')
        else:
            recipient_ids = data.get('recipient_ids', [])
        if isinstance(recipient_ids, str):
            recipient_ids = json.loads(recipient_ids)
        if isinstance(recipient_ids, int):
            recipient_ids = [recipient_ids]
        raw_attachments = request.FILES.getlist('attachments')
        attachment_data = [
            {'name': attachment.name, 'content': attachment.read(), 'content_type': attachment.content_type}
            for attachment in raw_attachments
        ]
        cert_file = request.FILES.get('cert_template')
        cert_data = None
        if cert_file:
            cert_data = {
                'template_bytes': cert_file.read(),
                'x': data.get('cert_x', 960),
                'y': data.get('cert_y', 540),
                'font_size': data.get('cert_font_size', 60),
                'color': data.get('cert_color', '#000000'),
            }
        campaign = get_object_or_404(EmailCampaign, pk=campaign_id, user=request.user)
        # Validate recipient_ids belong to this campaign's owner
        if recipient_ids:
            validated_ids = list(
                Recipient.objects.filter(id__in=recipient_ids, user=campaign.user)
                .values_list('id', flat=True)
            )
            if set(int(r) for r in recipient_ids) - set(validated_ids):
                return JsonResponse({'success': False, 'error': 'One or more recipients do not belong to this account.'}, status=403)
            recipient_ids = validated_ids
        scheduled = schedule_campaign(
            campaign, scheduled_at, recipient_ids, attachment_data, cert_data
        )
    except (TypeError, ValueError, json.JSONDecodeError, ValidationError) as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=400)

    return JsonResponse({
        'success': True,
        'scheduled_campaign_id': scheduled.id,
        'scheduled_at': scheduled.scheduled_at.isoformat(),
        'status': scheduled.status,
    }, status=201)


@login_required
@require_POST
def cancel_scheduled_campaign_view(request, scheduled_campaign_id):
    scheduled = get_object_or_404(ScheduledCampaign, pk=scheduled_campaign_id, campaign__user=request.user)
    try:
        cancelled = cancel_scheduled_campaign(scheduled)
    except ValidationError as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=400)
    return JsonResponse({'success': True, 'id': cancelled.id, 'status': cancelled.status})


@login_required
def dashboard(request):
    total_contacts = Recipient.objects.filter(user=request.user).count()
    campaigns = EmailCampaign.objects.filter(user=request.user).annotate(
        total_opened=Count(
            'logs',
            filter=Q(logs__status='Sent', logs__opened_at__isnull=False),
        )
    ).order_by('-sent_at')
    
    # Ye 2 lines missing thi dashboard mein
    total_sent = campaigns.aggregate(Sum('success_count'))['success_count__sum'] or 0
    total_failed = campaigns.aggregate(Sum('failed_count'))['failed_count__sum'] or 0
    total_opened = sum(c.total_opened for c in campaigns)
    total_not_opened = max(total_sent - total_opened, 0)
    open_rate = round((total_opened / total_sent * 100) if total_sent else 0, 1)

    mail = MailSettings.objects.filter(user=request.user).first()
    show_google_onboarding = not (mail and ((mail.auth_method == 'oauth' and mail.google_refresh_token) or (mail.auth_method == 'smtp' and mail.email_user and mail.encrypted_password)))

    return render(request, 'dashboard.html', {
        'show_google_onboarding': show_google_onboarding,
        'total_contacts': total_contacts, 
        'campaigns': campaigns,
        'total_sent': total_sent,
        'total_failed': total_failed,
        'total_opened': total_opened,
        'total_not_opened': total_not_opened,
        'open_rate': open_rate,
    })

@login_required
def compose_email(request):
    all_recipients = Recipient.objects.filter(user=request.user).order_by('-id')

    if request.method == "POST":
        subject = request.POST.get('subject')
        body = request.POST.get('body')
        selected_ids = request.POST.getlist('selected_ids')
        
        # ---------------------------------------------------------
        # 🔥 SMART AUTO-ZIP ATTACHMENT LOGIC (Speed up upload)
        # ---------------------------------------------------------
        raw_attachments = request.FILES.getlist('attachments')
        attachment_data = []
        
        # Agar 1 se zyada files hain, toh unki ZIP file bana do
        if len(raw_attachments) > 1:
            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for f in raw_attachments:
                    zip_file.writestr(f.name, f.read())
            
            attachment_data.append({
                'name': 'All_Attachments.zip',
                'content': zip_buffer.getvalue(),
                'content_type': 'application/zip'
            })
        else:
            # Agar sirf 1 file hai toh normally attach karo (bina zip ke)
            for f in raw_attachments:
                attachment_data.append({'name': f.name, 'content': f.read(), 'content_type': f.content_type})
        # ---------------------------------------------------------
        
        cert_data = None
        cert_file = request.FILES.get('cert_template')
        if cert_file:
            cert_data = {
                'template_bytes': cert_file.read(),
                'x': request.POST.get('cert_x', 960),
                'y': request.POST.get('cert_y', 540),
                'font_size': request.POST.get('cert_font_size', 60),
                'color': request.POST.get('cert_color', '#000000')
            }

        if not selected_ids:
            messages.error(request, "Please select at least one recipient.")
            return render(request, 'compose.html', {'recipients': all_recipients})
            
        target_recipients = list(Recipient.objects.filter(id__in=selected_ids, user=request.user))
        
        campaign = EmailCampaign.objects.create(
            user=request.user,
            subject=subject,
            body=body,
            total_recipients=len(target_recipients)
        )

        if request.POST.get('send_mode') == 'schedule':
            return JsonResponse({'success': True, 'campaign_id': campaign.id})

        _log_email_timing(
            'send_now_requested',
            campaign.id,
            request_received_at=_timing_timestamp(),
            client_send_clicked_at=request.POST.get('send_clicked_at') or None,
            recipient_count=len(target_recipients),
        )
        t = threading.Thread(
            target=send_bulk_emails_task,
            args=(subject, body, target_recipients, campaign.id, attachment_data, cert_data)
        )
        t.setDaemon(True)
        t.start()
        _log_email_timing(
            'send_thread_started',
            campaign.id,
            thread_name=t.name,
        )

        msg = f"Campaign started for {len(target_recipients)} recipients"
        if cert_data:
            msg += " with certificates"
        if attachment_data:
            msg += f" and attachments"
        msg += "!"
        
        messages.success(request, msg)
        return redirect('dashboard')

    return render(request, 'compose.html', {'recipients': all_recipients})


@login_required
def upload_excel(request):
    if request.method == "POST" and request.FILES.get('excel_file'):
        excel_file = request.FILES['excel_file']

        try:
            digest = hashlib.sha256()
            for chunk in excel_file.chunks():
                digest.update(chunk)
            excel_file.seek(0)
            objs = parse_recipient_upload(excel_file, allow_csv=True)
            result = import_recipients(
                request.user, objs,
                duplicate_action=request.POST.get('duplicate_action', 'skip'),
                file_hash=digest.hexdigest(),
            )
            messages.success(request, result.summary())
            if result.repeated_file:
                messages.warning(request, 'This exact file was already uploaded earlier.')

        except Exception as e:
            messages.error(request, f"Excel import error: {str(e)}")

    return redirect('manage_contacts')


@login_required
def export_report(request, campaign_id):
    campaign = get_object_or_404(EmailCampaign, id=campaign_id, user=request.user)
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="Report_{campaign.id}.csv"'
    writer = csv.writer(response)
    writer.writerow(['Recipient Name', 'Email', 'Status', 'Time', 'Error Details'])
    for log in campaign.logs.all():
        writer.writerow([
            log.recipient_name, 
            log.recipient_email, 
            log.status, 
            log.timestamp, 
            log.error_message
        ])
    return response


@login_required
def manage_contacts(request):
    contacts = Recipient.objects.filter(user=request.user).order_by('-id')
    return render(request, 'manage_contacts.html', {'contacts': contacts})


@login_required
def add_contact(request):
    if request.method == "POST":
        contact = Recipient(**{
            field: request.POST.get(field, '')
            for field in ('name', 'college', 'year', 'email', 'mobile', 'event_name')
        })
        try:
            result = import_recipients(
                request.user, [contact],
                duplicate_action=request.POST.get('duplicate_action', 'skip'),
            )
            messages.success(request, result.summary())
        except ValidationError as exc:
            messages.error(request, '; '.join(exc.messages))
        return redirect('manage_contacts')
    return redirect('manage_contacts')


@login_required
def edit_contact(request, id):
    contact = get_object_or_404(Recipient, id=id, user=request.user)
    if request.method == "POST":
        contact.name = request.POST.get('name')
        contact.college = request.POST.get('college')
        contact.year = request.POST.get('year')
        contact.email = request.POST.get('email')
        contact.mobile = request.POST.get('mobile')
        contact.event_name = request.POST.get('event_name')
        try:
            with transaction.atomic():
                contact.save()
        except IntegrityError:
            messages.error(request, 'A contact with this email already exists. No changes were saved.')
            return redirect('manage_contacts')
        messages.success(request, "Contact updated successfully!")
        return redirect('manage_contacts')
    return redirect('manage_contacts')


@login_required
@require_POST
def delete_contact(request, id):
    contact = Recipient.objects.filter(pk=id, user=request.user).first()
    if contact:
        contact.delete()
        messages.success(request, "Contact deleted.")
    else:
        messages.info(request, "That contact was already deleted.")
    return redirect('manage_contacts')


@login_required
@require_POST
def delete_all_contacts(request):
    count = Recipient.objects.filter(user=request.user).count()
    Recipient.objects.filter(user=request.user).delete()
    messages.warning(request, f"All {count} contacts deleted.")
    return redirect('manage_contacts')


@login_required
@require_POST
def delete_campaign(request, campaign_id):
    campaign = get_object_or_404(EmailCampaign, id=campaign_id, user=request.user)
    campaign.delete()
    messages.success(request, "Campaign deleted successfully.")
    return redirect('dashboard')


@login_required
def get_failed_emails(request, campaign_id):
    campaign = get_object_or_404(EmailCampaign, id=campaign_id, user=request.user)
    failed_logs = campaign.logs.filter(status='Failed')
    return render(request, 'partials/failed_list.html', {'logs': failed_logs})


# core/views.py (Bottom mein add karein)

@login_required
def preview_certificate(request):
    if request.method == "POST" and request.FILES.get('cert_template'):
        try:
            image_file = request.FILES['cert_template']
            x = float(request.POST.get('x', 960))
            y = float(request.POST.get('y', 540))
            font_size = int(request.POST.get('font_size', 60))
            color = request.POST.get('color', '#000000')
            
            img = Image.open(image_file)
            draw = ImageDraw.Draw(img)
            
            # Font Loading
            try:
                font = ImageFont.truetype("arial.ttf", size=font_size)
            except Exception:
                font = ImageFont.load_default()
                
            dummy_text = "Amit Kumar Sharma"
            
            # Position Calculation (Supports both Old and New Pillow versions)
            try:
                text_bbox = draw.textbbox((0, 0), dummy_text, font=font)
                text_width = text_bbox[2] - text_bbox[0]
                text_height = text_bbox[3] - text_bbox[1]
            except AttributeError:
                # Fallback for older versions
                text_width, text_height = draw.textsize(dummy_text, font=font)
                
            final_x = x - (text_width / 2)
            final_y = y - (text_height / 2)
            
            draw.text((final_x, final_y), dummy_text, fill=color, font=font)
            
            buffered = io.BytesIO()
            img.save(buffered, format="PNG")
            img_str = base64.b64encode(buffered.getvalue()).decode('utf-8')
            
            return JsonResponse({'status': 'success', 'image': img_str})
            
        except Exception as e:
            print(traceback.format_exc()) # Terminal mein exact error dikhega
            return JsonResponse({'status': 'error', 'message': f"Processing Error: {str(e)}"})
            
    return JsonResponse({'status': 'error', 'message': 'No image uploaded'})


@login_required
def sent_mails(request):
    campaigns = EmailCampaign.objects.filter(user=request.user).annotate(
        total_opened=Count(
            'logs',
            filter=Q(logs__status='Sent', logs__opened_at__isnull=False),
        )
    ).order_by('-sent_at')
    
    total_campaigns = campaigns.count()
    total_sent = campaigns.aggregate(Sum('success_count'))['success_count__sum'] or 0
    total_failed = campaigns.aggregate(Sum('failed_count'))['failed_count__sum'] or 0
    total_recipients = campaigns.aggregate(Sum('total_recipients'))['total_recipients__sum'] or 0
    total_opened = sum(c.total_opened for c in campaigns)
    open_rate = round((total_opened / total_sent * 100) if total_sent else 0, 1)

    return render(request, 'sent_mails.html', {
        'campaigns': campaigns,
        'total_campaigns': total_campaigns,
        'total_sent': total_sent,
        'total_failed': total_failed,
        'total_recipients': total_recipients,
        'total_opened': total_opened,
        'open_rate': open_rate,
    })

@login_required
def analytics(request):
    campaigns = EmailCampaign.objects.filter(user=request.user).annotate(
        total_opened=Count(
            'logs',
            filter=Q(logs__status='Sent', logs__opened_at__isnull=False),
        )
    ).order_by('-sent_at')
    
    total_campaigns = campaigns.count()
    total_sent = campaigns.aggregate(Sum('success_count'))['success_count__sum'] or 0
    total_failed = campaigns.aggregate(Sum('failed_count'))['failed_count__sum'] or 0
    total_opened = sum(c.total_opened for c in campaigns)
    total_not_opened = max(total_sent - total_opened, 0)
    open_rate = round((total_opened / total_sent * 100) if total_sent else 0, 1)
    total_emails = total_sent + total_failed
    success_rate = round((total_sent / total_emails * 100) if total_emails > 0 else 0)

    # Chart Data (Last 5 Campaigns)
    recent_camps = campaigns[:5][::-1] # Reverse to show oldest to newest on chart
    chart_labels = [c.sent_at.strftime("%b %d") for c in recent_camps]
    chart_sent = [c.success_count for c in recent_camps]
    chart_failed = [c.failed_count for c in recent_camps]
    chart_opened = [c.total_opened for c in recent_camps]

    return render(request, 'analytics.html', {
        'campaigns': campaigns,
        'total_campaigns': total_campaigns,
        'total_sent': total_sent,
        'total_failed': total_failed,
        'total_opened': total_opened,
        'total_not_opened': total_not_opened,
        'open_rate': open_rate,
        'success_rate': success_rate,
        'chart_labels': chart_labels,
        'chart_sent': chart_sent,
        'chart_failed': chart_failed,
        'chart_opened': chart_opened,
    })

@login_required
def settings_page(request):
    # Dummy logic: You can connect this to a Settings Model later
    context = {
        'current_host': settings.EMAIL_HOST,
        'current_port': settings.EMAIL_PORT,
        'current_user': settings.EMAIL_HOST_USER,
    }
    return render(request, 'settings_page.html', context)

@login_required
def save_settings(request):
    # Settings save logic yahan aayega (e.g. Save to DB or .env)
    messages.success(request, "Settings updated successfully!")
    return redirect('settings_page')

from django.http import JsonResponse
@login_required
def test_email_connection(request):
    try:
        connection = get_connection()
        connection.open()
        connection.close()
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})
    
@login_required
def settings_page(request):
    mail_settings = (
        MailSettings.objects.filter(user=request.user).first()
        if request.user.is_authenticated
        else None
    )

    context = {
        'settings': mail_settings,
        'current_host': mail_settings.email_host if mail_settings else 'Not Set',
        'current_port': mail_settings.email_port if mail_settings else 'Not Set',
        'current_user': mail_settings.email_user if mail_settings else 'Not Set',
        'password_form': PasswordChangeForm(request.user),
    }
    return render(request, 'settings_page.html', context)


@login_required
@require_POST
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST)
    if form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, 'Your password has been changed.')
        return redirect('settings_page')

    mail_settings = MailSettings.objects.filter(user=request.user).first()
    return render(
        request,
        'settings_page.html',
        {
            'settings': mail_settings,
            'current_host': mail_settings.email_host if mail_settings else 'Not Set',
            'current_port': mail_settings.email_port if mail_settings else 'Not Set',
            'current_user': mail_settings.email_user if mail_settings else 'Not Set',
            'password_form': form,
        },
    )

@login_required
def save_settings(request):
    if request.method == "POST":
        settings_obj, created = MailSettings.objects.get_or_create(
            user=request.user,
            defaults={'email_user': ''},
        )
        
        settings_obj.auth_method = 'smtp'
        settings_obj.email_host = request.POST.get('email_host', 'smtp.gmail.com')
        settings_obj.email_port = request.POST.get('email_port', 587)
        settings_obj.email_user = request.POST.get('email_user', '')
        raw_password = request.POST.get('email_password', '')
        if raw_password:
            settings_obj.set_password(raw_password)
        settings_obj.use_tls = request.POST.get('use_tls') == 'True'
        
        settings_obj.save()
        messages.success(request, "Email Configuration Saved Successfully!")
        
    return redirect('settings_page')

@login_required
def test_email_connection(request):
    try:
        mail_settings = (
            MailSettings.objects.filter(user=request.user).first()
            if request.user.is_authenticated
            else None
        )
        if not mail_settings or not mail_settings.email_user:
            return JsonResponse({'success': False, 'error': 'Please save settings first!'})

        # Custom Backend Connection banayenge UI wali details se
        backend = GmailBackend(mail_settings) if mail_settings.auth_method == 'oauth' else EmailBackend(
            host=mail_settings.email_host,
            port=mail_settings.email_port,
            username=mail_settings.email_user,
            password=mail_settings.get_password(),
            use_tls=mail_settings.use_tls,
            fail_silently=False,
            timeout=10
        )
        # Check connection
        backend.open()
        if mail_settings.auth_method == 'oauth':
            backend.check_connection()
        backend.close()
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})
