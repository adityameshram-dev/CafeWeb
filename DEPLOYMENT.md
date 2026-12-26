# Deployment Guide

This application is configured for production deployment with **PostgreSQL**, **Gunicorn**, **WhiteNoise**, and structured console logging.

## Environment Variables

All environment variables mirror `.env.example` plus optional reverse-proxy settings supported by `config/settings.py`:

| Variable | Required in Prod | Default | Description |
| --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | **Yes** | *(none — raises error)* | Cryptographically random secret key |
| `DJANGO_DEBUG` | **Yes** | `False` | Keep `False` in production |
| `DJANGO_ALLOWED_HOSTS` | **Yes** | `127.0.0.1,localhost` | Comma-separated allowed hostnames (e.g. `cafe.example.com`) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | **Yes (HTTPS)** | `""` | Comma-separated full origins (e.g. `https://cafe.example.com`) |
| `DATABASE_URL` | **Yes (prod DB)** | `""` (SQLite) | PostgreSQL URL parsed by `dj-database-url` (`conn_max_age=600`, `conn_health_checks=True`) |
| `DJANGO_COOKIE_SECURE` | Recommended | `not DEBUG` | Sets `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` |
| `DJANGO_SECURE_SSL_REDIRECT` | Recommended | `not DEBUG` | Redirects HTTP to HTTPS |
| `DJANGO_SECURE_HSTS_SECONDS` | Recommended | `31536000` when prod | HSTS max-age in seconds (non-negative int) |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | Recommended | `not DEBUG` | Adds `includeSubDomains` to HSTS |
| `DJANGO_SECURE_HSTS_PRELOAD` | Optional | `False` | Leave `False` until all subdomains are permanently HTTPS |
| `DJANGO_TRUST_PROXY_SSL_HEADER` | Behind proxy | `False` | Set `True` only behind a trusted proxy that overwrites `X-Forwarded-Proto` |
| `DJANGO_NUM_PROXIES` | Behind proxy | `0` | Number of trusted reverse proxies for DRF throttling (`0` ignores `X-Forwarded-For`) |
| `EMAIL_BACKEND` | **Yes (email)** | `console.EmailBackend` | Use `django.core.mail.backends.smtp.EmailBackend` in prod |
| `EMAIL_HOST` | For SMTP | `""` | SMTP server hostname |
| `EMAIL_PORT` | For SMTP | `587` | SMTP port |
| `EMAIL_HOST_USER` | For SMTP | `""` | SMTP username |
| `EMAIL_HOST_PASSWORD` | For SMTP | `""` | SMTP password / app password |
| `EMAIL_USE_TLS` | For SMTP | `True` | Enable TLS for SMTP |
| `DEFAULT_FROM_EMAIL` | **Yes (email)** | `noreply@example.com` | Sender address |
| `CAFE_NOTIFICATION_EMAIL` | Recommended | `""` | Owner alert recipient (falls back to `CafeSettings.email`) |

## Process & Server (`Procfile`)

```text
web: gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 60
```

## Database Setup (PostgreSQL)

Set `DATABASE_URL` (e.g., `postgres://user:password@host:5432/dbname?sslmode=require`). When set, `config/settings.py` automatically switches from SQLite to PostgreSQL via `dj_database_url.parse(DATABASE_URL, conn_max_age=600, conn_health_checks=True)`.

Run migrations on deploy:

```bash
python manage.py migrate --noinput
python manage.py createsuperuser  # first deploy only
```

If migrating historical SQLite data, backfill `Reservation.phone` with `core.validators.normalize_phone()` if any rows predate canonical `+91` E.164 normalization.

## Static Files (WhiteNoise)

`WhiteNoiseMiddleware` is placed immediately after `SecurityMiddleware`, and Django 5.2 `STORAGES["staticfiles"]` automatically selects `whitenoise.storage.CompressedManifestStaticFilesStorage` when `DEBUG=False`.

Build static assets during release:

```bash
python manage.py collectstatic --noinput --clear
```

Verified locally with `DJANGO_DEBUG=False`: `157 static files copied to 'staticfiles', 453 post-processed.`

## Media Storage Caveat

`STORAGES["default"]` uses `FileSystemStorage` writing to `MEDIA_ROOT` (`media/`). On ephemeral PaaS filesystems (Render, Heroku, Railway without a mounted volume), uploaded cafe logos and menu item photos will be lost on redeploy or restart. Attach a persistent volume or switch `STORAGES["default"]` to object storage (e.g., S3/R2 via `django-storages`) for production.

## Shared Cache Recommendation (Multi-Worker Rate Limiting)

Because `Procfile` launches 3 Gunicorn workers and Django defaults to per-process `LocMemCache`, configure a shared Redis cache backend (e.g., `django.core.cache.backends.redis.RedisCache`) in production so API and HTML rate limits are enforced consistently across all workers.

## Reverse Proxy Guidance

When deployed behind nginx, Cloudflare, Render, Railway, or a load balancer:
1. Ensure the proxy **strips or overwrites** inbound `X-Forwarded-Proto` and set `DJANGO_TRUST_PROXY_SSL_HEADER=True`.
2. Set `DJANGO_NUM_PROXIES` to the exact hop count of trusted proxies in front of Gunicorn for DRF throttling.
3. For HTML `rate_limit_post` (which reads `REMOTE_ADDR`), configure proxy-aware middleware/WSGI server settings (e.g., trusted proxy IP rewriting) so client IPs are resolved safely without allowing header spoofing.

## Deployment System Check (`check --deploy`)

With realistic production environment variables (`DJANGO_DEBUG=False`, `DJANGO_ALLOWED_HOSTS=cafe.example.com`, secure cookies, SSL redirect, HSTS enabled, `DJANGO_SECURE_HSTS_PRELOAD=False`), `python manage.py check --deploy` outputs (unsuppressed):

```text
System check identified some issues:

WARNINGS:
?: (security.W021) You have not set the SECURE_HSTS_PRELOAD setting to True. Without this, your site cannot be submitted to the browser preload list.

System check identified 1 issue (0 silenced).
```

`security.W021` is intentionally left unsuppressed (`SILENCED_SYSTEM_CHECKS` is unset).

## Logging

Structured console logging (`logging.StreamHandler`) uses format `%(asctime)s %(levelname)s %(name)s %(message)s`:
- App loggers (`core`, `reservations`, `menu`, `offers`, `announcements`): `INFO`
- `django` and root logger: `WARNING`

## Pending Staging / Production Verification Checklist

The following items have **not** been executed in this local workspace and must be verified on staging/production before opening to real traffic:

- [ ] Provision real PostgreSQL instance and run `migrate` + concurrent double-booking stress test (`select_for_update()` path).
- [ ] Run live Gunicorn process behind HTTPS reverse proxy and confirm `SECURE_PROXY_SSL_HEADER`, cookies, and redirects.
- [ ] Configure Redis `CACHES` and verify throttling across multiple Gunicorn workers.
- [ ] Configure SMTP credentials and verify real email delivery (reservation create/status/cancel + contact inquiry).
- [ ] Attach persistent volume or S3-compatible storage for uploaded media (`cafe/` logos, `menu/` photos).
- [ ] Perform live browser visual/accessibility verification (desktop & mobile viewports, reservation JS flow, dashboard responsiveness).
- [ ] Monitor logs and configure uptime checks against `/api/health/`.
