# CODEX workflow

Status: Phases 1, 2 and 3 are COMPLETE, including single-step Google login and unified toast notifications. Local verification is complete; final user approval is pending. No push or live database migration was performed.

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
- Phase 2 was approved, including Google sign-in and onboarding. Phase 3 was approved and completed with the toast follow-up.

## Phase 2: 1-Click "Connect with Google" (Gmail OAuth2) - Security First

- Add `google-auth`, `google-auth-oauthlib`, and `google-api-python-client` to `requirements.txt`. The user installed dependencies in `.\venv`; do not run pip install during this phase.
- Configure `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI` (default `http://127.0.0.1:8000/auth/google/callback/`) in `email_sender/settings.py` and `.env.example`.
- Add `MailSettings.auth_method` (`oauth` vs `smtp`, default `smtp`) plus migration. Encrypt/decrypt `google_refresh_token` at rest using Fernet (`ENCRYPTION_KEY`) via `set_google_refresh_token()` and `get_google_refresh_token()`.
- Implement `/auth/google/login/` and Continue with Google on Login and Register. Use `openid`, `userinfo.email`, `userinfo.profile`, and `gmail.send` for single-step sign-in and Gmail connection. Link existing accounts only for a verified Google email; new users have unusable passwords. Unverified email addresses must not become local password-reset addresses.
- Implement `/auth/google/connect/`, `/auth/google/callback/`, `/auth/google/disconnect/`, and DRF login/connect/callback/disconnect endpoints under `/api/v1/auth/google/`. Use cryptographically random single-use state (`secrets.token_urlsafe` + `hmac.compare_digest`), PKCE (S256), and nonce verification. Gmail connection scopes are ONLY `['https://www.googleapis.com/auth/gmail.send', 'https://www.googleapis.com/auth/userinfo.email', 'openid']`. Never log tokens or secrets.
- Show dismissible Connect with Google onboarding on Dashboard and Compose for users without an active Google connection; keep SMTP App Password available.
- Update immediate bulk sending (`core/views.py`) and scheduled sending (`core/services/scheduler.py`) to send MIME emails (HTML + open-tracking pixel + attachments + certificate PDF) via Gmail API `users().messages().send()` when `auth_method == 'oauth'`. Keep SMTP App Password fallback and handle `RefreshError` / revoked tokens cleanly.
- Add a prominent "Connect with Google (No App Password Needed)" card and Disconnect button in `core/templates/settings_page.html`, keeping SMTP App Password below.
- Add `core/test_google_oauth.py`: invalid/missing state rejection, Fernet encryption at rest, Gmail send with tracking pixel and certificate attachment, revoked token handling, and SMTP fallback.
- Run `.\venv\Scripts\python.exe manage.py check` and `.\venv\Scripts\python.exe manage.py test`.
- Commit Phase 2 locally, STOP, and ask for explicit approval for Phase 3.

### Phase 2 implementation and verification notes

- Browser sign-in and Gmail connection share `/auth/google/callback/`. Google sign-in requests identity and Gmail consent together with offline access. After login, a verified email, Gmail grant and returned refresh token trigger an atomic encrypted MailSettings update and clear onboarding dismissal. Missing refresh tokens do not fail login or overwrite an existing connection. The separate Connect flow remains available. API starts return `authorization_url`; preserve the session cookie through the callback. API login callbacks return access/refresh JWTs as JSON, never in redirect URLs. JWT-authenticated Connect binds the browser session to its owner.
- State expires after 10 minutes, is bound to the initiating session/user and purpose, and is claimed once in the database before token exchange. Refresh tokens are Fernet-encrypted; migration 0013 also encrypts any legacy plaintext refresh tokens. Disconnect deletes the locally stored refresh token and selects SMTP; users can also revoke app access from their Google account.
- Immediate and scheduled campaigns use the same MIME assembly and backend selection. Gmail receives HTML, tracking pixels, attachments and certificate PDFs. A revoked connection reports a reconnect instruction and never silently sends via SMTP. Saving the SMTP form explicitly selects SMTP.
- Verification uses `DJANGO_SETTINGS_MODULE=email_sender.test_settings` to keep dotenv disabled and use isolated SQLite. Google network calls are mocked in tests; no real consent or email sending is performed. Live database migrations remain unapplied.
- Phase 2 verification passed: `manage.py check`, `manage.py makemigrations --check --dry-run`, and all 123 tests via `manage.py test --noinput` (including 19 OAuth tests). The single-step login follow-up also passed `manage.py check` and all 126 tests, including existing Connect, Disconnect and SMTP fallback coverage.
- Deployment needs Google OAuth client credentials in the process environment, the configured redirect URI registered in Google Cloud, Gmail API enabled, and migrations applied. No `.env` access or modification is performed by this work.
- Phase 3 security scans were authorized and completed with the toast follow-up below.

## Phase 3: Security Scan & Audit

- Run `.\venv\Scripts\python.exe manage.py check --deploy`, Bandit (install in `.\venv` if needed), and `pip-audit`.
- Audit git diff for hardcoded secrets, missing `@login_required` / `IsAuthenticated`, and missing `user=request.user` scoping. Exclude `.env` from all inspection and staging.
- Fix High/Medium issues, rerun tests, commit locally, print a Security Audit Report, and STOP for final user approval.


## Unified notifications and Phase 3 Security Audit Report ? COMPLETE

- Added reusable `partials/toast.html` and form-error partial across authenticated pages, login, registration and password-reset pages. Django messages, field/non-field validation, context errors, native browser validation and AJAX feedback use the floating stack. OAuth failures now render through the same UI.
- Toasts support success/error/warning/info, accessible live roles, text-only message insertion, manual dismissal, a progress bar, 4500ms timeout, hover/focus pause, reduced motion, duplicate suppression and Turbo navigation. JavaScript callers use `window.showToast(message, type, duration)`.
- Verification: `manage.py check` passed; all 131 tests passed via `manage.py test --noinput`; `node core/tests_js/toast.test.cjs` passed timing, hover, dismissal, deduplication and text-safety checks. Django verification used `email_sender.test_settings`, isolated SQLite and disabled dotenv loading.
- Bandit scanned application Python and migrations, excluding test fixtures: 0 High, 0 Medium, 13 Low findings. Two B608 migration warnings were reviewed as false positives: identifiers originate from Django model metadata and are quoted with `quote_name`; UUID and row ID values use bound parameters. Narrow `nosec B608` annotations document those reviewed statements. Remaining Low findings are OAuth endpoint literals, intentionally empty cleared credentials, reset-message/rate-limit constants, and existing best-effort database-connection cleanup.
- `pip-audit --local` audited 73 installed packages and reported no known vulnerabilities. No dependency installation or upgrade was needed.
- Removed the unused hardcoded Django secret and strengthened the isolated test secret. Added opt-in `MAILFORGE_HTTPS=true` to enable HTTPS redirect, secure session/CSRF cookies and one-year HSTS. Keep it unset for HTTP localhost OAuth development.
- `manage.py check --deploy` was run without reading `.env`. Initial local-profile warnings identified missing HTTPS settings and the old weak test secret. Rechecking with the HTTPS profile and generated test secret leaves only W005 (HSTS include-subdomains) and W021 (HSTS preload). These deployment-policy warnings are intentionally retained: enabling them requires confirmation that the real domain and all relevant subdomains support HTTPS. Actual production secrets, reverse-proxy behavior and live Google consent were not inspected or exercised.
- Reviewed changed code for secrets, authentication boundaries and user ownership: authenticated actions retain login/DRF permission checks; OAuth identity callbacks are public intentionally and enforce session-bound, expiring, single-use state, nonce and PKCE; MailSettings writes are owner-scoped; toast content is escaped in templates and inserted via textContent. No unresolved High/Medium issue was identified in this scoped review.
- `.env` was never read, printed, modified or staged. Nothing was pushed. STOP for final user approval.


## Profile and display-name follow-up ? COMPLETE

- Google identity creation now saves given and family names; a missing given name uses a readable email prefix. Later Google sign-ins fill blank names without overwriting existing profile edits. A shared `friendly_name` filter hides generated `google_<hex>` usernames in the sidebar, dashboard greeting and Profile.
- `/profile/` shows email and Google connection status, edits names, and uses Django password validation for set-password or change-password as appropriate. Successful updates preserve the session and use the shared toast system; validation errors also appear in toasts.
- Reviewed base, dashboard, auth, settings, compose, contacts and certificate layouts and shared CSS. Removed the hardcoded dashboard greeting, aligned Google auth buttons, and constrained profile/cards/modals and narrow-screen content to avoid overflow. Existing OAuth buttons and toast integration remain in place.
- Verification with isolated settings (dotenv disabled): `manage.py check` passed; `manage.py test --noinput` passed all 139 tests. Requested Bandit scan found 0 High, 0 Medium, 13 Low findings, matching the prior audit's reviewed low-severity items. No live Google session or production database was used.
- `.env` was not read, changed or staged. No push was run.
