# Setup Guide

This guide covers setting up the cafe web application locally using Windows PowerShell (adjust activation paths to `source .venv/bin/activate` on macOS/Linux).

## Prerequisites

- Python 3.13 (tested with 3.13 in `.venv`)
- Git
- Optional for production parity: PostgreSQL 15+ (local development defaults to SQLite)

## 1. Create Virtual Environment & Install Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Installed runtime packages include Django 5.2.20, Django REST Framework 3.18.3, `django-filter` 26.2, Pillow 13.0.0, `python-dotenv` 1.2.4, `dj-database-url` 3.2.0, `psycopg[binary]` 3.3.11, Gunicorn 27.0.1, and WhiteNoise 6.12.0.

## 2. Configure `.env`

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

Generate a random secret key:

```powershell
.\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Recommended local development values in `.env`:

```ini
DJANGO_SECRET_KEY=<paste-generated-key>
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
DJANGO_CSRF_TRUSTED_ORIGINS=

DJANGO_COOKIE_SECURE=False
DJANGO_SECURE_SSL_REDIRECT=False
DJANGO_SECURE_HSTS_SECONDS=0
DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS=False
DJANGO_SECURE_HSTS_PRELOAD=False

# Leave blank to use local db.sqlite3 (with 20s SQLite timeout)
DATABASE_URL=

# Prints emails to the console in development
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
EMAIL_HOST=
EMAIL_PORT=587
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=no-reply@cafe.local
CAFE_NOTIFICATION_EMAIL=
```

> **Important:** `config/settings.py` raises `ImproperlyConfigured` if `DJANGO_SECRET_KEY` is missing. Set `DJANGO_DEBUG=True` explicitly for local development because the default in code is `False` (which activates HTTPS redirects, secure cookies, HSTS, and WhiteNoise manifest storage).

## 3. Apply Migrations

```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

To verify no model changes lack migrations:

```powershell
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

## 4. Seed Demo Data (Optional)

```powershell
.\.venv\Scripts\python.exe manage.py seed_demo
```

`seed_demo` is **idempotent**: running it multiple times does not duplicate records and preserves any customized `CafeSettings` already saved. It populates:
- Default `CafeSettings` (name, description, address, phone, email, 90-minute reservation duration)
- 4 categories and 10 available menu items (including featured items)
- 2 active offers (percentage and fixed)
- 2 active announcements
- 6 active tables (`T1`–`T6`)

## 5. Create a Staff / Superuser Account

```powershell
.\.venv\Scripts\python.exe manage.py createsuperuser
```

## 6. Run the Development Server

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Useful URLs:
- Customer site: `http://127.0.0.1:8000/`
- Reservation page: `http://127.0.0.1:8000/reservation/`
- Booking status & cancel: `http://127.0.0.1:8000/booking-status/`
- Contact form: `http://127.0.0.1:8000/contact/`
- Owner dashboard: `http://127.0.0.1:8000/dashboard/`
- Django admin: `http://127.0.0.1:8000/admin/`
- Health check API: `http://127.0.0.1:8000/api/health/`

## 7. Run Tests & System Checks

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test -v 2
```

To test WhiteNoise manifest collection locally without altering your dev server:

```powershell
$env:DJANGO_DEBUG='False'
.\.venv\Scripts\python.exe manage.py collectstatic --noinput --clear
Remove-Item Env:DJANGO_DEBUG
```

`staticfiles/` is git-ignored. Do not commit `.env`, `db.sqlite3`, `media/`, or `staticfiles/`.
