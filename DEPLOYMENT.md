# Deployment Preparation

Development currently uses SQLite and is not deployed.

Production settings must provide:
- `DJANGO_SECRET_KEY`
- `DJANGO_DEBUG=False`
- `DJANGO_ALLOWED_HOSTS`
- `DJANGO_CSRF_TRUSTED_ORIGINS`
- `DJANGO_COOKIE_SECURE=True`

Commands:
```powershell
python manage.py check --deploy
python manage.py collectstatic
python manage.py migrate
```

Static and media files require a production web server or object storage. PostgreSQL is the recommended future database for row-level locking and deployment concurrency.
