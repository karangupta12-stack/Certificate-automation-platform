# MailForge cleanup report — Phase 1 (report only)

## Status

- Backup commit: `87571c8` (`backup before cleanup`)
- Branch: `cleanup`
- No cleanup items have been removed. This phase only audits and records candidates.
- Search scope: `core/**/*.py`, `core/templates/**/*.html`, `core/static/**/*.js`, `core/static/**/*.css`, `core/urls.py`, and project settings where relevant. Reported hit counts are exact search hits unless a narrower scope is stated.

## Candidates for approval

These are proposals only. Nothing below has been edited or removed. Grouped CSS candidates mean removing only the listed unused selector(s), not declarations shared with active selectors.

| ID | File and line(s) | Candidate and evidence | Search term → hits | Risk |
|---|---|---|---|---|
| C1 | `core/views.py:27` | Unused `default_storage` import. It is imported but has no use in the module or project. | `default_storage` → 1 (the import only) | low |
| C2 | `core/views.py:939` | Unused `created` binding from `get_or_create`; the value is never read in `save_settings`. | `settings_obj, created` → 1 (the binding only) | low |
| C3 | `core/views.py:900-907` | Earlier `settings_page` definition is replaced by the later definition at line 924 before URL configuration uses the module. | `settings_page` → 12 (including both definitions and references) | low |
| C4 | `core/views.py:909-912` | Earlier `save_settings` definition is replaced by the later definition at line 936 before URL configuration uses the module. | `save_settings` → 5 | low |
| C5 | `core/views.py:915-922, 9` | Earlier `test_email_connection` definition is replaced by the later definition at line 952. Its only `get_connection()` call is in the replaced body, so the `get_connection` import would also become unused if this candidate is approved. | `test_email_connection` → 5; `get_connection` → 2 (import and call) | low |
| C6 | `core/views.py:914` | Redundant module-level `JsonResponse` import; `JsonResponse` is already imported at the top of the file. The top-level import remains needed. | `from django.http import JsonResponse` → 2 | low |
| C7 | `core/views.py:370` | Commented-out former three-value unpacking; the active code immediately below unpacks the two values actually returned. | `s_count, f_count, logs = future.result()` → 1 (comment only) | low |
| C8 | `core/services/scheduler.py:18` | `build_scheduler` has no caller or import anywhere in the project; only its definition is found. Keep unless it is confirmed not to be a public helper used externally. | `build_scheduler` → 1 (definition only) | medium |
| C9 | `core/static/core/css/app.css:437, 1138, 1144-1146` | Unreferenced `.page-actions` selectors in shared and responsive rules. Remove only these selector entries; retain any declarations applying to other selectors in those rules. | `.page-actions` outside `app.css` → 0 | low |
| C10 | `core/static/core/css/app.css:456, 464, 472, 1130-1135` | Unreferenced `.page-header`, `.page-header-title`, and `.page-header-sub` selectors, including responsive descendants. | `.page-header`, `.page-header-title`, `.page-header-sub` outside `app.css` → 0 each | low |
| C11 | `core/static/core/css/app.css:633` | Unreferenced `.pill-warning` selector entry in a shared status rule; retain the declarations and other selectors. | `.pill-warning` outside `app.css` → 0 | low |
| C12 | `core/static/core/css/app.css:1104` | Unreferenced `.u-block` utility selector. | `.u-block` outside `app.css` → 0 | low |
| C13 | `core/static/core/css/app.css:1108` | Unreferenced `.u-mb-2` utility selector. | `.u-mb-2` outside `app.css` → 0 | low |
| C14 | `core/static/core/css/app.css:1284, 1291` | Unreferenced `.two-column-layout` selectors in the responsive layout rules. | `.two-column-layout` outside `app.css` → 0 | low |
| C15 | `core/static/core/css/app.css:1337` | Unreferenced `.cell-clip` selector. | `.cell-clip` outside `app.css` → 0 | low |
| C16 | `core/static/core/css/app.css:1344` | Unreferenced `.t-main` selector. | `.t-main` outside `app.css` → 0 | low |
| C17 | `core/static/core/css/app.css:1348` | Unreferenced `.t-sub` selector. | `.t-sub` outside `app.css` → 0 | low |
| C18 | `core/static/core/css/app.css:1354` | Unreferenced `.row-actions` selector entry; retain the other selector and declarations in the shared rule. | `.row-actions` outside `app.css` → 0 | low |
| C19 | `core/static/core/css/app.css:1662` | Unreferenced `.dashboard-layout` selector. | `.dashboard-layout` outside `app.css` → 0 | low |
| C20 | `core/templates/certificate_management.html:131` | Inline `.certificate-table .certificate-meta` rule has no matching class use in templates or JavaScript. | `certificate-meta` → 1 (the inline rule only) | low |
| C21 | `core/templates/certificate_management.html:136` | Inline `.certificate-dimensions` selector is unused; the same rule also styles the used `.certificate-created` selector, which must remain. | `certificate-dimensions` → 1 (the inline rule only) | low |
| C22 | `core/templates/compose.html:200` | Unreferenced `.compose-panel-heading` selector entry in a shared inline rule; the certificate and recipient heading selectors are used and must remain. | `compose-panel-heading` → 1 (the inline selector only) | low |

## Keep / not approved as removal candidates

### Diagnostics and commented code

- `print()` calls at `core/views.py:169, 284, 343, 394, 830` — 5 hits. These report rendering, sending, configuration, and traceback failures; removing them could hide operational failures. Keep.
- `console.log` — 0 hits. `console.error` — 1 hit at `core/templates/compose.html:812`, used for error reporting. Keep.
- `core/views.py:374, 377` — the commented append is the only code that would populate `all_logs`; the active `EmailLog.objects.bulk_create(all_logs)` receives the empty list initialized at line 354. This appears to be a stale no-op, but it is in the email-send path, so keep pending separate confirmation (medium risk). Search terms: `all_logs` → 3 hits; `EmailLog.objects.bulk_create(all_logs)` → 1.

### Sample values and defaults

- `core/views.py:807-821`: `dummy_text` / “Amit Kumar Sharma” is drawn into the certificate preview, so it is user-visible behavior rather than unused test data. Search terms: `dummy_text` → 4; `Amit Kumar Sharma` → 1. Keep.
- `smtp.gmail.com` and `587` are live SMTP defaults in settings, the settings form, model, and migration. Search hits: `smtp.gmail.com` → 7; `587` → 6. Keep.
- Form placeholders, sample/test fixtures, and generated preview text remain unchanged. Tests and migrations are protected.

### CSS, dynamic behavior, and duplicate rules

- Keep all CSS variables and light/dark theme blocks, including the repeated `:root` / theme declarations.
- Keep all selectors/classes explicitly protected by the task, including `is-open`, `is-active`, `is-hidden`, `is-over`, `has-value`, `has-file`, `has-indicator`, `has-failures`, `active`, `loading`, `bump`, `theme-anim`, `drawer-open`, `status-badge`, `auto-refresh`, `nav-indicator`, `skeleton`, `flash-banner`, `toast`, `ui-modal*`, and `data-bs-*`.
- Keep `.toast`, `.skeleton`, and `.turbo-progress-bar` even though direct source references are not present in every search: they are explicitly protected and may be framework/runtime-managed.
- The inline Quill selectors `.ql-stroke`, `.ql-fill`, and `.ql-picker` are generated by Quill; keep.
- Inline template scan: 10 style blocks and 16 script blocks across 11 templates. No named inline JavaScript function was found with only its declaration as a reference. Unreferenced-looking style selectors were only proposed where they had no code/markup reference; Quill-generated selectors are kept.
- No exact CSS rule was confirmed to be fully overridden later in the same cascade context. Repeated modal, responsive, and theme selectors are retained because their contexts differ or their intended cascade is not provably redundant.

### Python and framework references

- `core/services/scheduler.py:18` (`build_scheduler`) is listed above as medium-risk/keep: only the definition is found, but external callers cannot be ruled out.
- Django management-command `handle` methods, tests, and test fixtures remain. Framework-discovered hooks are not treated as unused merely because their names have no ordinary Python caller.
- The two `JsonResponse` imports in `core/views.py` are reported as a redundant import candidate, not an unused symbol: active views still use `JsonResponse`.
- All URL names/routes, form field names and ids consumed by views, CSRF tags, messages, settings, admin, migrations, management commands, tests, and requirements remain.

## Static files and templates

No unreferenced file candidates were found.

- Static references: `core/css/app.css` → 2 template references; `core/js/shell.js` → 2; `core/js/motion-plus.js` → 1.
- All 11 templates have a `render()`, `{% extends %}`, or `{% include %}` reference: `analytics.html` (1), `base.html` (8 extends), `certificate_management.html` (1), `compose.html` (2), `dashboard.html` (1), `failed_list.html` (1), `landing.html` (1), `manage_contacts.html` (1), `scheduled_campaigns.html` (1), `sent_mails.html` (1), and `settings_page.html` (2 render call sites, one in the shadowed definition described above).

## Phase 1 completion

This report is the only cleanup-phase file created. No candidate has been removed. Phase 2 must wait for the user to reply **approved**.
