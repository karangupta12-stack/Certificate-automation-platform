# MailForge UI Guide (source of truth)

Product: MailForge — Django app to send bulk email and auto-generate certificates (PDF).
Stack: Django templates (DTL), Hotwired Turbo Drive, Quill.js (compose), Chart.js (analytics), WhiteNoise. No SPA framework. Keep it that way.

## Look and feel
Professional, technical, calm. Think Linear / Vercel dashboard / Stripe: light surfaces, hairline borders, dense but readable tables, one accent colour.
Never use: gradients, glassmorphism, glow, big shadows, neon, emoji, decorative illustrations, animated counters, scroll-reveal animations, hover-lift cards, ALL-CAPS labels, arrows appended to button text, fake testimonials or fake statistics.
Motion (required, subtle, purposeful): durations 120ms (hover/press), 180ms (modal, dropdown), 260ms (page enter). Easing cubic-bezier(.2,.7,.2,1). Animate only opacity and transform (and colour/border for hover). Required: button hover/press, input focus ring, row hover, nav hover, one page-enter fade on .content, progress bars grow on load, modal fade+scale (bottom-sheet slide on mobile), tab underline slides, toast slides in, "Sending" pill pulses, loading spinner on submit buttons, skeleton shimmer while previews load, smooth light/dark switch. Forbidden: bounce, parallax, looping decoration, animated counters, scroll-reveal. Respect prefers-reduced-motion.

## Tokens (define once in static CSS file app.css; use ONLY these, never hard-code colours)
:root{
  --bg:#FFFFFF; --bg-rgb:255,255,255; --sidebar:#FAFAFA; --surface:#FFFFFF; --hover:#F4F4F5;
  --border:#E7E7EA; --border-soft:#F0F0F2;
  --text:#18181B; --text-2:#52525B; --text-3:#8E8E98;
  --brand:#2F5BEA; --brand-hover:#244BCB; --brand-wash:#EEF2FE; --brand-text:#1F44B8;
  --ok:#16915F; --ok-wash:#E8F6EF; --ok-text:#0F7049;
  --err:#D92D3A; --err-wash:#FDECEE; --err-text:#B4232F;
  --warn:#B77200; --warn-wash:#FBF2DC; --warn-text:#8A5600;
  --sched:#6D4AE0; --sched-wash:#F0EDFD; --sched-text:#5535BD;
  --r-sm:6px; --r-md:8px; --r-lg:12px;
  --shadow-pop:0 6px 24px rgba(24,24,27,.10);
}
Dark theme: same variable names, values below. Apply under :root[data-theme="dark"] AND under @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {...} }
  --bg:#111113; --bg-rgb:17,17,19; --sidebar:#161618; --surface:#17171A; --hover:#202024;
  --border:#2A2A2F; --border-soft:#222226;
  --text:#F4F4F5; --text-2:#A8A8B3; --text-3:#6F6F7A;
  --brand:#6B8CFF; --brand-hover:#869FFF; --brand-wash:#1B2342; --brand-text:#A9BDFF;
  --ok:#34C48A; --ok-wash:#12281F; --ok-text:#5FD8A8;
  --err:#F0646E; --err-wash:#2C1619; --err-text:#F59AA1;
  --warn:#E0A33A; --warn-wash:#2B2210; --warn-text:#EBC070;
  --sched:#9B83F5; --sched-wash:#221C3D; --sched-text:#BBA9FA;
  --shadow-pop:0 6px 24px rgba(0,0,0,.5);
Primary button text colour: #fff in light, #0B1230 in dark.
Theme toggle in sidebar footer; default = system preference; save choice in localStorage inside try/catch. Set data-theme on <html> in a tiny inline script in <head> to avoid a flash.

## Type
Inter (400, 450, 500, 600) for all UI. JetBrains Mono ONLY for emails, IDs, timestamps, names textarea. Load from Google Fonts with display=swap.
Body 14px/1.5. Tables 13px. Helper 12–12.5px. Top-bar page title 15px/600. Labels sentence case, 12.5px/500.
Numbers in tables and stats: font-variant-numeric: tabular-nums. Stat value 26px/600, letter-spacing -0.02em.

## Colour use
Brand blue = primary buttons, links, focus ring, selected switch. Nothing else.
Status only: green = sent/delivered, red = failed, amber = partial, violet = scheduled. Status is always a pill (dot + text), never colour alone.

## Components (build once in app.css, reuse everywhere)
.btn (default, .btn-primary, .btn-quiet, .btn-sm, .danger) — 13px/500, padding 7px 12px, radius 6px, 1px border.
.pill (.p-ok .p-err .p-warn .p-sched) — 12px/500, radius 99px, 6px dot.
Inputs/select/textarea — 1px border, radius 6px, padding 7px 10px, focus: 2px brand outline.
.panel — 1px border, radius 12px, no shadow. .panel-h header 13.5px/600.
.stats — one bordered strip split into cells with 1px dividers (not separate cards).
Tables: th and td are text-align:left; numeric columns right-aligned; dates and times never wrap (white-space:nowrap); long text is clipped with ellipsis and a title attribute; the recipient count is its own muted line under the subject ("1 recipient", "28 recipients" — correct plural).
Danger actions in table rows are quiet text buttons (red text, red wash on hover). Never solid red fills. Bootstrap's btn-danger must not be used.
Every search box has a clear (x) button that appears when there is text.    
.tabs — underline style. .seg — segmented control. .switch — 32x18 toggle.
.modal — centred, max-width 460 (wide 600), radius 12, backdrop rgba(0,0,0,.4), closes on Esc and backdrop click.
Empty states: one line saying what to do next + one button.
Errors: say what went wrong and how to fix it. Buttons say what they do ("Send to 408 people", "Save settings").


## Layout and RESPONSIVE rules (mandatory on every page)
Breakpoints: >=1024 desktop, 768–1023 tablet, <768 mobile. Design mobile-first CSS (min-width media queries).
Shell: desktop = 232px light sidebar + sticky top bar. Below 1024px the sidebar becomes an off-canvas drawer opened by a menu button in the top bar (focus trap, Esc closes, backdrop closes, body scroll locked while open).
Content max-width 1120px, padding 32px desktop / 20px tablet / 16px mobile.
Two-column layouts (e.g. form + side panel) stack to one column below 1024px; side panel goes BELOW the main form.
Stat strip: 4 columns desktop, 2x2 on tablet/mobile.
Tables: keep as tables on desktop/tablet (inside .wrap with horizontal scroll). On mobile (<640px) the key list tables (Contacts, Sent, Scheduled, Certificate library) become stacked rows: each row = a block with the main text on top, secondary info below, status pill and actions on the last line. Use CSS (display:block on tr/td with data-label) — no duplicated markup.
Top bar: title left, primary action right. On mobile the secondary actions move into a "..." menu or are hidden; the primary action stays visible. Long primary actions become sticky at the bottom of the screen on mobile (Compose: "Send to N people").
Forms: on mobile every input is full width, font-size 16px (prevents iOS zoom), min touch target 44x44px for buttons, checkboxes, switch, nav items.
Modals: on mobile they become full-width bottom sheets (slide up, max-height 90vh, internal scroll).
Charts: width 100%, redrawn on resize; legends wrap.
Test widths: 360, 390, 768, 1024, 1440. No horizontal page scroll at any width. No text smaller than 12px.

## Accessibility
Visible focus ring everywhere. Every input has a <label>. Buttons are <button>, links are <a>. Contrast AA in both themes. Icon-only buttons have aria-label. Keyboard: tab order follows visual order, modals trap focus.

## Hard rules — do not break the app
1. UI only: templates, CSS, front-end JS. Do NOT change models, migrations, urls.py, views, services, scheduler, settings (except static config if truly needed).
2. Keep every name= attribute, id, data-* attribute, form= attribute, CSRF token, form action and method exactly as is.
3. Before editing a template, list all ids/classes its JS or the tests reference, and keep them. Known ones: #subjectInput, #editor-container, #cert_x, #cert_y, #cert_font, #cert_color, #previewModal, #previewImage, #countBadge, #contactSearch, #clearSearch, #addContactModal, #failureModal, .auto-refresh, #certificateSelectAll, .certificate-select, #certificateBulkForm, data-confirm-delete, #certificateGenerationPreview, window.updateCount, window.generatePreview, window.showFailures.
4. Keep Turbo working: anything with data-turbo="false" keeps it. Page JS must run on turbo:load, not only DOMContentLoaded, and must not double-bind listeners.
5. Keep Quill.js (Compose) and Chart.js (Analytics) working.
6. Destructive actions (delete contact, campaign, all contacts, certificates) must ask confirmation. Do not change their HTTP method or URL.
7. Remove Bootstrap CSS and Bootstrap Icons only in Phase P1 and only after every modal is rewritten or verified. If a modal needs Bootstrap JS, keep only the JS bundle.
8. Use inline SVG for icons (1.8px stroke, 16px). No icon fonts.
9. No new Python or JS dependencies.
10. After every phase run: python manage.py check && python manage.py test (all must pass).

## Output rule for the AI
Do not explain at length. Edit the files, then reply with: files changed, what you changed (max 10 lines), anything you could not do. Do not touch files outside the phase's list.