import base64

from django.conf import settings
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


RECONNECT_MESSAGE = 'Google connection expired or revoked. Please reconnect Gmail in Settings.'


class GmailBackend:
    """Send the existing fully assembled Django MIME message through Gmail."""
    def __init__(self, mail_settings):
        self.mail_settings = mail_settings

    def open(self):
        return True

    def close(self):
        pass

    def check_connection(self):
        # Refresh without sending an email; errors use the same sanitized boundary.
        return self.send_messages([])

    def send_messages(self, messages):
        try:
            token = self.mail_settings.get_google_refresh_token()
            if not token:
                raise RefreshError('Missing refresh token')
            credentials = Credentials(
                token=None, refresh_token=token,
                token_uri='https://oauth2.googleapis.com/token',
                client_id=settings.GOOGLE_CLIENT_ID, client_secret=settings.GOOGLE_CLIENT_SECRET,
            )
            credentials.refresh(Request())
            service = build('gmail', 'v1', credentials=credentials, cache_discovery=False)
            count = 0
            for message in messages:
                raw = base64.urlsafe_b64encode(message.message().as_bytes()).decode('ascii')
                service.users().messages().send(userId='me', body={'raw': raw}).execute()
                count += 1
            return count
        except RefreshError:
            raise RuntimeError(RECONNECT_MESSAGE) from None
        except Exception:
            raise RuntimeError('Gmail sending failed. Check your Google connection in Settings.') from None
