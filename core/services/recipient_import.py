from pathlib import Path
from dataclasses import dataclass, field

import pandas as pd
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from ..models import ContactUpload, Recipient


COLUMN_MAP = {
    'name': 'name',
    'email': 'email',
    'e-mail id': 'email',
    'email id': 'email',
    'college': 'college',
    'course': 'college',
    'year': 'year',
    'mobile': 'mobile',
    'mobile no': 'mobile',
    'mobile number': 'mobile',
    'event': 'event_name',
    'event name': 'event_name',
}


def parse_recipient_upload(upload, *, allow_csv=False):
    if allow_csv and Path(upload.name).suffix.casefold() == '.csv':
        dataframe = pd.read_csv(upload)
    else:
        dataframe = pd.read_excel(upload)

    dataframe.columns = dataframe.columns.str.strip().str.lower()
    dataframe = dataframe.rename(columns=COLUMN_MAP)

    def safe(value):
        if pd.isna(value):
            return ''
        return str(value).strip()

    return [
        Recipient(
            name=safe(row.get('name')),
            email=safe(row.get('email')).lower(),
            college=safe(row.get('college')),
            year=safe(row.get('year')),
            mobile=safe(row.get('mobile')),
            event_name=safe(row.get('event_name')),
            extra_data={key: safe(value) for key, value in row.items() if key not in COLUMN_MAP.values()},
        )
        for _, row in dataframe.iterrows()
    ]


CONTACT_FIELDS = ('name', 'college', 'year', 'mobile', 'event_name', 'extra_data')


@dataclass
class ImportResult:
    added: int = 0
    skipped: int = 0
    updated: int = 0
    duplicate_emails: list = field(default_factory=list)
    repeated_file: bool = False

    def summary(self):
        result = f'Added: {self.added} new contacts | Skipped (Already Exists): {self.skipped} contacts'
        if self.updated:
            result += f' | Updated: {self.updated} contacts'
        if self.duplicate_emails:
            result += ' | Duplicate emails: ' + ', '.join(self.duplicate_emails)
        return result


@transaction.atomic
def import_recipients(user, recipients, *, duplicate_action='skip', file_hash=None):
    """First row wins by default; explicit update uses the last row's metadata."""
    if duplicate_action not in {'skip', 'update'}:
        raise ValidationError('Choose skip or update for duplicate contacts.')
    # Serialize uploads/adds for one owner; the unique constraint is the final guard.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    result = ImportResult()
    existing = {r.email: r for r in Recipient.objects.filter(user=user)}
    pending = {}
    changed = {}
    for recipient in recipients:
        recipient.email = (recipient.email or '').strip().lower()
        recipient.user = user
        previous = pending.get(recipient.email) or existing.get(recipient.email)
        if previous is None:
            pending[recipient.email] = recipient
            result.added += 1
            continue
        if recipient.email not in result.duplicate_emails and len(result.duplicate_emails) < 5:
            result.duplicate_emails.append(recipient.email or '(blank email)')
        if duplicate_action == 'skip':
            result.skipped += 1
            continue
        for name in CONTACT_FIELDS:
            setattr(previous, name, getattr(recipient, name))
        if previous.pk:
            changed[previous.pk] = previous
        result.updated += 1
    Recipient.objects.bulk_create(list(pending.values()))
    if changed:
        Recipient.objects.bulk_update(list(changed.values()), CONTACT_FIELDS)
    if file_hash:
        _, created = ContactUpload.objects.get_or_create(user=user, file_hash=file_hash)
        result.repeated_file = not created
    return result
