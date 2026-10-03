# core/urls.py
from django.urls import path
from . import views

urlpatterns = [
    path('', views.landing, name='landing'),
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
    
    path('sent-mails/', views.sent_mails, name='sent_mails'),
    path('analytics/', views.analytics, name='analytics'),
    path('settings/', views.settings_page, name='settings_page'),
    path('settings/save/', views.save_settings, name='save_settings'),
    path('settings/test/', views.test_email_connection, name='test_email_connection'),
]
