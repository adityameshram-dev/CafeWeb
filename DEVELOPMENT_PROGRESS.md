# Development Progress

Branch: `feat/cafeweb-completion`

## Verified Milestones (M0–M8)

| Milestone | Summary | Status |
| --- | --- | --- |
| **M0** | Idempotent `seed_demo` management command (safe for existing duplicate offers/announcements, preserves custom `CafeSettings`) and `.env.example` documentation | Completed & verified |
| **M1** | Defensive query-param handling (invalid categories/dates), hide unavailable menu items, `MESSAGE_TAGS` `ERROR -> danger` alert mapping, staff redirect alerts, filter-preserving reservation status POST | Completed & verified |
| **M2** | Reservation domain service layer (`reservations/services.py`), SQLite `BEGIN IMMEDIATE` + retry / PostgreSQL `select_for_update()` locking, canonical E.164 (`+91`) phone normalization, `idempotency_key` (`Idempotency-Key` header/body) | Completed & verified |
| **M3** | Staff dashboard Categories CRUD (protected delete), Menu search/filter/thumbnails/featured badges, Reservations search/pagination/detail/filter+page-preserving updates/formula-safe CSV export, Settings cutoff/logo preview/updated timestamp, 64-bit int guards | Completed & verified |
| **M4a** | Live availability JS (`static/js/reservation.js`), PRG booking flow with session confirmation + idempotency, 2h self-cancellation (`/booking-status/cancel/`, `/api/reservations/cancel/`), `core.ContactInquiry` form & dashboard inbox | Completed & verified |
| **M4b** | After-commit (`transaction.on_commit`) non-duplicate email notifications for reservation lifecycle events and contact inquiries (`reservations/notifications.py`) | Completed & verified |
| **M5** | `django-filter` query backends, DRF serializer validation (`PUT`/`PATCH /api/admin/cafe/`, offer/announcement/reservation constraints), and database `CheckConstraint`s | Completed & verified |
| **M6** | API (`ScopedRateThrottle`) & HTML (`rate_limit_post`) throttling with `NUM_PROXIES=0` / `REMOTE_ADDR`, strict HTTPS `ALLOWED_MAP_EMBED_HOSTS` allowlist + sandboxed iframe, production HTTPS/cookie/HSTS defaults, Bootstrap SRI hashes, `rel="noopener noreferrer"` | Completed & verified |
| **M7a** | Warm coffee-house theme (`static/css/site.css`), responsive templates, `BootstrapFormMixin` styling across all 8 forms, menu search/pagination, custom `404.html` & standalone `500.html`, open inquiries KPI, no `|safe` filters | Completed & verified |
| **M8** | PostgreSQL via `DATABASE_URL` (`dj-database-url` + `psycopg[binary]`), Gunicorn (`Procfile`), WhiteNoise (`CompressedManifestStaticFilesStorage` when `DEBUG=False`), structured console `LOGGING`, pinned `requirements.txt`, full documentation refresh | Completed & verified |

## Automated Verification Results

- **Full test suite:** `.\.venv\Scripts\python.exe manage.py test -v 2` — **138 tests passed** in `35.292s` (`OK`)
- **System check:** `.\.venv\Scripts\python.exe manage.py check` — `System check identified no issues (0 silenced).`
- **Migrations check:** `.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run` — `No changes detected`
- **WhiteNoise static collection (`DJANGO_DEBUG=False`):** `collectstatic --noinput --clear` — `157 static files copied to 'D:\Bittu\Project\cafeweb\staticfiles', 453 post-processed.`
- **Deployment check (`DJANGO_DEBUG=False`, realistic prod env):** `check --deploy` — 1 expected unsuppressed warning: `security.W021` (`SECURE_HSTS_PRELOAD=False` intentionally until all subdomains are permanently HTTPS; `SILENCED_SYSTEM_CHECKS` is unset).

## Files & Structure

- Django apps: `core`, `accounts` (no custom models), `menu`, `offers`, `announcements`, `reservations`
- Settings & deployment: `config/settings.py`, `Procfile`, `requirements.txt`, `.env.example`
- Templates & static assets: `templates/customer/`, `templates/dashboard/`, `templates/404.html`, `templates/500.html`, `static/css/site.css`, `static/js/reservation.js`
- Documentation: `README.md`, `SETUP_GUIDE.md`, `API_DOCUMENTATION.md`, `DATABASE_DOCUMENTATION.md`, `ADMIN_GUIDE.md`, `SECURITY.md`, `DEPLOYMENT.md`, `DEVELOPMENT_PROGRESS.md`

## Pending Staging / Production Verification (Honest Status)

Not yet performed in this local environment:
- **Live Chrome browser audit** (visual/responsive/interactive check deferred until remote debugging is enabled).
- **Live PostgreSQL server testing**, including concurrent reservation double-booking under `select_for_update()`.
- **Live SMTP email delivery** against a real mail provider.
- **Actual production hosting deployment** (Gunicorn behind HTTPS reverse proxy, Redis shared `CACHES` for multi-worker throttling, persistent/object media storage).
