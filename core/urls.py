# core/urls.py
from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy
from . import google_oauth
from .profile import profile
from . import views
from . import certificate_views
from .password_reset import (
    BlacklistingPasswordResetConfirmView,
    RateLimitedPasswordResetForm,
    RateLimitedPasswordResetView,
)

urlpatterns = [
    path('profile/', profile, name='profile'),
    path('auth/google/login/', google_oauth.google_login, name='google_login'),
    path('auth/google/connect/', google_oauth.google_connect, name='google_connect'),
    path('auth/google/callback/', google_oauth.google_callback, name='google_callback'),
    path('auth/google/disconnect/', google_oauth.google_disconnect, name='google_disconnect'),
    path('auth/google/dismiss/', google_oauth.dismiss_google_onboarding, name='google_dismiss'),
    path('api/v1/auth/google/login/', google_oauth.GoogleLoginAPIView.as_view()),
    path('api/v1/auth/google/connect/', google_oauth.GoogleConnectAPIView.as_view()),
    path('api/v1/auth/google/callback/', google_oauth.GoogleCallbackAPIView.as_view()),
    path('api/v1/auth/google/disconnect/', google_oauth.GoogleDisconnectAPIView.as_view()),
    path('', views.landing, name='landing'),
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path(
        'accounts/password-reset/',
        RateLimitedPasswordResetView.as_view(
            template_name='registration/password_reset_form.html',
            form_class=RateLimitedPasswordResetForm,
            email_template_name='registration/password_reset_email.txt',
            subject_template_name='registration/password_reset_subject.txt',
            success_url=reverse_lazy('password_reset_done'),
        ),
        name='password_reset',
    ),
    path(
        'accounts/password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='registration/password_reset_done.html',
        ),
        name='password_reset_done',
    ),
    path(
        'accounts/reset/<uidb64>/<token>/',
        BlacklistingPasswordResetConfirmView.as_view(
            template_name='registration/password_reset_confirm.html',
            success_url=reverse_lazy('password_reset_complete'),
        ),
        name='password_reset_confirm',
    ),
    path(
        'accounts/reset/done/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='registration/password_reset_complete.html',
        ),
        name='password_reset_complete',
    ),
    path('logout/', views.logout_view, name='logout'),
    path('track/email-open/<str:tracking_token>/', views.track_email_open, name='track_email_open'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('upload/', views.upload_excel, name='upload_excel'),
    path('compose/', views.compose_email, name='compose_email'),
    path('campaign/<int:campaign_id>/schedule/', views.schedule_campaign_view, name='schedule_campaign'),
    path('campaign/<int:scheduled_campaign_id>/cancel/', views.cancel_scheduled_campaign_view, name='cancel_scheduled_campaign'),
    path('campaigns/scheduled/', views.scheduled_campaigns, name='scheduled_campaigns'),
    path('export/<int:campaign_id>/', views.export_report, name='export_report'),
    
    # --- NEW URLs ---
    path('contacts/', views.manage_contacts, name='manage_contacts'),
    path('contacts/add/', views.add_contact, name='add_contact'),
    path('contacts/edit/<int:id>/', views.edit_contact, name='edit_contact'),
    path('contacts/delete/<int:id>/', views.delete_contact, name='delete_contact'),
    path('contacts/delete-all/', views.delete_all_contacts, name='delete_all_contacts'),
    
    path('campaign/delete/<int:campaign_id>/', views.delete_campaign, name='delete_campaign'),
    path('campaign/failed/<int:campaign_id>/', views.get_failed_emails, name='get_failed_emails'),
    
    path('preview-certificate/', views.preview_certificate, name='preview_certificate'),
    path('certificates/', certificate_views.certificate_management, name='certificate_management'),
    path(
        'certificates/templates/upload/',
        certificate_views.upload_certificate_template,
        name='upload_certificate_template',
    ),
    path(
        'certificates/templates/<int:template_id>/preview/',
        certificate_views.preview_certificate_template,
        name='preview_certificate_template',
    ),
    path(
        'certificates/templates/<int:template_id>/delete/',
        certificate_views.delete_certificate_template_view,
        name='delete_certificate_template',
    ),
    path(
        'certificates/generate/preview/',
        certificate_views.preview_certificate_generation,
        name='preview_certificate_generation',
    ),
    path(
        'certificates/generate/',
        certificate_views.generate_certificates,
        name='generate_certificates',
    ),
    path(
        'certificates/library/<int:certificate_id>/preview/',
        certificate_views.preview_generated_certificate,
        name='preview_generated_certificate',
    ),
    path(
        'certificates/library/<int:certificate_id>/download/',
        certificate_views.download_generated_certificate,
        name='download_generated_certificate',
    ),
    path(
        'certificates/library/<int:certificate_id>/delete/',
        certificate_views.delete_generated_certificate_view,
        name='delete_generated_certificate',
    ),
    path(
        'certificates/library/delete/',
        certificate_views.bulk_delete_generated_certificates,
        name='bulk_delete_generated_certificates',
    ),
    path(
        'certificates/library/export-zip/',
        certificate_views.export_generated_certificates_zip,
        name='export_generated_certificates_zip',
    ),
    
    path('sent-mails/', views.sent_mails, name='sent_mails'),
    path('analytics/', views.analytics, name='analytics'),
    path('settings/', views.settings_page, name='settings_page'),
    path('settings/save/', views.save_settings, name='save_settings'),
    path('settings/test/', views.test_email_connection, name='test_email_connection'),
    path('settings/password/', views.change_password, name='change_password'),
]
