"""Isolated verification: no .env access, network mail, or application database."""

import os

from cryptography.fernet import Fernet

os.environ['PYTHON_DOTENV_DISABLED'] = '1'
os.environ['SECRET_KEY'] = 'isolated-test-key-not-for-deployment'
os.environ['ENCRYPTION_KEY'] = Fernet.generate_key().decode('ascii')

from .settings import *  # noqa: E402,F403

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
