from pathlib import Path

import pandas as pd

from ..models import Recipient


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
            email=safe(row.get('email')),
            college=safe(row.get('college')),
            year=safe(row.get('year')),
            mobile=safe(row.get('mobile')),
            event_name=safe(row.get('event_name')),
        )
        for _, row in dataframe.iterrows()
    ]
