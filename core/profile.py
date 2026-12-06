from django import forms
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.shortcuts import redirect, render

from .models import MailSettings


class ProfileNameForm(forms.Form):
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)


@login_required
def profile(request):
    user = request.user
    name_form = ProfileNameForm(initial={'first_name': user.first_name, 'last_name': user.last_name})
    password_form_class = PasswordChangeForm if user.has_usable_password() else SetPasswordForm
    password_form = password_form_class(user)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'name':
            name_form = ProfileNameForm(request.POST)
            if name_form.is_valid():
                user.first_name = name_form.cleaned_data['first_name'].strip()
                user.last_name = name_form.cleaned_data['last_name'].strip()
                user.save(update_fields=['first_name', 'last_name'])
                messages.success(request, 'Profile name updated.')
                return redirect('profile')
        elif action == 'password':
            password_form = password_form_class(user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Password updated.')
                return redirect('profile')
        else:
            name_form = ProfileNameForm(request.POST)
            name_form.is_valid()
            name_form.add_error(None, 'Choose a valid profile action.')
    mail = MailSettings.objects.filter(user=user).first()
    return render(request, 'profile.html', {
        'name_form': name_form,
        'password_form': password_form,
        'google_connected': bool(mail and mail.auth_method == 'oauth' and mail.google_refresh_token),
        'setting_password': not user.has_usable_password(),
        'settings': mail,
        'current_host': mail.email_host if mail else 'smtp.gmail.com',
        'current_port': mail.email_port if mail else 587,
        'current_user': mail.email_user if mail else '',
    })
