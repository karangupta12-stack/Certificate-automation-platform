"""
URL configuration for email_sender project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path

from core.api_auth import (
    LoginAPIView,
    LogoutAPIView,
    MeAPIView,
    PasswordResetAPIView,
    PasswordResetConfirmAPIView,
    RefreshAPIView,
    RegisterAPIView,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/auth/register/', RegisterAPIView.as_view(), name='api_auth_register'),
    path('api/v1/auth/login/', LoginAPIView.as_view(), name='api_auth_login'),
    path('api/v1/auth/refresh/', RefreshAPIView.as_view(), name='api_auth_refresh'),
    path('api/v1/auth/logout/', LogoutAPIView.as_view(), name='api_auth_logout'),
    path('api/v1/auth/me/', MeAPIView.as_view(), name='api_auth_me'),
    path(
        'api/v1/auth/password-reset/',
        PasswordResetAPIView.as_view(),
        name='api_auth_password_reset',
    ),
    path(
        'api/v1/auth/password-reset/confirm/',
        PasswordResetConfirmAPIView.as_view(),
        name='api_auth_password_reset_confirm',
    ),
    path('', include('core.urls')),
]
