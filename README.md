# Cafe Website & Reservation System

A Django 5.2 web application and REST API for running a cafe's public website, table reservation flow, contact inbox, and staff management dashboard.

## Stack

- **Backend:** Python 3.13, Django 5.2.20, Django REST Framework 3.18.3, `django-filter` 26.2
- **Database:** SQLite for local development (`db.sqlite3`, 20s busy timeout), PostgreSQL via `DATABASE_URL` (`dj-database-url` 3.2.0 + `psycopg[binary]` 3.3.11) in production
- **Static & Media:** WhiteNoise 6.12.0 (`CompressedManifestStaticFilesStorage` when `DEBUG=False`), Pillow 13.0.0 for image uploads
- **Server:** Gunicorn 27.0.1 (`Procfile`)
- **Frontend:** Django templates, Bootstrap 5.3.3 (SRI-pinned), custom warm coffee-house theme (`static/css/site.css`), progressive-enhancement reservation JS (`static/js/reservation.js`)
- **Configuration & Email:** `python-dotenv` 1.2.4, Django email framework (console backend by default in dev, SMTP via environment variables in production)

## Features

### Customer Website
- **Home, About, Offers & Announcements:** Live database-backed featured menu items, active offers (date-windowed), and active announcements (publish/expiry-windowed with publish date display).
- **Menu (`/menu/`):** Category filter tabs, keyword search (`q`), pagination (12 per page), featured badges, ₹ price formatting, and automatic hiding of unavailable items/inactive categories.
- **Table Reservations (`/reservation/`):**
  - Live availability lookup via `/api/reservations/availability/` (`static/js/reservation.js`).
  - Post/Redirect/Get (PRG) submission flow with session-backed confirmation summary.
  - Double-submit idempotency protection via hidden 32-hex `idempotency_key` (`Idempotency-Key` header or request body on the API).
  - Canonical E.164 phone normalization (`+91` default for local Indian numbers).
- **Booking Status & Self-Cancellation (`/booking-status/`, `/booking-status/cancel/`):** Lookup by booking reference + phone number, and self-cancellation up to the configured `cancellation_cutoff_hours` (default `2` hours) before booking start.
- **Contact Form (`/contact/`):** Persists inquiries in `core.ContactInquiry` and sends owner email notifications after commit.
- **Custom Error Pages:** Branded `404.html` and standalone `500.html` (no template inheritance).

### Owner & Staff Dashboard (`/dashboard/`)
- Staff-only access (`is_authenticated`, `is_active`, `is_staff`) with throttled login (`/dashboard/login/`).
- KPI overview including pending/confirmed reservations, menu items, active offers, and open inquiries.
- Full CRUD for **Categories** (with protected-delete handling when menu items exist), **Menu Items** (search, category filter, thumbnails, featured badge), **Offers**, **Announcements**, and **Cafe Tables**.
- **Reservations Management:** Search (`q` across reference, name, email, phone), status/date filters, pagination (20 per page), full booking details (end time, email, special requests), filter/page-preserving status updates, and formula-safe **CSV export** (`/dashboard/reservations/export/`).
- **Contact Inquiries Inbox (`/dashboard/inquiries/`):** Open/resolved filter, pagination, toggle resolved state, and delete.
- **Cafe Settings (`/dashboard/settings/`):** Singleton settings with logo preview, opening/closing hours, reservation duration, `cancellation_cutoff_hours`, allowlisted HTTPS map embed URL, and last-updated timestamp.

### Email Notifications
- Sent via `transaction.on_commit()` so emails never fire for rolled-back transactions.
- Reservation events: customer notified on `created`, `confirmed`, `rejected`, `cancelled`, `completed`; owner notified on `created` and `cancelled`.
- Contact inquiries: owner notified using `CAFE_NOTIFICATION_EMAIL` (falling back to `CafeSettings.email`).

### REST API
- Public read-only endpoints for cafe settings, categories, menu items (incl. featured), active offers, and active announcements.
- Public reservation availability (`GET /api/reservations/availability/`), creation (`POST /api/reservations/`), and cancellation (`POST /api/reservations/cancel/`).
- Staff-only CRUD endpoints under `/api/admin/cafe/`, `/api/menu/admin/...`, `/api/offers/admin/...`, `/api/announcements/admin/...`, and `/api/reservations/admin/...` with `django-filter`, search, ordering, and pagination.

## Quick Start (Local Development)

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. Configure environment variables (ensure DJANGO_DEBUG=True for local dev)
Copy-Item .env.example .env
# Edit .env and set a unique DJANGO_SECRET_KEY

# 4. Run database migrations
python manage.py migrate

# 5. Optional: load sample cafe data (idempotent)
python manage.py seed_demo

# 6. Create an admin/staff user
python manage.py createsuperuser

# 7. Run the development server
python manage.py runserver
```

- Customer site: `http://127.0.0.1:8000/`
- Staff dashboard: `http://127.0.0.1:8000/dashboard/`
- Django admin: `http://127.0.0.1:8000/admin/`
- API health check: `http://127.0.0.1:8000/api/health/`

## Running Tests & Checks

```powershell
.\.venv\Scripts\python.exe manage.py test -v 2
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

## Documentation Index

- [SETUP_GUIDE.md](SETUP_GUIDE.md) — Environment setup, migrations, seeding, tests
- [API_DOCUMENTATION.md](API_DOCUMENTATION.md) — Public & staff REST API reference
- [DATABASE_DOCUMENTATION.md](DATABASE_DOCUMENTATION.md) — Models, constraints, phone format, SQLite vs PostgreSQL locking
- [ADMIN_GUIDE.md](ADMIN_GUIDE.md) — Staff dashboard operations guide
- [SECURITY.md](SECURITY.md) — Throttling, headers, map allowlist, SRI, CSV safety, concurrency notes
- [DEPLOYMENT.md](DEPLOYMENT.md) — Production env vars, PostgreSQL, Gunicorn, WhiteNoise, staging checklist
- [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) — Milestone history, verified status, and pending live checks
