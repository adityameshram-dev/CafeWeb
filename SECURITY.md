# Security Documentation

This document summarizes the security controls currently implemented in code and the operational caveats to address before production launch.

## Authentication & Authorization
- Staff dashboard routes use `@staff_only`, requiring `is_authenticated`, `is_active`, and `is_staff`.
- Authenticated non-staff users are denied access and redirected to login with an error message.
- All admin/staff API endpoints enforce DRF `IsAdminUser`.
- `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, `CSRF_COOKIE_SAMESITE = "Lax"`.
- CSRF protection is enabled globally via `CsrfViewMiddleware`.

## Rate Limiting & Throttling
- **DRF API:**
  - Global `AnonRateThrottle`: `anon` = `120/hour`
  - `POST /api/reservations/`: `ScopedRateThrottle` (`reservation_create`) = `10/hour`
  - `POST /api/reservations/cancel/`: `ScopedRateThrottle` (`booking_cancel`) = `15/hour`
  - `REST_FRAMEWORK["NUM_PROXIES"]` defaults to **`0`** (`DJANGO_NUM_PROXIES`), ignoring untrusted `X-Forwarded-For` headers so clients cannot spoof IPs to bypass throttles.
- **HTML POST Views (`core/throttling.py` `rate_limit_post`):**
  - `/contact/`: `10` per `3600s`
  - `/reservation/`: `10` per `3600s`
  - `/booking-status/`: `30` per `3600s`
  - `/booking-status/cancel/`: `15` per `3600s`
  - `/dashboard/login/`: `10` per `900s` (15 minutes)
  - Reads `REMOTE_ADDR` intentionally rather than trusting raw `X-Forwarded-For` headers.
- **Production Cache Caveat:** Django defaults to per-process `LocMemCache`. In multi-worker Gunicorn deployments (e.g., `--workers 3`), each worker tracks limits independently unless you configure a shared `CACHES` backend such as Redis.

## Transport Security & Headers
- `DJANGO_SECRET_KEY` is mandatory (missing key raises `ImproperlyConfigured`).
- When `DEBUG=False` (the code default):
  - `SESSION_COOKIE_SECURE = True` and `CSRF_COOKIE_SECURE = True` (override with `DJANGO_COOKIE_SECURE`)
  - `SECURE_SSL_REDIRECT = True` (override with `DJANGO_SECURE_SSL_REDIRECT`)
  - `SECURE_HSTS_SECONDS = 31536000` (override with `DJANGO_SECURE_HSTS_SECONDS`)
  - `SECURE_HSTS_INCLUDE_SUBDOMAINS = True` (override with `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS`)
- `SECURE_CONTENT_TYPE_NOSNIFF = True`
- `SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"`
- `XFrameOptionsMiddleware` is enabled.
- `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` is **opt-in** via `DJANGO_TRUST_PROXY_SSL_HEADER=True` so spoofed headers are ignored unless running behind a trusted reverse proxy that overwrites the header.
- **`SECURE_HSTS_PRELOAD = False` (Rationale):** Intentionally left `False` by default because browser HSTS preloading is difficult and slow to undo across subdomains. As a result, `manage.py check --deploy` reports `security.W021` — this warning is **not suppressed** (`SILENCED_SYSTEM_CHECKS` is unset). Enable `DJANGO_SECURE_HSTS_PRELOAD=True` only once HTTPS is permanently confirmed across the apex domain and all subdomains.

## Map Embed Allowlist & Iframe Hardening
`core/validators.py` validates `CafeSettings.map_embed_url` on save **and** re-checks via `cafe.safe_map_embed_url` before rendering on `/contact/`:
- HTTPS scheme only; rejects whitespace, control characters, backslashes, credentials (`user:pass@`), non-443 ports, double-encoded/path-traversal sequences (`..`, `//`, `\`).
- Strict hostname allowlist (`ALLOWED_MAP_EMBED_HOSTS`):
  - `www.google.com` (`/maps/embed` or `/maps/embed/...`)
  - `maps.google.com` (`/maps?output=embed`, `/maps/d/embed`, `/maps/embed`)
  - `www.openstreetmap.org` (`/export/embed.html`)
- Rendered `<iframe>` attributes: `sandbox="allow-scripts allow-same-origin"`, `loading="lazy"`, `referrerpolicy="strict-origin-when-cross-origin"`, `allow="fullscreen"`, `title="Cafe location map"`.

## Template & Frontend Hardening
- **No `|safe` filter** is used anywhere in `templates/`.
- **Bootstrap 5.3.3 CDN assets** include `integrity="sha384-..."` Subresource Integrity (SRI) hashes and `crossorigin="anonymous"` in `templates/base.html`, `templates/dashboard/base.html`, and `templates/dashboard/login.html`.
- **External `target="_blank"` links** carry `rel="noopener noreferrer"`.
- **Error Alert Mapping:** `MESSAGE_TAGS = {message_constants.ERROR: "danger"}` ensures Django error messages render as Bootstrap `alert-danger` alerts instead of unstyled `alert-error`.

## Input Validation & Output Safety
- **Phone Normalization:** Canonical E.164 normalization (`core.validators.normalize_phone`) validates ASCII digits and length (10–15 digits with `+`, or local Indian formats defaulting to `+91`).
- **Image Uploads:** Restricted to `jpg`, `jpeg`, `png`, `webp` and ≤ 5 MB (`validate_image_size`).
- **CSV Injection Neutralization:** `dashboard_reservations_export` passes every cell through `_csv_safe()`, neutralizing values that could be interpreted as spreadsheet formulas (`=`, `+`, `-`, `@`, etc.).
- **Database Check Constraints:** Enforced at DB level on `CafeSettings`, `MenuItem`, `Offer`, `Announcement`, and `Reservation` in addition to model/form/serializer validation.

## Concurrency Security
- SQLite uses `BEGIN IMMEDIATE` (with retries and HTTP `503` on prolonged lock contention) because SQLite silently ignores `select_for_update()`.
- PostgreSQL uses `select_for_update().order_by("id")` on `CafeTable` rows inside `transaction.atomic()` to prevent double-booking race conditions and deadlocks. Live PostgreSQL concurrency testing is still pending staging verification.
- Logging outputs structured messages to stdout/stderr without logging passwords, `SECRET_KEY`, or email credentials.
