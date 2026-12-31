# Cafe Website & Reservation System

A modern cafe website built with **Django** that allows customers to explore the menu, book tables, and contact the cafe. It also includes a staff dashboard for managing reservations, menu items, offers, and inquiries.

## Features

### Customer Website
- Home, About, Offers, and Announcements pages.
- Browse menu items with category filters and search.
- View prices, featured items, and availability.
- Check table availability and make reservations.
- Check booking status and cancel reservations.
- Contact form for customer inquiries.
- Responsive design for mobile and desktop.

### Staff Dashboard
- Secure staff login.
- Dashboard with reservation and cafe statistics.
- Manage menu categories and items.
- Add, edit, and delete offers and announcements.
- View, confirm, reject, and manage reservations.
- Search and filter reservations.
- Export reservations as CSV.
- Manage customer inquiries.
- Update cafe details, opening hours, and settings.

### Email Notifications
- Booking confirmation and status update emails.
- Notifications for new and cancelled reservations.
- Email alerts for customer inquiries.

### REST API
- Cafe settings and menu endpoints.
- Offers and announcements endpoints.
- Reservation availability and booking endpoints.
- Reservation cancellation endpoint.
- Staff-only management endpoints.

## Tech Stack

| Technology | Purpose |
|---|---|
| Python 3.13 | Backend language |
| Django 5.2 | Web framework |
| Django REST Framework | REST API |
| SQLite | Local database |
| PostgreSQL | Production database |
| Bootstrap 5.3 | Frontend styling |
| JavaScript | Interactive features |
| WhiteNoise | Static file management |
| Gunicorn | Production server |

## Project Setup

### 1. Clone the Repository

```bash
git clone <repository-url>
cd <project-folder>
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

Activate it:

**Windows:**
```powershell
.\.venv\Scripts\Activate.ps1
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Copy the example environment file:

```powershell
Copy-Item .env.example .env
```

Update `.env` with your configuration, including a unique Django secret key.

### 5. Apply Database Migrations

```bash
python manage.py migrate
```

### 6. Load Sample Data (Optional)

```bash
python manage.py seed_demo
```

### 7. Create a Staff Account

```bash
python manage.py createsuperuser
```

### 8. Start the Development Server

```bash
python manage.py runserver
```

## Application URLs

| Page | URL |
|---|---|
| Customer Website | http://127.0.0.1:8000/ |
| Menu | http://127.0.0.1:8000/menu/ |
| Reservations | http://127.0.0.1:8000/reservation/ |
| Staff Dashboard | http://127.0.0.1:8000/dashboard/ |
| Django Admin | http://127.0.0.1:8000/admin/ |
| API Health Check | http://127.0.0.1:8000/api/health/ |

## Running Tests

Run the test suite:

```bash
python manage.py test -v 2
```

Run Django system checks:

```bash
python manage.py check
```

Check for missing migrations:

```bash
python manage.py makemigrations --check --dry-run
```

## Database Support

- **Development:** SQLite
- **Production:** PostgreSQL
