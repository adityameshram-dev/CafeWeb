# Setup Guide

```powershell
cd D:\Bittu\Project\cafeweb
py -3.13 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Set `DJANGO_SECRET_KEY` in `.env` to a generated Django secret key.
