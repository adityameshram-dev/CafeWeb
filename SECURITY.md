# Security

- Secrets are loaded from `.env`, which is excluded from Git.
- Django Admin and dashboard require staff authorization.
- Public APIs are read-only except reservation creation.
- Customer status lookup requires reference plus exact phone number.
- CSRF, password validators, session cookies, and Django authentication are enabled.
- Uploaded cafe and menu images require JPG/JPEG/PNG/WebP extensions and a 5 MB maximum.
- Production must set `DJANGO_DEBUG=False`, secure hosts, HTTPS cookie settings, and trusted origins.

SQLite transactions and table-row locking are used, but SQLite cannot provide PostgreSQL-style row-level locking. Under simultaneous writes, SQLite may return a busy/locked condition; the API asks the caller to retry rather than creating a duplicate.
