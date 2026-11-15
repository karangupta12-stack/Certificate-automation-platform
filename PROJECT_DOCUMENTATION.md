# MailSender (MailForge) — Technical Documentation & System Audit

> **Document Version:** 1.4
> **Audit Date:** October 29, 2026
> **Audit Status:** Certificate Management accepts anonymous loopback requests and rejects non-loopback/forwarded requests. `manage.py check` passed and the full Django test suite passed: 67 tests, 0 failures, 0 errors (2026-10-29).
> **Repository Root:** `C:\Users\Karan\Desktop\email_sender`
> **Working Branch:** `main` (commit `13456f95cf9d4f07a3ab9e2e79c074c93e8246b4`)

---

## Table of Contents

1. [Executive Summary & Critical Safety Rules](#1-executive-summary--critical-safety-rules)
2. [Project Overview and Technology Stack](#2-project-overview-and-technology-stack)
3. [Repository Structure and File Responsibilities](#3-repository-structure-and-file-responsibilities)
4. [Frontend Architecture & Page Audit](#4-frontend-architecture--page-audit)
5. [Backend Architecture & Complete URL Reference](#5-backend-architecture--complete-url-reference)
6. [Database Schema, Models & Migration Analysis](#6-database-schema-models--migration-analysis)
7. [Email Delivery Engine & Workflow](#7-email-delivery-engine--workflow)
8. [Recipient Import Engine: Excel & CSV](#8-recipient-import-engine-excel--csv)
9. [Direct-Upload Certificate Workflow (Compose Email)](#9-direct-upload-certificate-workflow-compose-email)
10. [Certificate Management Feature — In-Depth Audit](#10-certificate-management-feature--in-depth-audit)
11. [Email Scheduling & Background Execution Engine](#11-email-scheduling--background-execution-engine)
12. [Campaign Analytics, Logs & Open Tracking](#12-campaign-analytics-logs--open-tracking)
13. [Configuration & Environment Management](#13-configuration--environment-management)
14. [Local Windows Setup & Operating Guide](#14-local-windows-setup--operating-guide)
15. [Backup, Disaster Recovery & Storage Synchronization](#15-backup-disaster-recovery--storage-synchronization)
16. [Testing & Verification Matrix](#16-testing--verification-matrix)
17. [Known Limitations & Security Deficiencies](#17-known-limitations--security-deficiencies)
18. [Developer Troubleshooting & Diagnostic Guide](#18-developer-troubleshooting--diagnostic-guide)
19. [Final Verification & Evidence Log](#19-final-verification--evidence-log)

---

## 1. Executive Summary & Critical Safety Rules

### 1.1 Executive Summary

MailSender (branded in user-facing marketing templates as **MailForge**) is a specialized Django-based web application engineered for bulk email campaigns, dynamic personalization, automated personalized certificate generation, campaign scheduling, open tracking, and recipient list management.

The source includes a threaded email-sending workflow, client-side rich-text composition and personalization, optional open tracking, campaign scheduling, and a separate Certificate Management flow for saved templates and independently generated PDFs. Code presence is not by itself proof of successful external email delivery or browser behavior.

### 1.2 Verification Classifications Used in this Document

Findings and behavior are labeled by evidence level. Automated tests and `manage.py check` were run on October 29, 2026 after the anonymous Certificate Management access change. Browser interactions were not performed; browser-dependent behavior remains `[Not verified]`.

- `[Verified from source]`: Inspected and confirmed directly within the repository source code.
- `[Runtime-verified]`: Executed and confirmed via live read-only system inspection or runtime shell.
- `[Test-verified]`: A named automated test assertion covers the behavior. Where execution results are stated, they are identified by date and result. The current full Django test suite passed **67/67 tests** on October 29, 2026.
- `[Partially implemented]`: Feature exists in code or UI but lacks full end-to-end integration or coverage.
- `[Missing]`: Feature or protection is referenced in documentation or comments but absent from code.
- `[Not verified]`: Behavior requiring manual browser interaction or external services was not verified. In particular, do not infer successful browser downloads or email delivery from source inspection or automated tests alone.

### 1.3 Critical Safety Rules Adherence

In compliance with the mandatory safety directive:
- **Zero Destructive Actions**: No database migrations were executed, no database tables altered, and no working database data modified.
- **Zero Side Effects**: No live emails were dispatched, no SMTP test connection was opened, and no scheduled jobs were triggered.
- **Source Preservation**: No application code, templates, migrations, settings, dependencies, or existing pending changes were modified or discarded.
- **Credential Hygiene**: No passwords, secret keys, `.env` file bodies, tokens, or recipient PII are copied into this documentation.
- **Verification Scope**: `manage.py check` passed with no issues. The full Django test suite passed **67 tests, 0 failures, 0 errors** on October 29, 2026, using Django's isolated test database. Migration status/plan inspection and read-only PostgreSQL catalog queries were also performed. Browser interactions were not performed and remain unverified.

---

## 2. Project Overview and Technology Stack

### 2.1 Intended System Architecture

MailSender bridges bulk email automation with personalized visual credential generation. Its architectural pipeline links:
1. **Presentation Layer**: HTML5 templates served via Django Template Language (DTL), styled with custom CSS and Bootstrap 5, enhanced with Hotwired Turbo Drive for single-page-like navigation, and Quill.js for rich text authoring.
2. **Application Layer**: Django views separating transactional UI flows from background execution threads.
3. **Storage & Data Layer**: PostgreSQL for structured campaign metadata, recipient registries, schedule jobs, and certificate tracking; decoupled private file storage outside the web root for secure binary assets.
4. **Media Generation**: Pillow (PIL) dynamically compositing recipient typography onto high-resolution image templates and exporting PDF/PNG binaries.
5. **Transport Layer**: SMTP over TLS via Python's `EmailBackend` connection pooling, coupled with UUID-based tracking pixel injection.

```mermaid
graph TD
    User([Browser Client]) -->|HTTP / HTML / Turbo| WebServer[Django Application Server]

    subgraph Frontend [Client-Side Layer]
        Quill[Quill.js Rich Editor]
        Turbo[Hotwired Turbo 8.0]
        ChartJS[Chart.js Visualizations]
        LocalStorage[Browser LocalStorage Drafts]
    end

    subgraph Backend [Django Core Services]
        Views[Django Views & Route Handlers]
        CertViews[Certificate Management Views]
        SchedulerSvc[Scheduler Service]
        ImportSvc[Recipient Import Service]
        CertSvc[Certificate Generation Service]
        TemplateSvc[Template Management Service]
    end

    subgraph Storage [Persistence & File Storage]
        Postgres[(PostgreSQL 16 Database)]
        PrivateStore[(Private File Storage: %LOCALAPPDATA%)]
    end

    subgraph Delivery [Email Delivery Engine]
        ThreadPool[Multi-Threaded Worker Pool]
        SMTP[Configured SMTP Gateway]
        TrackingEndpoint[Open Tracking Webhook]
    end

    User --> Frontend
    WebServer --> Backend
    Views --> Postgres
    Views --> ThreadPool
    CertViews --> CertSvc
    CertViews --> TemplateSvc
    TemplateSvc --> PrivateStore
    CertSvc --> PrivateStore
    ThreadPool --> SMTP
    SMTP --> RecipientMailbox([Recipient Mailbox])
    RecipientMailbox -->|Fetch 1x1 Pixel| TrackingEndpoint
    TrackingEndpoint --> Postgres
    SchedulerSvc --> Postgres
```

### 2.2 Technology Stack Inventory

| Component | Technology | Version | Detection Method | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Language Runtime** | Python | `3.12.10` | `python --version` via venv | `[Runtime-verified]` |
| **Web Framework** | Django | `6.0.2` | `django.get_version()` | `[Runtime-verified]` |
| **Relational Database** | PostgreSQL | `16.x` | `connection.vendor` / binaries | `[Runtime-verified]` |
| **Database Driver** | psycopg2-binary | `2.9.11` | Runtime import and `requirements.txt` | `[Runtime-verified]` |
| **Image & Graphics** | Pillow (PIL) | `12.1.1` | `requirements.txt` / imports | `[Verified from source]` |
| **Data Processing** | pandas | `3.0.0` | `requirements.txt` / imports | `[Verified from source]` |
| **Spreadsheet Parsing**| openpyxl | `3.1.5` | `requirements.txt` / imports | `[Verified from source]` |
| **Job Scheduling** | django-apscheduler and APScheduler | django-apscheduler `0.7.0` pinned; APScheduler version transitive | `requirements.txt` / imports | `[Verified from source]` |
| **WSGI / ASGI** | Gunicorn / asgiref | `26.0.0` / `3.11.1` | `requirements.txt` | `[Verified from source]` |
| **Static File Server** | WhiteNoise | `6.12.0` | `requirements.txt` | `[Verified from source]` |
| **Frontend Framework** | Bootstrap | `5.3.0` (CDN) | `base.html` `<link>` | `[Verified from source]` |
| **Icons** | Bootstrap Icons | `1.10.5` (CDN) | `base.html` `<link>` | `[Verified from source]` |
| **Typography** | Google Fonts (Outfit, Inter) | CDN | `base.html` `<link>` | `[Verified from source]` |
| **Frontend Navigation**| Hotwired Turbo | `8.0.3` (ESM CDN) | `base.html` `<script>` | `[Verified from source]` |
| **Rich Text Editor** | Quill.js | `1.3.6` (CDN) | `compose.html` `<script>` | `[Verified from source]` |
| **Charting Engine** | Chart.js | `4.4.0` (CDN) | `base.html` & `analytics.html` | `[Verified from source]` |

---

## 3. Repository Structure and File Responsibilities

### 3.1 Directory Tree

```
C:\Users\Karan\Desktop\email_sender\
├── .env                                  # Environment secrets (DB credentials, SMTP keys) [PROTECTED]
├── .git/                                 # Git version control metadata
├── .gitignore                            # VCS ignore patterns
├── LICENSE                               # MIT License file
├── MailForge_Report_v2.pdf               # Project presentation / report document
├── PROJECT_DOCS.md                       # High-level architecture notes (v1.0 legacy)
├── README.md                             # Project setup, quickstart & usage guide
├── manage.py                             # Django CLI management entry point
├── requirements.txt                      # Project dependencies pinned specification
├── venv/                                 # Python 3.12 virtual environment
├── email_sender/                         # Core Project Configuration Package
│   ├── __init__.py
│   ├── asgi.py                           # ASGI entry point for asynchronous deployments
│   ├── settings.py                       # Global project settings, security, and storage paths
│   ├── urls.py                           # Root URL routing configuration
│   └── wsgi.py                           # WSGI entry point for web servers
└── core/                                 # Main Application Package
    ├── __init__.py
    ├── admin.py                          # Django administration registration
    ├── apps.py                           # App configuration (CoreConfig)
    ├── certificate_views.py              # Isolated views for Certificate Management subsystem
    ├── models.py                         # ORM model definitions (Recipients, Campaigns, Certs)
    ├── storage.py                        # Private file storage implementation & path generators
    ├── tests.py                          # Unit & integration tests for campaign, email & scheduler
    ├── test_certificate_foundation.py    # Unit tests for storage isolation & additive models
    ├── test_certificate_generation.py    # Workflow tests for cert rendering, zip export & limits
    ├── test_certificate_management.py    # Security, upload, validation & pagination tests
    ├── urls.py                           # Application-level route declarations
    ├── views.py                          # Main controllers (dashboard, compose, analytics, etc.)
    ├── management/
    │   └── commands/
    │       └── run_scheduler.py          # BlockingScheduler background worker command
    ├── migrations/                       # Database migration history
    │   ├── 0001_initial.py
    │   ├── 0002_recipient_extra_data_alter_recipient_college_and_more.py
    │   ├── 0003_mailsettings.py
    │   ├── 0004_emaillog_last_opened_at_emaillog_open_count_and_more.py
    │   ├── 0005_scheduledcampaign.py
    │   ├── 0006_preserve_emaillog_opened.py
    │   └── 0007_certificate_management.py
    ├── services/                         # Isolated Domain Logic Services
    │   ├── certificate_templates.py      # Template validation, upload, and two-phase delete
    │   ├── generated_certificates.py     # Independent PDF generation, storage, and cleanup
    │   ├── recipient_import.py           # Shared Excel & CSV parser and column normalizer
    │   └── scheduler.py                  # APScheduler configuration, serialization, and jobs
    └── templates/                        # DTL Frontend Templates
        ├── analytics.html                # Campaign analytics, KPI cards, and Chart.js graphs
        ├── base.html                     # Root layout, sidebar, Turbo setup, and shared styles
        ├── certificate_management.html   # Template management, generation form, and cert library
        ├── compose.html                  # Email compose, Quill editor, cert preview, schedule modal
        ├── dashboard.html                # Main metrics overview, quick Excel upload, recent campaigns
        ├── landing.html                  # Public marketing & feature overview page
        ├── manage_contacts.html          # Recipient CRUD table, search, and manual contact modal
        ├── scheduled_campaigns.html      # Scheduled jobs monitor and cancellation controls
        ├── sent_mails.html               # Historical sent campaigns log with modal failure inspect
        ├── settings_page.html            # SMTP settings configuration & live test form
        └── partials/
            └── failed_list.html          # HTML snippet for failure modal table
```

### 3.2 Critical File Responsibilities

| File Path | Primary Responsibility | Depended On By | Key Dependencies |
| :--- | :--- | :--- | :--- |
| [`email_sender/settings.py`](file:///c:/Users/Karan/Desktop/email_sender/email_sender/settings.py) | Configures Django runtime, database, security keys, logging, and private storage root | All modules | `django.conf`, `dotenv`, `pathlib` |
| [`core/models.py`](file:///c:/Users/Karan/Desktop/email_sender/core/models.py) | Defines database entities: Recipient, Campaign, Log, Schedule, Template, Cert | Views, Services, Tasks | `django.db.models`, `core.storage` |
| [`core/storage.py`](file:///c:/Users/Karan/Desktop/email_sender/core/storage.py) | Implements URL-disabled private filesystem storage and UUID upload paths | Models, Services | `django.core.files.storage.FileSystemStorage` |
| [`core/views.py`](file:///c:/Users/Karan/Desktop/email_sender/core/views.py) | Handles general web UI requests, email dispatch thread pool, tracking, and contacts | `core/urls.py` | `core.models`, `PIL`, `concurrent.futures` |
| [`core/certificate_views.py`](file:///c:/Users/Karan/Desktop/email_sender/core/certificate_views.py) | Dedicated Certificate Management controllers; endpoints require loopback access but no login | `core/urls.py` | `core.services`, `zipfile`, IP address validation |
| [`core/services/certificate_templates.py`](file:///c:/Users/Karan/Desktop/email_sender/core/services/certificate_templates.py) | Validates image dimensions/pixels, manages private storage, handles safe delete | `certificate_views.py` | `PIL.Image`, `django.db.transaction` |
| [`core/services/generated_certificates.py`](file:///c:/Users/Karan/Desktop/email_sender/core/services/generated_certificates.py) | Orchestrates PDF generation, storage, and atomic transactional bulk deletion | `certificate_views.py` | `core.models`, `core.views.generate_certificate` |
| [`core/services/recipient_import.py`](file:///c:/Users/Karan/Desktop/email_sender/core/services/recipient_import.py) | Normalizes and parses Excel and CSV uploads into Recipient model instances | `views.py`, `certificate_views.py` | `pandas`, `openpyxl` |
| [`core/services/scheduler.py`](file:///c:/Users/Karan/Desktop/email_sender/core/services/scheduler.py) | Serializes campaign payloads and registers jobs with DjangoJobStore | `views.py`, `run_scheduler.py` | `apscheduler`, `django_apscheduler` |
| [`core/management/commands/run_scheduler.py`](file:///c:/Users/Karan/Desktop/email_sender/core/management/commands/run_scheduler.py) | Background daemon process executing due scheduled campaigns via APScheduler | CLI / System Service | `BlockingScheduler`, `core.services.scheduler` |

---

## 4. Frontend Architecture & Page Audit

### 4.1 Global Layout & Framework Integration

- **Template Inheritance**: Every application page inherits from [`core/templates/base.html`](file:///c:/Users/Karan/Desktop/email_sender/core/templates/base.html), except [`landing.html`](file:///c:/Users/Karan/Desktop/email_sender/core/templates/landing.html) which is a standalone full-page layout.
- **Navigation System**:
  - Fixed dark sidebar (`#0f172a`, width `250px` on desktop) collapsible into an off-canvas drawer on mobile (`< 768px`) via JavaScript `[data-sidebar-toggle]`.
  - Top header with dynamic breadcrumbs, notification trigger placeholder, and "New Email" call-to-action button.
- **Single Page Application (SPA) Simulation**:
  - Hotwired Turbo Drive (`@hotwired/turbo@8.0.3`) is loaded globally in `<head>`.
  - Links without `data-turbo="false"` are fetched via asynchronous `fetch()` and DOM replacement.
  - Critical links and forms (such as `Compose`, `New Email`, report downloads, and the certificate ZIP export) explicitly specify `data-turbo="false"` to prevent Turbo from intercepting binary file downloads or interfering with complex dynamic JavaScript states.
- **Typography & Styling**:
  - Primary UI typography uses **Inter** (`sans-serif`), while headings and branding use **Outfit** (`sans-serif`).
  - Strict CSS variables defined at root for palette consistency (`--primary-blue: #4f46e5`, `--success: #10b981`, `--danger: #ef4444`).

### 4.2 Page-by-Page Audit

#### 1. Landing Page (`/`)
- **Purpose**: Product introduction and marketing showcase for the MailForge certificate automation system.
- **Controls**: Hero CTA linking to `/dashboard/`, interactive scroll-reveal feature cards, visual process cards, testimonial sections, and footer links.
- **Client-Side Behavior**: Vanilla JavaScript scroll-reveal observer attaching `.in-view` classes upon scrolling.
- **Verification Level**: `[Verified from source]`

#### 2. Dashboard (`/dashboard/`)
- **Purpose**: Operational overview displaying contact/campaign metrics, a recipient Excel upload form, and recent campaign rows.
- **Visible Components**:
  - 4 KPI cards: Total Contacts, Total Campaigns, Delivered Emails, Failed Emails.
  - "Upload Recipients via Excel" card with a standard file input, submit button, and required-column guidance; no drag-and-drop behavior was found.
  - "Recent Campaigns" table and link to sent mails. The dashboard does not show campaign-delete controls.
- **Client-Side Behavior**: Standard form submission for Excel upload; no dashboard-specific JavaScript was found.
- **Backend View**: `views.dashboard` reads `Recipient.objects.count()`, aggregates `EmailCampaign` totals, and renders `dashboard.html`.
- **Verification Level**: `[Verified from source]`

#### 3. Compose Email (`/compose/`)
- **Purpose**: Email authoring studio supporting rich-text composition, attachment management, direct certificate configuration, recipient selection, and immediate or scheduled dispatch.
- **Visible Components & Controls**:
  - Subject input field (`#subjectInput`).
  - Attachments multi-file input (`input[type="file"][multiple]`).
  - Direct Certificate accordion: Template file input, X coordinate (`#cert_x`), Y coordinate (`#cert_y`), Font size (`#cert_font`), Color picker (`#cert_color`), and "Live Preview" button.
  - Variable tag chips: `@Name`, `@College`, `@Year`, `@Event`.
  - Quill.js rich text editor container (`#editor-container`).
  - Sending Mode selector: Radio buttons for "Send Now" vs "Schedule Send" with Date/Time picker inputs.
  - Recipient selection sidebar: Table with checkboxes for every stored recipient, "Select / Deselect All" master toggle, and a dynamic count badge (`#countBadge`).
  - Bootstrap Modal (`#previewModal`) for displaying live certificate rendering.
- **JavaScript & Client Logic**:
  - **Draft Autosave**: Listens to keystrokes on `#subjectInput` and Quill `text-change`; serializes content to browser `localStorage` (`emailSubject`, `emailBody`). Draft is restored automatically on `turbo:load` and cleared upon form submission.
  - **Live Certificate Preview**: `window.generatePreview()` posts form data asynchronously via `fetch('/preview-certificate/')`, receives a base64 PNG string, and updates `#previewImage` inside the modal.
  - **Recipient Counter**: `window.updateCount()` counts `:checked` checkboxes and updates badge text.
  - **Schedule Dispatch**: Intercepts submit when `send_mode === 'schedule'`, creates campaign via AJAX, then calls `/campaign/<id>/schedule/` via POST before redirecting to `/campaigns/scheduled/`.
- **Backend View**: `views.compose_email` (GET / POST).
- **Verification Level**: `[Verified from source]`

#### 4. Recipients / Manage Contacts (`/contacts/`)
- **Purpose**: Browse and add/delete recipient contacts.
- **Visible Components**:
  - Search filter input (`#contactSearch`) with clear button (`#clearSearch`).
  - "Add New" button opening `#addContactModal`.
  - "Delete All" button triggering a destructive confirmation alert.
  - Contact table showing recipient fields and individual delete buttons. The current view does not implement server-side pagination or contact editing in the visible table.
- **Client-Side Behavior**: Instant client-side text filtering (`searchContacts()`) hiding table rows matching query without server roundtrips.
- **Backend Views**: `views.manage_contacts`, `views.add_contact`, `views.edit_contact` (registered action), `views.delete_contact`, `views.delete_all_contacts`.
- **Verification Level**: `[Verified from source]`

#### 5. Sent Mails Log (`/sent-mails/`)
- **Purpose**: Complete chronological audit log of all dispatched campaigns.
- **Visible Components**:
  - Search input filtering campaign table.
  - Table columns: Date & Time, Subject & Audience, Delivery Progress bar (green/red), Opened count, Open Rate %, Status pill, Report download button, Delete campaign button.
  - Delivery failure drill-down modal (`#failureModal`).
- **Client-Side Behavior**:
  - Clicking on a Failed status pill triggers `window.showFailures(id)`, fetching `/campaign/failed/<id>/` via AJAX and rendering the partial failure table inside the modal.
  - Auto-refresh: Detects `.auto-refresh` status pills (campaigns currently sending) and polls `Turbo.visit` every 5 seconds.
- **Backend Views**: `views.sent_mails`, `views.export_report`, `views.delete_campaign`, `views.get_failed_emails`.
- **Verification Level**: `[Verified from source]`

#### 6. Analytics (`/analytics/`)
- **Purpose**: Graphical reporting and performance analysis.
- **Visible Components**:
  - 8 KPI cards: Total Campaigns, Delivered, Failed, Success Rate %, Total Sent, Total Opened, Not Opened, Open Rate %.
  - Line Chart: "Emails Sent Over Time" (Chart.js line chart for last 5 campaigns).
  - Donut Chart: "Delivery Breakdown" (Chart.js donut showing Sent vs Failed ratio).
  - Per-Campaign performance breakdown data table.
- **Client-Side Behavior**: Chart.js initialization inside `turbo:load` handler with explicit chart destruction to avoid canvas memory leaks.
- **Backend View**: `views.analytics`.
- **Verification Level**: `[Verified from source]`

#### 7. Scheduled Campaigns (`/campaigns/scheduled/`)
- **Purpose**: Monitor future scheduled email campaigns and cancel pending jobs.
- **Visible Components**:
  - Table of scheduled campaigns: Subject, Scheduled Date/Time, Status pill, Created Date, Sent Time, Error message, Cancel button.
- **Client-Side Behavior**: Submitting the cancel form posts to `/campaign/<id>/cancel/` with CSRF headers, records a flash message in `sessionStorage`, and reloads the page.
- **Backend Views**: `views.scheduled_campaigns`, `views.cancel_scheduled_campaign_view`.
- **Verification Level**: `[Verified from source]`

#### 8. Settings (`/settings/`)
- **Purpose**: Configure outbound SMTP credentials and verify connectivity.
- **Visible Components**:
  - Form: SMTP Host, Port, Use TLS selector, Sender Email Address, App Password with toggle visibility eye icon.
  - "Active Configuration" summary sidebar card.
  - "Save Settings" and "Test Connection" buttons.
- **Client-Side Behavior**: "Test Connection" triggers an AJAX POST to `/settings/test/` and displays a spinner followed by success or error alerts.
- **Backend Views**: `views.settings_page`, `views.save_settings`, `views.test_email_connection`.
- **Verification Level**: `[Verified from source]`

#### 9. Certificate Management (`/certificates/`)
- **Purpose**: Complete studio for managing reusable certificate image templates, generating personalized certificate PDFs in bulk without sending emails, and managing the generated certificate archive.
- **Visible Components**:
  1. **Upload Template Card**: Template name input, image file input (PNG/JPEG), upload button.
  2. **Generate Certificates Card**:
     - Template select dropdown (with data attributes `data-width` and `data-height`).
     - Preview name input.
     - X position, Y position, Font size, and Color picker.
     - Recipient names textarea (up to 200 names, one per line).
     - File upload alternative (`input[type="file"]` accepting `.csv, .xlsx, .xlsm, .xls`).
     - "Preview Settings" button rendering live image preview (`#certificateGenerationPreview`).
     - "Generate and save PDFs" submit button.
  3. **Saved Templates Table**: Displays Name, Format, Dimensions, Created date, Preview link (opens raw template in new tab), and Delete button.
  4. **Certificate Library Card**:
     - Search input (`name="q"`) and Template filter dropdown (`name="template"`).
     - Bulk action bar with "Delete selected" and "Download selected ZIP" buttons.
     - Certificate table: Checkbox column with master "Select All" header, Recipient name, Template name snapshot, Created date, Preview link, Download link, and Delete button.
     - Pagination controls (`Previous` / `Next`).
- **Client-Side Selection & Bulk Action Audit**:
  - **Master Checkbox (`#certificateSelectAll`)**:
    - Disables automatically if `certificates` list is empty (`{% if not certificates %}disabled{% endif %}`).
    - Event listener iterates over `certificateCheckboxes = Array.from(document.querySelectorAll('.certificate-select'))` and checks/unchecks them.
    - **Page-Scope Behavior**: `document.querySelectorAll('.certificate-select')` queries only the 25 rows rendered on the current pagination page. **Select All affects ONLY visible records on the active page, never records across other pages.** `[Verified from source]`
    - Dynamic state synchronization: Each individual checkbox listener checks whether `certificateCheckboxes.every(c => c.checked)` and updates `#certificateSelectAll.checked` accordingly.
  - **Form Disconnection & HTML5 Form Attribute**:
    - The action bar `<form id="certificateBulkForm" method="post" data-turbo="false">` closes immediately before the table.
    - Individual row checkboxes are nested inside `<tbody>` but link to the form via the HTML5 attribute: `form="certificateBulkForm"`.
    - This architecture is valid in HTML5 and ensures all checked IDs across the table are serialized when clicking bulk buttons.
  - **Empty Selection Guard**:
    - Submitting `#certificateBulkForm` executes an event handler verifying `document.querySelectorAll('.certificate-select:checked').length > 0`. If 0, it calls `event.preventDefault()` and displays an alert: `"Select at least one certificate."`.
  - **Delete Confirmation**:
    - The delete button has `data-confirm-delete="true"`. The submit handler triggers `confirm('Delete all selected certificates?')`. If rejected, submission is aborted.
- **Verification Level**: `[Verified from source]`

---

## 5. Backend Architecture & Complete URL Reference

### 5.1 Request Flow and Service Decoupling

The backend follows an explicit layered architecture:
1. **URL Dispatcher (`urls.py`)**: Routes paths to designated views; views apply HTTP method restrictions, and Certificate Management also applies a loopback-only boundary.
2. **Controllers (`views.py` & `certificate_views.py`)**: Parse requests, enforce HTTP method constraints, extract files/POST bodies, validate input limits, and delegate complex transactions to services.
3. **Domain Services (`core/services/`)**:
   - `recipient_import.py`: Normalizes dataframe headers and generates unsaved model instances.
   - `certificate_templates.py`: Enforces decompression bomb safety, image boundaries, and atomic quarantine-backed deletion.
   - `generated_certificates.py`: Bridges PIL rendering with private disk storage and database integrity.
   - `scheduler.py`: Handles APScheduler job registrations and payload transformations.
4. **Data Models (`core/models.py`)**: Encapsulate persistence logic, foreign key cascade behaviors, and indexes.
5. **Private Storage Layer (`core/storage.py`)**: Enforces file storage outside the project directory and disallows direct web URL generation.

### 5.2 Complete Verified URL Route Reference

| URL Pattern | HTTP Method | View Handler | Route Type | Access Restriction | DB Operations | File Operations |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `/admin/` | `GET`, `POST` (Django admin routes) | `django.contrib.admin.site.urls` | Admin | Django admin authentication/permissions | Admin-managed models | As enabled by admin forms |
| `/` | `GET` | `views.landing` | Browser Page | Public | None | None |
| `/dashboard/` | `GET` | `views.dashboard` | Browser Page | Public (Local/LAN) | Read `Recipient`, `EmailCampaign`, `EmailLog` | None |
| `/compose/` | `GET`, `POST` | `views.compose_email` | Browser Page / Form | Public (Local/LAN) | Create `EmailCampaign`; Read `Recipient` | Read uploaded attachments & cert template |
| `/upload/` | `POST` | `views.upload_excel` | Form Action | Public (Local/LAN) | Bulk create `Recipient` | Read uploaded Excel file |
| `/contacts/` | `GET` | `views.manage_contacts` | Browser Page | Public (Local/LAN) | Read `Recipient` | None |
| `/contacts/add/` | `POST` | `views.add_contact` | Form Action | Public (Local/LAN) | Create `Recipient` | None |
| `/contacts/edit/<int:id>/` | `POST` | `views.edit_contact` | Form Action | Public (Local/LAN) | Update `Recipient` | None |
| `/contacts/delete/<int:id>/` | `GET` | `views.delete_contact` | Action Endpoint | Public (Local/LAN) | Delete `Recipient` | None |
| `/contacts/delete-all/` | `POST` | `views.delete_all_contacts` | Form Action | Public (Local/LAN) | Bulk delete all `Recipient` | None |
| `/sent-mails/` | `GET` | `views.sent_mails` | Browser Page | Public (Local/LAN) | Read `EmailCampaign`, `EmailLog` | None |
| `/export/<int:campaign_id>/` | `GET` | `views.export_report` | CSV Download | Public (Local/LAN) | Read `EmailCampaign`, `EmailLog` | Stream CSV response |
| `/campaign/delete/<int:campaign_id>/` | `GET` | `views.delete_campaign` | Action Endpoint | Public (Local/LAN) | Cascade delete `EmailCampaign` & `EmailLog` | None |
| `/campaign/failed/<int:campaign_id>/` | `GET` | `views.get_failed_emails` | HTML Fragment | Public (Local/LAN) | Read `EmailLog` (filter Failed) | None |
| `/campaign/<int:campaign_id>/schedule/` | `POST` | `views.schedule_campaign_view` | JSON Action | Public (Local/LAN) | Create `ScheduledCampaign`; Read `EmailCampaign` | Read & base64 serialize uploaded files |
| `/campaign/<int:scheduled_campaign_id>/cancel/` | `POST` | `views.cancel_scheduled_campaign_view` | JSON Action | Public (Local/LAN) | Update `ScheduledCampaign` status | Remove job from APScheduler |
| `/campaigns/scheduled/` | `GET` | `views.scheduled_campaigns` | Browser Page / JSON | Public (Local/LAN) | Read `ScheduledCampaign`, `EmailCampaign` | None |
| `/analytics/` | `GET` | `views.analytics` | Browser Page | Public (Local/LAN) | Read `EmailCampaign`, `EmailLog` | None |
| `/settings/` | `GET` | `views.settings_page` | Browser Page | Public (Local/LAN) | Read `MailSettings` | None |
| `/settings/save/` | `POST` | `views.save_settings` | Form Action | Public (Local/LAN) | Create/Update `MailSettings` (id=1) | None |
| `/settings/test/` | `POST` | `views.test_email_connection` | JSON Action | Public (Local/LAN) | Read `MailSettings` | Opens/closes live SMTP socket |
| `/preview-certificate/` | `POST` | `views.preview_certificate` | JSON Preview | Public (Local/LAN) | None | In-memory PIL render from upload |
| `/track/email-open/<str:tracking_token>/` | `GET` | `views.track_email_open` | Tracking Pixel | Public (Global) | Update `EmailLog` (`last_opened_at`, `open_count`) | Returns binary 1x1 GIF |
| `/certificates/` | `GET` | `certificate_views.certificate_management` | Browser Page | **No login; loopback peer only** | Read `CertificateTemplate`, `GeneratedCertificate` | None |
| `/certificates/templates/upload/` | `POST` | `certificate_views.upload_certificate_template` | Form Action | **No login; loopback peer only** + CSRF | Create `CertificateTemplate` | Validates & saves private image |
| `/certificates/templates/<int:template_id>/preview/` | `GET` | `certificate_views.preview_certificate_template` | Binary Preview | **No login; loopback peer only** | Read `CertificateTemplate` | Reads private template image |
| `/certificates/templates/<int:template_id>/delete/` | `POST` | `certificate_views.delete_certificate_template_view` | Form Action | **No login; loopback peer only** + CSRF | Delete `CertificateTemplate` | Quarantines & unlinks private file |
| `/certificates/generate/preview/` | `POST` | `certificate_views.preview_certificate_generation` | Binary Preview | **No login; loopback peer only** + CSRF | Read `CertificateTemplate` | In-memory PIL render from private file |
| `/certificates/generate/` | `POST` | `certificate_views.generate_certificates` | Form Action | **No login; loopback peer only** + CSRF | Bulk create `GeneratedCertificate` | Generates & saves private PDFs |
| `/certificates/library/<int:certificate_id>/preview/` | `GET` | `certificate_views.preview_generated_certificate` | Binary Inline | **No login; loopback peer only** | Read `GeneratedCertificate` | Streams private PDF (`inline`) |
| `/certificates/library/<int:certificate_id>/download/`| `GET` | `certificate_views.download_generated_certificate` | Binary Download | **No login; loopback peer only** | Read `GeneratedCertificate` | Streams private PDF (`attachment`) |
| `/certificates/library/<int:certificate_id>/delete/` | `POST` | `certificate_views.delete_generated_certificate_view` | Form Action | **No login; loopback peer only** + CSRF | Delete `GeneratedCertificate` | Quarantines & unlinks private PDF |
| `/certificates/library/delete/` | `POST` | `certificate_views.bulk_delete_generated_certificates`| Form Action | **No login; loopback peer only** + CSRF | Bulk delete `GeneratedCertificate` | Quarantines & unlinks private PDFs |
| `/certificates/library/export-zip/` | `POST` | `certificate_views.export_generated_certificates_zip`| Binary Download | **No login; loopback peer only** + CSRF | Read `GeneratedCertificate` | Compresses private PDFs into ZIP |

The methods in the table describe the route's page/action usage. Only the tracking and scheduled-campaign handlers have explicit GET/POST decorators; Certificate Management views apply `@require_GET`/`@require_POST` plus a loopback-only guard. Most legacy handlers do not consistently reject other methods. In particular `/contacts/delete/<id>/` and `/campaign/delete/<id>/` perform destructive operations without an HTTP-method guard and are invoked as `GET` from current UI links. This is a source-confirmed limitation, not an endorsement.

Application routes other than Certificate Management are not protected by a login decorator; "Public (Local/LAN)" means no route-level identity restriction, not a guaranteed local-only boundary. Exposure depends on network binding, firewall, and host configuration. The tracking URL is intentionally public to email clients and uses an unguessable token. Django CSRF middleware applies to unsafe methods when forms provide a CSRF token.

---

## 6. Database Schema, Models & Migration Analysis

### 6.1 Entity-Relationship Diagram

```mermaid
erDiagram
    EmailCampaign ||--o{ EmailLog : "has recipient-level outcomes"
    EmailCampaign ||--o{ ScheduledCampaign : "scheduled under"
    CertificateTemplate ||--o{ GeneratedCertificate : "generates (SET_NULL on delete)"

    Recipient {
        bigint id PK
        varchar_255 name
        varchar_255 college
        varchar_50 year
        varchar_254 email
        varchar_20 mobile
        varchar_255 event_name
        jsonb extra_data
        timestamptz created_at
    }

    EmailCampaign {
        bigint id PK
        varchar_255 subject
        text body
        timestamptz sent_at
        integer total_recipients
        integer success_count
        integer failed_count
    }

    EmailLog {
        bigint id PK
        bigint campaign_id FK
        varchar_255 recipient_name
        varchar_254 recipient_email
        varchar_20 status
        text error_message
        timestamptz timestamp
        boolean opened
        uuid tracking_token UK
        timestamptz opened_at
        timestamptz last_opened_at
        integer open_count
    }

    MailSettings {
        bigint id PK
        varchar_255 email_host
        integer email_port
        varchar_254 email_user
        varchar_255 email_password
        boolean use_tls
    }

    ScheduledCampaign {
        bigint id PK
        bigint campaign_id FK
        timestamptz scheduled_at
        varchar_20 status
        varchar_255 job_id UK
        jsonb payload
        timestamptz created_at
        timestamptz updated_at
        timestamptz sent_at
        text error_message
    }

    CertificateTemplate {
        bigint id PK
        varchar_255 name "Indexed"
        varchar_100 template_file "Private Storage"
        varchar_5 image_format
        integer width
        integer height
        timestamptz created_at "Indexed"
        timestamptz updated_at
    }

    GeneratedCertificate {
        bigint id PK
        varchar_255 recipient_name "Indexed"
        bigint template_id FK "Nullable (SET_NULL)"
        varchar_255 template_name_snapshot
        varchar_100 pdf_file "Private Storage"
        jsonb generation_settings
        timestamptz created_at "Indexed"
    }
```

`Recipient` has no foreign-key relationship to either `EmailCampaign` or `EmailLog`; dispatch selects recipient rows and copies recipient identity into the per-recipient log. The campaign-to-log and campaign-to-schedule relationships, and template-to-generated-certificate `SET_NULL` relationship, are represented above.

### 6.2 Detailed Model Specifications

#### 1. `Recipient`
- **Purpose**: Stores student and contact records imported via Excel or created manually.
- **Key Fields**: `name`, `college`, `year`, `email`, `mobile`, `event_name`, `extra_data` (JSON field), `created_at`.
- **Primary Key**: `id` (BigAutoField).
- **Relationships**: Queried dynamically during campaign dispatch and mapped into `EmailLog`.

#### 2. `EmailCampaign`
- **Purpose**: Tracks individual email blast events, recording body content, timestamps, and aggregate success/failure tallies.
- **Key Fields**: `subject`, `body`, `sent_at`, `total_recipients`, `success_count`, `failed_count`.
- **Primary Key**: `id` (BigAutoField).

#### 3. `EmailLog`
- **Purpose**: Individual per-recipient audit trail for every dispatched email.
- **Key Fields**: `campaign` (FK to `EmailCampaign`, `on_delete=models.CASCADE`), `recipient_name`, `recipient_email`, `status` (`Sent`/`Failed`), `error_message`, `timestamp`, `opened` (bool), `tracking_token` (UUID, unique, indexed), `opened_at`, `last_opened_at`, `open_count`.

#### 4. `MailSettings`
- **Purpose**: Singleton-style database record (enforced as `id=1` in views) storing active SMTP credentials.
- **Key Fields**: `email_host`, `email_port`, `email_user`, `email_password` (stored in plaintext), `use_tls`.

#### 5. `ScheduledCampaign`
- **Purpose**: Represents an email campaign scheduled for automated future dispatch.
- **Key Fields**: `campaign` (FK to `EmailCampaign`, `on_delete=models.CASCADE`), `scheduled_at`, `status` (`scheduled`, `sending`, `sent`, `failed`, `cancelled`), `job_id` (unique), `payload` (JSON storing serialized recipient IDs, base64 attachments, and cert parameters), `sent_at`, `error_message`.
- **Constraints**: `UniqueConstraint(fields=['campaign'], condition=Q(status='scheduled'), name='one_active_schedule_per_campaign')`.

#### 6. `CertificateTemplate`
- **Purpose**: Registry of reusable high-resolution certificate base images.
- **Key Fields**: `name` (`db_index=True`), `template_file` (ImageField using `certificate_private_storage`), `image_format` (`PNG`/`JPEG`), `width`, `height`, `created_at` (`db_index=True`), `updated_at`.

#### 7. `GeneratedCertificate`
- **Purpose**: Permanent record of an independently generated certificate PDF.
- **Key Fields**:
  - `recipient_name` (`db_index=True`).
  - `template` (FK to `CertificateTemplate`, `null=True`, `blank=True`, `on_delete=models.SET_NULL`).
  - `template_name_snapshot`: String snapshot preserving the original template name even if the parent `CertificateTemplate` record is deleted.
  - `pdf_file` (FileField using `certificate_private_storage`).
  - `generation_settings`: JSON snapshot storing `{x, y, font_size, color}`.
  - `created_at` (`db_index=True`).

### 6.2.1 Model Consumers

| Model | Primary readers/writers and consumers |
| :--- | :--- |
| `Recipient` | Contact management and Excel import; compose recipient selection; immediate and scheduled delivery recipient lookup. No campaign/log foreign key is defined. |
| `EmailCampaign` | Compose and scheduling create/read; sending updates aggregates; sent-mail and analytics pages read; campaign export/delete actions consume. |
| `EmailLog` | Delivery workers write per-recipient outcomes; tracking endpoint updates open fields; sent-mail, failed-recipient fragment, exports, and analytics read. |
| `MailSettings` | Settings page reads; settings save writes; test-connection and email dispatch read SMTP configuration. |
| `ScheduledCampaign` | Schedule/cancel views and scheduler service/management command create, reconcile, update, and execute. |
| `CertificateTemplate` | Certificate management view/service upload, list, preview, and delete; generation service uses selected image and metadata. |
| `GeneratedCertificate` | Generation service writes PDF records; library view searches/filters/pages; preview/download/delete/ZIP endpoints read or delete. |

### 6.3 Critical Database Verification Distinction

A rigorous audit requires distinguishing between code definitions, migration files, recorded migration state, and actual tables in the PostgreSQL catalog:

1. **Models Defined in Source Code**:
   `Recipient`, `EmailCampaign`, `EmailLog`, `MailSettings`, `ScheduledCampaign`, `CertificateTemplate`, and `GeneratedCertificate`. `[Verified from source]`
2. **Tables Expected by Current Migration Files**:
   The current source migration chain `0001`–`0007` defines the tables and indexes for these models. `[Verified from source]`
3. **Migrations Recorded as Applied in Working Database**:
   `showmigrations core` reports all source migrations `0001`–`0007` as applied, and `migrate --plan` reported no pending operations. `[Runtime-verified]`
   The live `django_migrations` recorder also contains a core record named `0004_emaillog_opened_emaillog_opened_at_and_more`, which does not match a migration filename currently present in `core/migrations/`. This source/recorder discrepancy is confirmed; its origin and operational effect are `[Not verified]`.
4. **Tables Confirmed to Exist in Live Database**:
   Read-only PostgreSQL `information_schema` inspection confirmed:
   - `core_recipient`
   - `core_emailcampaign`
   - `core_emaillog`
   - `core_mailsettings`
   - `core_scheduledcampaign`
   - `core_certificatetemplate`
   - `core_generatedcertificate`
   - `django_apscheduler_djangojob`
   - `django_apscheduler_djangojobexecution`
   - Standard Django auth, session, and admin tables. `[Runtime-verified]`

---

## 7. Email Delivery Engine & Workflow

### 7.1 Detailed Step-by-Step Delivery Flow

```mermaid
sequenceDiagram
    autonumber
    actor User as User (Browser)
    participant Compose as Compose View
    participant Thread as Background Thread
    participant Pool as ThreadPoolExecutor (2 Workers)
    participant Batch as process_email_batch
    participant SMTP as Gmail SMTP Server
    participant DB as PostgreSQL DB
    actor Recipient as Recipient

    User->>Compose: Submit Email Form (Subject, Body, Selected IDs, Cert Config)
    Compose->>DB: Create EmailCampaign Record
    Compose->>Thread: Spawn daemon Thread(send_bulk_emails_task)
    Compose-->>User: Redirect to Dashboard ("Campaign started!")

    Thread->>Thread: Clean HTML (<p> -> <div>, append Ref ID)
    Thread->>Thread: Divide recipients into chunks (BATCH_SIZE = 10)
    Thread->>Pool: Submit chunk tasks to Executor (max_workers=2)

    loop For each chunk (Worker Thread)
        Pool->>Batch: Execute process_email_batch(chunk)
        Batch->>SMTP: Open custom EmailBackend connection
        loop For each recipient in chunk
            Batch->>Batch: Replace placeholders (@Name, @College, etc.)
            Batch->>Batch: Inject 1x1 Tracking Pixel (<img src=...>)
            opt Certificate Configured
                Batch->>Batch: In-memory PIL generate_certificate() -> PDF
                Batch->>Batch: Attach "Certificate_<Name>.pdf"
            end
            Batch->>SMTP: Send EmailMultiAlternatives
            Batch->>Batch: Record success or catch exception
        end
        Batch->>SMTP: Close EmailBackend connection
        Batch->>DB: Bulk create EmailLog records
        Batch->>DB: Close thread database connection (db_conn.close())
    end

    Thread->>DB: Update EmailCampaign (success_count, failed_count)

    Recipient->>Recipient: Opens Email in Client
    Recipient->>Compose: HTTP GET /track/email-open/<uuid>/
    Compose->>DB: Atomic select_for_update, increment open_count
    Compose-->>Recipient: Return 1x1 Transparent GIF
```

### 7.2 Technical Implementation Mechanics

- **HTML Normalization & Anti-Clipping**:
  - `views.py` replaces `<p>` tags with `<div style='margin:0; padding:0; line-height:1.2;'>` to prevent unwanted line breaks across various email clients.
  - Generates a unique 8-character UUID string and appends `<div style='...'>Ref ID: {unique_id}</div>` to the footer. This ensures that duplicate email contents sent to the same domain do not get collapsed into a single conversation thread by Gmail's grouping algorithm.
- **Auto-Zip Multi-File Attachments**:
  - If a user attaches more than 1 file in the compose form, `views.py` automatically compresses them into an in-memory zip archive named `All_Attachments.zip` using `zipfile.ZipFile`, reducing upload overhead and attachment counts.
- **Asynchronous Execution**:
  - `compose_email` initiates dispatch via `threading.Thread(target=send_bulk_emails_task, daemon=True)`. The web request returns immediately to the user.
- **Concurrency & Connection Pooling**:
  - `send_bulk_emails_task` partitions the recipient list into batches of `BATCH_SIZE = 10`.
  - Employs `concurrent.futures.ThreadPoolExecutor(max_workers=2)` to process batches concurrently.
  - Inside each worker thread (`process_email_batch`), a dedicated `EmailBackend` instance connects to SMTP, delivers the 10 emails sequentially, and disconnects, avoiding socket timeout issues.
- **Thread Connection Cleanliness**:
  - Each thread explicitly calls `db_conn.close()` at the end of the batch to prevent connection exhaustion in PostgreSQL.

---

## 8. Recipient Import Engine: Excel & CSV

### 8.1 Shared Parsing Pipeline

The recipient import logic is centralized in [`core/services/recipient_import.py`](file:///c:/Users/Karan/Desktop/email_sender/core/services/recipient_import.py) via `parse_recipient_upload(upload, *, allow_csv=False)`.

#### Supported Column Aliases & Normalization

Column headers in uploaded sheets are stripped of whitespace and lowercased (`columns.str.strip().str.lower()`), then mapped using `COLUMN_MAP`:

| Standard Model Field | Accepted Spreadsheet Header Variations |
| :--- | :--- |
| `name` | `name` |
| `email` | `email`, `e-mail id`, `email id` |
| `college` | `college`, `course` |
| `year` | `year` |
| `mobile` | `mobile`, `mobile no`, `mobile number` |
| `event_name` | `event`, `event name` |

Values are sanitized via `safe(val)`: if `pd.isna(val)` is true, it yields `''`; otherwise, it strips whitespace.

### 8.2 Important Functional Differences

| Parameter / Feature | Manage Contacts Upload (`views.upload_excel`) | Certificate Generation (`certificate_views.generate_certificates`) |
| :--- | :--- | :--- |
| **Supported File Formats** | **Excel only** (`.xlsx`, `.xls`) | **Both CSV and Excel** (`.csv`, `.xlsx`, `.xlsm`, `.xls`) |
| **`allow_csv` Flag** | `False` (default) | `True` |
| **Database Persistence** | Inserts rows into `core_recipient` via `bulk_create` | **Zero database contact writes**; extracts names only |
| **File Size Limit** | None enforced in view (Django default) | Enforced at `MAX_NAME_UPLOAD_BYTES = 5 MB` |
| **Row Count Limit** | Unlimited | Enforced at `MAX_CERTIFICATE_NAMES = 200` names |

`[Verified from source & Test-verified]`

---

## 9. Direct-Upload Certificate Workflow (Compose Email)

### 9.1 Compose Email Certificate Flow

In the original email workflow, certificates are created on-the-fly and attached directly to outbound messages without being archived in the Certificate Library:

1. **Input**: User uploads a certificate template image (`cert_template`) directly on the compose page and specifies `cert_x`, `cert_y`, `cert_font_size`, `cert_color`.
2. **Preview Endpoint (`/preview-certificate/`)**:
   - Accepts POST containing the raw image and coordinates.
   - Loads image with PIL, renders a fixed sample name, encodes the preview as base64 PNG, and returns JSON: `{"status": "success", "image": "<base64>"}`.
   - This legacy direct-upload path does not use the saved-template service's content/size/dimension validation; the view relies on Pillow to open the upload. A source size/format allowlist was not identified for this path.
3. **Execution during Email Dispatch**:
   - Inside `process_email_batch`, if `cert_data` is present, it invokes `generate_certificate(template_bytes, student_name, x, y, font_size, color)`.
   - The returned PDF byte string is attached directly to `EmailMultiAlternatives` as `Certificate_<Recipient_Name>.pdf`.
   - **Zero Persistence**: The generated PDF is never saved to disk or database. Once the email is transmitted, the PDF exists only in the recipient's inbox.

### 9.2 Shared Renderer Logic (`views.generate_certificate`)

Both the direct email workflow and the new Certificate Management subsystem share the core rendering function:
- **Font Selection**:
  - Attempts to load `C:/Windows/Fonts/arialbd.ttf` (Arial Bold).
  - Falls back to `ImageFont.load_default()` if Arial Bold is missing.
- **Center Positioning**:
  - Calculates text bounding box via `draw.textbbox((0, 0), student_name, font=font)`.
  - Centers text by subtracting half the rendered width and height:
    $$\text{final\_x} = x - \frac{\text{width}}{2}, \quad \text{final\_y} = y - \frac{\text{height}}{2}$$
- **Output Formats**:
  - If `output_format == 'PNG'`: Saves image buffer as PNG (used for preview endpoints).
  - Default: Converts image to `RGB` and saves buffer as PDF (`img.convert('RGB').save(..., format='PDF')`).

---

## 10. Certificate Management Feature — In-Depth Audit

### 10.1 Saved Certificate Templates

- **Upload & Validation (`services/certificate_templates.py`)**:
  - **Size Limit**: Enforced at `MAX_TEMPLATE_BYTES = 25 MB`. Chunks are inspected before decoding.
  - **Format Support**: Content-verified PNG and JPEG only (`ALLOWED_IMAGE_FORMATS`).
  - **Decompression Bomb Protection**: Hooks into Pillow's warning system by treating `Image.DecompressionBombWarning` as an immediate error.
  - **Dimension Limits**: Maximum 8,000 pixels per side (`MAX_IMAGE_DIMENSION`) and 24,000,000 total pixels (`MAX_IMAGE_PIXELS`).
  - **Frame Count**: Multi-frame/animated files (such as animated GIFs or APNGs) are strictly rejected (`n_frames != 1`).
  - **Name Normalization**: Names are normalized via Unicode `NFKC`, stripped of control characters (`Cc`, `Cf`, `Cs`), and restricted to 255 characters.
- **Storage Path**:
  - Files are stored in the private directory via `certificate_template_upload_to`:
    `certificate-templates/<uuid4_hex>.<png|jpg>`
  - Storage is opaque; original client filenames are discarded.
- **Two-Phase Safe Deletion**:
  - In `delete_certificate_template(template_id)`:
    1. Locks template row in an atomic transaction (`select_for_update()`).
    2. Verifies that the physical file exists on disk.
    3. Renames the file to a quarantine filename: `.<uuid4_hex>.deleting`.
    4. Deletes the database record.
    5. If the database transaction rolls back, restores the quarantined file to its original path.
    6. Upon successful commit, unlinks the quarantine file.

### 10.2 Independent Certificate Generation

- **Inputs**:
  - Manual text area (`names`) accepting one name per line, OR file upload (`names_file`) accepting CSV/Excel.
  - Reject condition: Specifying both manual names and a file simultaneously returns a validation error.
  - Total names capped at `MAX_CERTIFICATE_NAMES = 200`.
- **Decoupling from Email Engine**:
  - Execution runs completely inside `certificate_views.generate_certificates`.
  - No `EmailCampaign` or `EmailLog` is created.
  - `send_bulk_emails_task` is **never called**.
  - No records are added to `Recipient`.
- **Per-Certificate Atomic Persistence**:
  - Iterates over names; invokes `create_generated_certificate`.
  - Renders PDF in memory, writes to `generated-certificates/<uuid4_hex>.pdf`, and creates `GeneratedCertificate` record.
  - If a single recipient fails, successful certificates are preserved; errors are collected and reported in UI messages.
  - If the database write fails after file creation, the orphaned file is deleted immediately.

```mermaid
flowchart TD
    Browser[Certificate Management form] --> Guard[Loopback-only check; no login]
    Guard --> Validate[Validate template, names and rendering options]
    Validate --> Parse[Manual names or supported CSV/Excel name column]
    Parse --> Render[Shared PDF renderer, once per name]
    Render --> Store[Write PDF to private storage]
    Store --> Record[Create GeneratedCertificate record]
    Record --> Summary[Report successful records and per-name failures]
    Render -. failure for one name .-> Summary
    Summary -. no call to email delivery .-> Done[No campaign or SMTP send]
```

### 10.3 Saved Generated Certificates Library

- **Model Relationships & Cascades**:
  - `GeneratedCertificate.template` is a nullable foreign key with `on_delete=models.SET_NULL`.
  - **Template Deletion Survival**: When a `CertificateTemplate` is deleted, its generated certificates **remain intact**, preserving the rendered PDF and `template_name_snapshot`. `[Test-verified]`
- **Search, Filter & Pagination**:
  - Search query `q` filters across `recipient_name__icontains` and `template_name_snapshot__icontains`.
  - Dropdown `template` filters by `template_id`.
  - Paged at `CERTIFICATE_PAGE_SIZE = 25` items per page.
- **Delivery Headers**:
  - Binary endpoints (`preview_generated_certificate` and `download_generated_certificate`) stream PDFs with strict private headers:
    - `Cache-Control: private, no-store, max-age=0, must-revalidate`
    - `X-Content-Type-Options: nosniff`
    - `X-Frame-Options: DENY`
    - `Content-Security-Policy: default-src 'none'; sandbox`

### 10.4 ZIP Export Implementation & Audit

The bulk ZIP export is implemented in `certificate_views.export_generated_certificates_zip`:

1. **Selection & Limits**:
   - Parses and validates `certificate_ids`. Enforces at least one and at most `MAX_ZIP_CERTIFICATES = 50` certificates.
   - Every submitted ID must resolve; a missing certificate fails the request rather than producing a partial archive.
   - Enforces a total uncompressed-size limit of `MAX_ZIP_BYTES = 50 MB` (`52,428,800` bytes); exceeding it returns `HTTP 413 Payload Too Large`.
2. **Archive Construction**:
   - Builds the archive in memory using `io.BytesIO()` and `zipfile.ZipFile(..., compression=zipfile.ZIP_DEFLATED)`.
   - Reads each selected private PDF into memory, bounded by the remaining uncompressed-size limit, then writes those bytes to the archive. This is not streaming ZIP generation or temporary-disk storage.
   - Also rejects an archive that exceeds the configured compressed-output-size bound.
3. **Response Headers**:
   - `Content-Type: application/zip`
   - `Content-Disposition: attachment; filename="certificates.zip"`
   - `Cache-Control: private, no-store, max-age=0, must-revalidate`
   - `X-Content-Type-Options: nosniff`
4. **Turbo Form Handling (`data-turbo="false"`)**:
   - The bulk action form explicitly declares `<form id="certificateBulkForm" method="post" data-turbo="false">`.
   - This opts the form out of Turbo handling so the browser uses its normal form-navigation/download handling for the binary response. The expected purpose is source-derived; whether the browser actually saves the file has not been manually verified.
   - CSRF is enforced by Django middleware and the form includes `{% csrf_token %}`.
   - Error responses include 400 for invalid IDs, 404 for missing records/files, 413 for limits, and 500 if ZIP creation fails.
   - **Verification levels**: ZIP archive creation, selected-record validation, and response headers are covered by tests, previously reported but not rerun in this audit. Actual browser download: `[Not verified]`.

### 10.5 Download Filename Sanitization & Privacy

Exported filenames are constructed via `_certificate_download_filename(certificate)` and `_unique_zip_filename`:

- **Hierarchy**:
  1. Primary: `certificate.template_name_snapshot`
  2. Fallback: `certificate.template.name` (if linked)
  3. Final Fallback: `"certificate.pdf"`
- **Privacy Preservation**: Recipient names are **intentionally omitted** from exported filenames to prevent PII leakage when sharing or archiving certificate files. `[Test-verified]`
- **Sanitization Algorithm**:
  - Normalizes via Unicode `NFC`.
  - Retains alphanumeric characters, spaces, underscores, and hyphens; replaces all other characters with `_`.
  - Truncates to 150 characters.
  - Windows Reserved Word Guard: If filename matches `CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`, prefixes with an underscore (e.g., `_CON.pdf`).
- **Unicode Handling in HTTP Header**:
  - If ASCII: `Content-Disposition: attachment; filename="Name.pdf"`
  - If non-ASCII: Formats RFC 5987 / RFC 6266 encoding: `filename*=UTF-8''<url_encoded>.pdf`.
- **Collision Resolution inside ZIP**:
  - `_unique_zip_filename` tracks used lowercase names.
  - If a collision occurs, it appends sequential suffixes: `Certificate.pdf`, `Certificate_2.pdf`, `Certificate_3.pdf`. `[Test-verified]`

### 10.6 Access Control & Security Boundaries

Certificate Management no longer requires Django login or staff membership. All 11 endpoints use the `local_only` decorator and are reachable anonymously from a loopback client. Requests from non-loopback peer addresses, or requests carrying `Forwarded`, `X-Forwarded-For`, or `X-Real-IP`, receive HTTP 403. This is a network boundary, not user authentication.

```python
@local_only
```

#### Security Properties & Boundaries

- **Anonymous Local Access**: Certificate Management pages/actions do not require a login session or `is_staff=True`.
- **Loopback Boundary**: Only loopback `REMOTE_ADDR` values are accepted; forwarded-IP headers are rejected. The guard does not depend on `DEBUG`.
- **No remote certificate access**: A browser reaching the application through a LAN address or proxy is not treated as loopback, and is denied access to certificate management. This retained boundary is intentional to avoid exposing saved PDFs, template files, and destructive actions to arbitrary network clients.
- **CSRF Enforcement**: All state-changing POST endpoints (`upload_certificate_template`, `delete_certificate_template_view`, `preview_certificate_generation`, `generate_certificates`, `delete_generated_certificate_view`, `bulk_delete_generated_certificates`, `export_generated_certificates_zip`) require valid CSRF tokens.
- **Private Storage Isolation**: Uploaded certificate templates and generated PDF certificates are stored in `CERTIFICATE_PRIVATE_ROOT` outside public static/media trees with randomized UUID4 filenames and no public HTTP URLs.
- **Security Finding & Architecture Context**:
  > [!NOTE]
  > **Remaining authentication**: Django's built-in authentication middleware and admin login remain enabled for `/admin/`; they are not required by the MailForge application pages. All application routes (dashboard, campaigns, contacts, settings, and certificates) are available without login, with Certificate Management additionally restricted to local loopback requests.

---

## 11. Email Scheduling & Background Execution Engine

### 11.1 Scheduling Architecture

The scheduling engine integrates Django models with APScheduler via `django-apscheduler`:

```mermaid
sequenceDiagram
    autonumber
    actor User as User
    participant View as schedule_campaign_view
    participant Svc as scheduler.py
    participant DB as PostgreSQL (ScheduledCampaign & DjangoJob)
    participant Daemon as run_scheduler Management Command
    participant Worker as execute_scheduled_campaign

    User->>View: POST /campaign/<id>/schedule/ (Timestamp, Recipient IDs, Assets)
    View->>Svc: schedule_campaign(campaign, scheduled_at, ids, attachments, cert)
    Svc->>Svc: Serialize payload (base64 attachments & cert)
    Svc->>DB: Insert ScheduledCampaign (status='scheduled')
    View-->>User: JSON Response (scheduled_campaign_id)

    Note over Daemon: Background Process (run_scheduler)
    Daemon->>Daemon: Reconcile loop runs every 30 seconds
    Daemon->>DB: Query ScheduledCampaign(status='scheduled')
    Daemon->>DB: Register missing jobs in DjangoJobStore

    Note over Daemon: Due Execution Time Reached
    Daemon->>Worker: Trigger execute_scheduled_campaign(scheduled_id)
    Worker->>DB: Atomic select_for_update, set status='sending'
    Worker->>Worker: Deserialize payload, fetch recipients
    Worker->>Worker: Call send_bulk_emails_task(...)
    alt Delivery Successful
        Worker->>DB: Update status='sent', set sent_at=now()
    else Delivery Failed
        Worker->>DB: Update status='failed', record error_message
    end
```

### 11.2 Components & Operational Characteristics

- **Payload Serialization (`services/scheduler.py`)**:
  - `serialize_payload`: Encodes binary attachment contents and certificate template image bytes into ASCII base64 strings inside `ScheduledCampaign.payload` (JSONB).
  - This design snapshot ensures that scheduled campaigns execute with the exact file contents provided at scheduling time, regardless of subsequent filesystem edits.
- **Job Store Configuration**:
  - Configured with `jobstores={'default': DjangoJobStore()}`, persisting scheduled triggers to `django_apscheduler_djangojob` in PostgreSQL.
- **Worker Execution (`core/management/commands/run_scheduler.py`)**:
  - Runs as a persistent blocking process (`BlockingScheduler`).
  - Implements graceful shutdown traps for `SIGTERM` and `SIGINT`.
  - Runs `reconcile_scheduled_jobs` at startup and every 30 seconds thereafter:
    - Removes jobs associated with `CANCELLED` campaigns from APScheduler.
    - Registers any `SCHEDULED` campaigns present in the database that are missing from APScheduler.
- **Misfire Grace Time**:
  - Configured with `misfire_grace_time=300` (5 minutes), allowing delayed executions to trigger if the scheduler daemon was temporarily stopped.

---

## 12. Campaign Analytics, Logs & Open Tracking

### 12.1 Open Tracking Mechanism

- **Tracking Token**: When an email is prepared in `process_email_batch`, a unique UUID v4 is generated and assigned to `EmailLog.tracking_token`.
- **Pixel Injection**:
  - If `EMAIL_TRACKING_BASE_URL` is configured in `settings.py`:
    - Injects: `<img src="{base_url}/track/email-open/{token}/" width="1" height="1" alt="" style="display:block;width:1px;height:1px;border:0;" />`.
  - If `EMAIL_TRACKING_BASE_URL` is empty, no pixel is injected and tracking is bypassed.
- **Webhook Endpoint (`/track/email-open/<uuid>/`)**:
  - Matches the tracking token in `EmailLog` where `status == 'Sent'`.
  - Executes an atomic transaction with `select_for_update()`.
  - Sets `opened = True` and records `opened_at = now()` on first open.
  - Updates `last_opened_at = now()` and increments `open_count = F('open_count') + 1` on every subsequent request.
  - Always returns `HTTP 200` with binary `TRANSPARENT_GIF` (43 bytes), even if the UUID is invalid, preventing broken image indicators in recipient email clients.

### 12.2 Limitations of Email Open Tracking

> [!NOTE]
> **Open Tracking Technical Constraints**:
> 1. **Image Blocking**: If a recipient's mail client (e.g., Outlook, Thunderbird) blocks external images by default, no request reaches the tracking endpoint, resulting in unrecorded opens.
> 2. **Image Proxying / Pre-fetching**: Modern webmail providers (notably Google Image Proxy and Apple Mail Privacy Protection) pre-fetch and cache images on proxy servers upon delivery. This can register an "Open" event automatically before or without a human opening the email.
> 3. **Plaintext Fallback**: Text-only email views do not execute HTML images and cannot trigger tracking.

---

## 13. Configuration & Environment Management

### 13.1 Environment Variables Inventory

The following settings are consumed across `settings.py` and application code:

| Setting / environment name | Definition and source | Consumer / behavior |
| :--- | :--- | :--- |
| `SECRET_KEY` | Final assignment in `settings.py` reads `os.getenv('SECRET_KEY')` with no fallback. An earlier literal assignment is overwritten later; its value is intentionally not reproduced here. | Django cryptographic signing, sessions, and CSRF. Do not rely on the overwritten literal; configure a private environment value. |
| `DEBUG` | `os.getenv('DEBUG') == 'True'`; false if missing or any other spelling/value. | Django debug mode and template error tracing. |
| `ALLOWED_HOSTS` | Hardcoded in settings to the configured deployment host and `127.0.0.1`; not read from an environment variable. | Django Host header validation. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` | Read from process environment after `load_dotenv()`. Values are not documented. | PostgreSQL `DATABASES['default']`; DB port `5432` is hardcoded. |
| `EMAIL_USER`, `EMAIL_PASSWORD` | Read from process environment after `load_dotenv()`; values are not documented. | Default Django SMTP backend credentials. |
| SMTP host, port, TLS | Hardcoded defaults in `settings.py` (`smtp.gmail.com`, `587`, TLS enabled); settings UI can separately persist SMTP details in `MailSettings`. | Default email backend and the database-backed settings UI. |
| `EMAIL_TRACKING_BASE_URL` | Environment-backed, defaults to empty string. | Tracking URL creation; an empty value prevents pixel injection. |
| `CERTIFICATE_PRIVATE_ROOT` | Optional environment override; defaults on Windows under `%LOCALAPPDATA%\email_sender\certificate_private` and on non-Windows under a parent directory. Resolved and checked against project/public storage roots. | `core.storage` private storage used by saved template images and generated PDFs. |
| `STATIC_URL` | Hardcoded as `static/`; no `STATIC_ROOT` or `MEDIA_ROOT` assignment was found in the inspected settings. | Django static references; certificate storage separately rejects overlap with configured public roots if present. |

#### Runtime observations (read-only)

- Runtime database engine: PostgreSQL; configured database `email_db`, host `localhost`, port `5432`. Credentials were not displayed.
- Runtime Python `3.12.10`, Django `6.0.2`, psycopg2 `2.9.11`.
- Runtime `DEBUG=True`; allowed hosts include loopback. `USE_X_FORWARDED_HOST` is false and `SECURE_PROXY_SSL_HEADER` is unset.
- Runtime tracking base URL was unset/empty. Runtime private certificate root resolved to `%LOCALAPPDATA%\email_sender\certificate_private`.
- These are observations of the current environment, not recommended production settings.
- `settings_page`, `save_settings`, and `test_email_connection` each have earlier and later definitions in `core/views.py`; Python binds the later definition, which is the database-backed implementation described above. This duplicate-definition pattern is source-confirmed and is a maintenance risk.

### 13.2 Private Storage Path Validation

`email_sender/settings.py` enforces a mandatory security check during Django boot:
- Resolves `CERTIFICATE_PRIVATE_ROOT` against `BASE_DIR`, `STATIC_ROOT`, and `MEDIA_ROOT`.
- If `CERTIFICATE_PRIVATE_ROOT` is inside or parent to the project or any public storage root, Django raises:
  `ImproperlyConfigured('CERTIFICATE_PRIVATE_ROOT must be outside the project and public storage roots.')`.

---

## 14. Local Windows Setup & Operating Guide

A clean PowerShell guide for running the application on Windows:

### 1. Open Terminal & Activate Environment
```powershell
# Navigate to the repository root
Set-Location -Path "C:\Users\Karan\Desktop\email_sender"

# Activate the existing virtual environment
.\venv\Scripts\Activate.ps1
```

### 2. Verify System Prerequisites & Configuration
```powershell
# Verify Python runtime (must be Python 3.12.x)
.\venv\Scripts\python.exe --version

# Check dependency consistency without installing or upgrading packages
.\venv\Scripts\python.exe -m pip check

# Run Django system checks
.\venv\Scripts\python.exe manage.py check

# Check PostgreSQL service status
Get-Service -Name "postgresql*"
```

### 3. Inspect Migrations Safely
```powershell
# Verify applied migration status (all core migrations must show [X])
.\venv\Scripts\python.exe manage.py showmigrations

# Inspect migration plan without modifying database
.\venv\Scripts\python.exe manage.py showmigrations --plan
```

### 4. Start the Application & Scheduler
Only start the scheduler when you intend to execute due campaigns. Starting it can send email for campaigns that become due. Keep both processes bound to the local machine and use a database/environment that is safe for interactive development.

```powershell
# Window 1: Start Web Server (bind to loopback for local development)
# Certificate Management is anonymous on loopback; non-loopback clients receive HTTP 403.
.\venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

```powershell
# Window 2: Start Background Campaign Scheduler Daemon
.\venv\Scripts\python.exe manage.py run_scheduler
```

### 5. Access Key URLs in Web Browser
- **Landing Page**: `http://127.0.0.1:8000/`
- **Dashboard**: `http://127.0.0.1:8000/dashboard/`
- **Compose Email**: `http://127.0.0.1:8000/compose/`
- **Certificate Management**: `http://127.0.0.1:8000/certificates/` — no login required from `127.0.0.1`; non-loopback requests are denied.
- **Scheduled Campaigns**: `http://127.0.0.1:8000/campaigns/scheduled/`

### 6. Executing Tests Safely
```powershell
# Django's runner creates an isolated test database. Confirm the configured DB
# target and that the DB user can create/drop that test database before running.
.\venv\Scripts\python.exe manage.py test core.tests core.test_certificate_foundation core.test_certificate_generation core.test_certificate_management
```

The historical 66-test result below predates the anonymous-access change. The current full suite ran after the change: 67 tests, 0 failures, 0 errors. Certificate tests exercise endpoints using an anonymous test client and verify the loopback boundary; they do not create staff users or authenticate.

### 7. Safe Database and Migration Inspection
```powershell
# Print only non-secret connection target fields (never print DATABASES wholesale)
.\venv\Scripts\python.exe manage.py shell -c "from django.conf import settings; d=settings.DATABASES['default']; print('ENGINE:', d['ENGINE']); print('NAME:', d['NAME']); print('HOST:', d['HOST']); print('PORT:', d['PORT'])"

# Read-only migration state and planned operations
.\venv\Scripts\python.exe manage.py showmigrations core
.\venv\Scripts\python.exe manage.py migrate --plan
```

`migrate --plan` is an inspection only. Before any separately approved migration, verify the target database, create and verify a fresh database-plus-private-storage backup, inspect the plan, and review the migration operations. Do not run `migrate` as part of routine startup.

### 8. Logs and Shutdown
- Application and scheduler output is written to their respective PowerShell consoles; configured application loggers use console handlers.
- Stop a foreground server or scheduler with `Ctrl+C` in its own console. Do not terminate an arbitrary Python process by name.

> [!CAUTION]
> **Network Binding Warning**: Never bind the development server to `0.0.0.0` or expose port 8000 to a public network. The application lacks authentication and will expose email configuration and contact databases to unauthorized access.

---

## 15. Backup, Disaster Recovery & Storage Synchronization

### 15.1 Available Backups Inventory

- **Phase 1 backup directory**: `C:\Users\Karan\Documents\email_sender_phase1_backup_20261029_1626`, outside the project. Its inventory includes source/configuration files and a `.env` file; treat the directory as sensitive and do not copy, display, or distribute its secret contents. `[Runtime-verified]`
- **PostgreSQL dump**: `configured_postgresql_database.dump` in that backup directory (20,835,046 bytes). `pg_restore --list` successfully read the custom-format archive and identified the configured database. This proves archive readability, not that a restore works. `[Runtime-verified]`
- **Restore test**: No database restore was performed; restoration is `[Not verified]`.
- **Private storage backup**: Not present in the inspected Phase 1 backup inventory. No claim is made that database and private files were captured at a consistent point.
- **PostgreSQL Utilities**: `C:\Program Files\PostgreSQL\16\bin\pg_restore.exe` is available. `[Runtime-verified]`

### 15.2 The Dual-Backup Requirement (DB + Private Files)

> [!IMPORTANT]
> **Data & Storage Tight Coupling**:
> Generating certificates creates records in PostgreSQL (`core_certificatetemplate` and `core_generatedcertificate`) whose fields point to physical file paths in `%LOCALAPPDATA%\email_sender\certificate_private\`.
>
> - **Restoring the Database alone**: Results in broken links. Endpoints streaming or downloading certificates will crash or return `HTTP 404` when the referenced physical PDF or image is missing from disk.
> - **Restoring the Storage directory alone**: Results in orphan files that are inaccessible via the UI.
>
> **Rule**: Any backup or restore procedure MUST synchronize the PostgreSQL database dump with the `%LOCALAPPDATA%\email_sender\certificate_private\` directory taken at the exact same snapshot point.

### 15.3 Database Backup & Restore Verification Procedure

#### Create a Full Database & Storage Backup
```powershell
# Confirm target values first with the safe shell command in Section 14.7.
# Use a database role authorized for the dump; let the utility prompt for credentials.
$dbUser = Read-Host "Database role"
$dbName = Read-Host "Database name"
& "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" -W -h localhost -p 5432 -U $dbUser -Fc -f "C:\Users\Karan\Documents\email_db_backup.dump" $dbName

# Separately archive the private root to a protected location, at a coordinated snapshot time.
Compress-Archive -Path "$env:LOCALAPPDATA\email_sender\certificate_private" -DestinationPath "C:\Users\Karan\Documents\certificate_private_backup.zip"
```

#### Verify Archive Integrity (`pg_restore --list`)
```powershell
# Inspect the contents of the database archive without restoring
& "C:\Program Files\PostgreSQL\16\bin\pg_restore.exe" --list "C:\Users\Karan\Documents\email_db_backup.dump"
```

An archive listing checks that PostgreSQL can parse its table of contents; it is not restoration verification. Restore testing requires a separate, disposable PostgreSQL database and explicit approval. Database and private-file backups must be coordinated because database file paths point into private storage.

---

## 16. Testing & Verification Matrix

### 16.1 Test Suite Summary

The repository contains 4 dedicated test modules within `core/`:

| Test module | Main scenarios / assertions | Test DB / external requirements | Run on 2026-10-29 | Verified result |
| :--- | :--- | :--- | :--- | :--- |
| [`core/tests.py`](file:///c:/Users/Karan/Desktop/email_sender/core/tests.py) | Campaign/email processing, analytics/open tracking, scheduler registration and cancellation. | Isolated Django test DB; no live SMTP. | **Yes** | Passed in current 67-test full run. |
| [`core/test_certificate_foundation.py`](file:///c:/Users/Karan/Desktop/email_sender/core/test_certificate_foundation.py) | Private-storage isolation, opaque filenames, deletion snapshots, migration/model foundation. | Isolated test DB and temporary private storage. | **Yes** | Passed in current 67-test full run. |
| [`core/test_certificate_management.py`](file:///c:/Users/Karan/Desktop/email_sender/core/test_certificate_management.py) | Anonymous local access, remote/forwarded-header denial, app page access, upload validation, template storage, deletion, CSRF enforcement. | Isolated test DB and temporary private storage; no staff account required. | **Yes** | Passed in current 67-test full run. |
| [`core/test_certificate_generation.py`](file:///c:/Users/Karan/Desktop/email_sender/core/test_certificate_generation.py) | Anonymous access across all certificate endpoints, loopback restrictions, PDF delivery and filenames, ZIP export, bulk delete, CSRF, email+certificate coexistence. | Isolated test DB and temporary private storage; no real SMTP or staff account. | **Yes** | Passed in current 67-test full run. |

**Historical combined run** on 2026-10-29: 66 passed, 0 failures, 0 errors in 63.8 s, before the anonymous-access changes. The current full `manage.py test --noinput` run found and passed **67 tests in 2.963 s**, with the test database created and destroyed by Django. Current `manage.py check` reported no issues. Error-level service logs in test output came from tests intentionally mocking failures and did not correspond to test failures.

---

## 17. Known Limitations & Security Deficiencies

### 1. Complete Absence of Authentication on Application Routes
- Routes such as `/dashboard/`, `/compose/`, `/contacts/`, `/settings/`, and `/sent-mails/` possess **no authentication decorators** (`@login_required`). Any client with network access to the port can send emails, delete contacts, or modify SMTP credentials. `[Verified from source]`

### 2. Certificate Management access boundary
- Certificate Management no longer requires Django login or staff membership. All 11 endpoints allow anonymous loopback access and deny non-loopback or forwarded-IP requests via `local_only`. This is not user authentication. `[Source- and test-verified, 2026-10-29]`

### 3. Plaintext SMTP Password Storage
- The `MailSettings` model stores `email_password` as a plaintext `models.CharField(max_length=255)`. Any database breach directly exposes outbound SMTP credentials. `[Verified from source]`

### 4. Recipient Import Format Asymmetry
- The primary contact import route (`/upload/` -> `views.upload_excel`) calls `parse_recipient_upload` with `allow_csv=False`; its UI accepts Excel extensions. Certificate-generation name import separately supports CSV and Excel. `[Verified from source]`

### 5. Font Dependency
- The renderer in `views.generate_certificate` has a hardcoded path for Windows font: `"C:/Windows/Fonts/arialbd.ttf"`. When deployed to a Linux server, it will fail to find this file and fallback to PIL's low-resolution `load_default()`, affecting text appearance. `[Verified from source]`

### 6. Browser ZIP Download Verification Status
- ZIP archive creation, selected-ID checks, headers (`Content-Type: application/zip`, `Content-Disposition`), duplicate naming, and configured size limits have test coverage and were previously reported as passing; tests were not rerun here.
- The form has `data-turbo="false"`. The effect of that setting is source-confirmed; whether the actual browser saves the file is `[Not verified]`.

### 7. Live schema and migration-recorder discrepancy
- All current `core` migration files through `0007` are marked applied, the migration plan is empty, and the certificate tables exist in the inspected database.
- The live migration recorder contains an additional core entry named `0004_emaillog_opened_emaillog_opened_at_and_more`, absent from current migration files. Its origin/effect is not established.
- This audit made only read-only database queries; no migration or restore was attempted.

### 8. Private storage and operating-system boundary
- The configured private root is outside the project at `%LOCALAPPDATA%\email_sender\certificate_private`. Read-only ACL inspection found protected inheritance and explicit access for the current Windows user, SYSTEM, and Administrators at that root; parent-directory ACLs are broader. The application does not itself configure Windows ACLs, so deployments must protect the private root and backups operationally.

### 9. Application-wide access boundary
- Application pages, including `/dashboard/`, `/compose/`, `/contacts/`, `/settings/`, `/sent-mails/`, and `/certificates/`, do not require login. Certificate Management still rejects non-loopback clients and requests carrying forwarded-IP headers. Django admin at `/admin/` retains its built-in authentication and permissions.
- Because most legacy application routes are unauthenticated, an external network exposure can allow email sending, contact changes, campaign operations, and settings changes. Keep the application bound to loopback and do not expose it publicly.

---

## 18. Developer Troubleshooting & Diagnostic Guide

### 18.1 Common Symptoms, Root Causes & Fixes

| Symptom | Likely cause / evidence | Safe diagnostic | Recommended next action |
| :--- | :--- | :--- | :--- |
| **HTTP 403 on `/certificates/`** | `REMOTE_ADDR` is not loopback, or a forwarded-IP header is present. | Inspect the local access path/proxy configuration and request peer address without trusting forwarded values. | Access through `http://127.0.0.1:8000/`; do not weaken the boundary to expose certificate records remotely. |
| **Certificate action is not available from another device** | Certificate endpoints deliberately retain a loopback-only boundary while requiring no login locally. | Confirm the browser is local and no proxy is inserting forwarded-IP headers. | Use the application on the host machine. No network-wide access policy was added. |
| **Certificate tests fail with unexpected 403** | Test client may be supplying a non-loopback `REMOTE_ADDR` or forwarded-IP header. | Inspect the test request's `REMOTE_ADDR` and `HTTP_FORWARDED`, `HTTP_X_FORWARDED_FOR`, `HTTP_X_REAL_IP` values. | Use the normal local test client for anonymous-success cases and assert remote denial separately. |
| **Certificate preview/render failure** | Invalid/corrupt image, missing private file, unsupported format, or invalid rendering settings. | Check server console logs; inspect source validation/error message; verify storage file existence without exposing contents. | Correct input or restore the matching private file from a verified backup. No browser preview was run in this audit. |
| **ZIP response succeeds but browser does not save** | Browser/Turbo handling or download policy is possible; actual browser behavior is not verified. | Inspect the bulk form's `data-turbo="false"`, network response status/headers, and browser download settings. | Manually verify in a local browser; do not assume endpoint tests prove a saved file. |
| **Scheduled campaigns remain scheduled** | Scheduler process may not be running, or job reconciliation/DB state may need inspection. | Check the dedicated scheduler console and scheduled-campaign status; do not trigger a due job. | Start/monitor the scheduler only when you intend to allow due campaigns to send. |
| **Recipient import validation error** | Unsupported contact-import CSV or missing/renamed required columns. | Compare headers against `COLUMN_MAP`; contact import uses Excel, while certificate names support CSV/Excel. | Use the supported Excel format and verified required headers; do not import test data into the working database. |
| **SMTP test connection fails** | SMTP host/port/TLS or credentials may be invalid; endpoint opens a live SMTP connection. | Review the sanitized error and configured non-secret connection settings. | Only use the test action intentionally with an authorized SMTP account; this audit did not connect to SMTP. |
| **Certificate table missing in a different database** | The application may be connected to another database, or the expected migration may not be recorded/applied. | Print only `ENGINE`, `NAME`, `HOST`, `PORT`; use `showmigrations core` and `migrate --plan`. | Verify target, make a fresh database-plus-private-storage backup, review the plan, and request approval before migration. The inspected live database currently has both certificate tables. |
| **Private file missing** | Database record references a path absent from private storage, or DB/files were backed up at different times. | Compare the FileField-relative path with the configured storage root and check existence read-only. | Restore from a coordinated verified backup; do not delete records/files as an initial diagnostic. |

---

## 19. Final Verification & Evidence Log

### 19.1 Task Execution Compliance Summary

- **Documentation path**: `C:\Users\Karan\Desktop\email_sender\PROJECT_DOCUMENTATION.md`.
- **Branch / commit**: `main`, `13456f95cf9d4f07a3ab9e2e79c074c93e8246b4` (base); working tree contains uncommitted certificate management implementation.
- **Pending working-tree changes preserved**: Existing modified files (`README.md`, `core/models.py`, `core/templates/base.html`, `core/urls.py`, `core/views.py`, `email_sender/settings.py`) and previously untracked certificate implementation files remain present. This task changed only `core/certificate_views.py`, `core/test_certificate_management.py`, `core/test_certificate_generation.py`, and `PROJECT_DOCUMENTATION.md`; no unrelated business logic or configuration was changed.
- **No destructive operations**: No migrations were run against the development database. No git reset, checkout, clean, or commit was performed. No files were deleted or overwritten outside this document.
- **Automated test verification (2026-10-29)**: Current full suite passed — **67 tests, 0 failures, 0 errors**. `manage.py check` returned 0 issues. An earlier pre-change run had 66 passing tests.
- **Migration state**: `showmigrations core` shows `0001`–`0007` applied `[X]`. Migration `0007_certificate_management.py` matches `CertificateTemplate` and `GeneratedCertificate` model definitions field-for-field.
- **Access-control implementation verified**: All 11 certificate endpoints allow anonymous loopback access; tests verify non-loopback and forwarded-IP requests are denied. No login or staff check is applied to core application routes. Django admin at `/admin/` retains built-in authentication and permissions. CSRF remains enabled on unsafe POST requests.
- **Private storage verified**: `CertificatePrivateFileSystemStorage.url()` raises `ValueError`; `CERTIFICATE_PRIVATE_ROOT` located outside `BASE_DIR` and checked at startup; UUID4 filenames used; private HTTP response headers set on all file-serving endpoints.
- **Backup**: Phase 1 backup directory and PostgreSQL dump were found; no restore was performed.
- **Final diff validation**: `git diff --check` completed without whitespace errors.
- **Credential protection**: No `.env` values, SMTP credentials, tokens, or recipient records were copied into this document.

---
*End of Documentation — MailSender Technical Audit & Reference Manual*
