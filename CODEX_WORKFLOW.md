# CODEX workflow

## Strict rules

1. Execute ONE phase at a time: Phase 1 -> verify -> local git commit -> STOP and ask for explicit approval before Phase 2. Repeat the approval gate before Phase 3.
2. On any 4-hour usage limit, rate limit, or more than two failed attempts on the same error, STOP IMMEDIATELY. Leave the repository clean, report completed work, remaining work, and the blocker, and wait for approval. Never discard user work to obtain a clean tree; clearly label any incomplete checkpoint.
3. NEVER read, print, modify, or commit `.env`. NEVER run `git push` without explicit approval.

## Phase 1: Per-User Duplicate Detection & Prevention

- Normalize `Recipient.email` with strip + lowercase on `save()` in `core/models.py`. Add `UniqueConstraint(fields=['user', 'email'], name='unique_recipient_per_user')` after a safe deduplicating data migration.
- For contact Excel/CSV upload and single contact add in `core/views.py`, detect in-file and existing database duplicates scoped to `request.user`. Default `duplicate_action='skip'`; support optional `duplicate_action='update'`. Report `Added: X new contacts | Skipped (Already Exists): Y contacts`, including sample duplicate emails. Record a per-user SHA-256 upload hash and warn when the exact same file was already uploaded by that user.
- In `core/certificate_views.py` and certificate services, detect recipients with an existing `GeneratedCertificate` for the current user and template. Skip by default and report skipped counts unless `regenerate=True` is explicitly chosen.
- Add `core/test_duplicates.py` covering the same Excel uploaded twice, in-file duplicates, cross-user isolation, and duplicate certificate prevention.
- Run `.\venv\Scripts\python.exe manage.py check` and `.\venv\Scripts\python.exe manage.py test`.
- Commit Phase 1 locally, STOP, and ask for explicit approval for Phase 2.

### Phase 1 verification and migration notes

- Verified with `DJANGO_SETTINGS_MODULE=email_sender.test_settings` and the project virtual environment: `manage.py check`, `manage.py makemigrations --check --dry-run`, and `manage.py test --noinput`. All 104 tests passed, including 14 duplicate-prevention tests.
- Test settings disable dotenv before importing application settings and use an isolated in-memory SQLite database. The application database has not been migrated; PostgreSQL concurrency behavior was not exercised by these tests.
- Migration 0011 adds upload tracking, certificate email identity, and a duplicate archive. Migration 0012 archives every original row in a duplicate group, retains the earliest contact, merges missing details, repairs scheduled recipient IDs, removes redundant active rows, and then enforces uniqueness. Conflicting original values remain in `RecipientDuplicateArchive`. Blank emails also share the per-user uniqueness rule.
- Migration 0012 is intentionally irreversible; restoring duplicate active rows requires an explicit restore from the archive. Existing certificates without email identity use name matching; include Email in future certificate uploads to distinguish people with the same name.
- Phase 2 and Phase 3 remain pending explicit approval.

## Phase 2: 1-Click "Connect with Google" (Gmail OAuth2) - Security First

- Add `google-auth`, `google-auth-oauthlib`, and `google-api-python-client` to `requirements.txt` and install in `.\venv`.
- Configure `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI` (default `http://127.0.0.1:8000/auth/google/callback/`) in `email_sender/settings.py` and `.env.example`.
- Add `MailSettings.auth_method` (`oauth` vs `smtp`, default `smtp`) plus migration. Encrypt/decrypt `google_refresh_token` at rest using Fernet (`ENCRYPTION_KEY`) via `set_google_refresh_token()` and `get_google_refresh_token()`.
- Implement `/auth/google/connect/`, `/auth/google/callback/`, `/auth/google/disconnect/`, and DRF endpoints under `/api/v1/auth/google/`. Use cryptographically random single-use state (`secrets.token_urlsafe` + `hmac.compare_digest`), PKCE (S256), and ONLY these scopes: `['https://www.googleapis.com/auth/gmail.send', 'https://www.googleapis.com/auth/userinfo.email', 'openid']`. Never log tokens or secrets.
- Update immediate bulk sending (`core/views.py`) and scheduled sending (`core/services/scheduler.py`) to send MIME emails (HTML + open-tracking pixel + attachments + certificate PDF) via Gmail API `users().messages().send()` when `auth_method == 'oauth'`. Keep SMTP App Password fallback and handle `RefreshError` / revoked tokens cleanly.
- Add a prominent "Connect with Google (No App Password Needed)" card and Disconnect button in `core/templates/settings_page.html`, keeping SMTP App Password below.
- Add `core/test_google_oauth.py`: invalid/missing state rejection, Fernet encryption at rest, Gmail send with tracking pixel and certificate attachment, revoked token handling, and SMTP fallback.
- Run `.\venv\Scripts\python.exe manage.py check` and `.\venv\Scripts\python.exe manage.py test`.
- Commit Phase 2 locally, STOP, and ask for explicit approval for Phase 3.

## Phase 3: Security Scan & Audit

- Run `.\venv\Scripts\python.exe manage.py check --deploy`, Bandit (install in `.\venv` if needed), and `pip-audit`.
- Audit git diff for hardcoded secrets, missing `@login_required` / `IsAuthenticated`, and missing `user=request.user` scoping. Exclude `.env` from all inspection and staging.
- Fix High/Medium issues, rerun tests, commit locally, print a Security Audit Report, and STOP for final user approval.
