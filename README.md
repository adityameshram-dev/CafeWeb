# Cafe Website & Reservation System

A modern, responsive cafe website and table reservation management system built with Django. Customers can explore the menu, discover special offers, reserve tables, and contact the cafe. Staff can manage reservations, menu items, announcements, and customer inquiries through a dedicated dashboard.

## Live Demo

**[Visit Live Website →](https://cafeweb-fhp8.onrender.com/)**

## Features

- **Customer Website:** Home, About, Menu, Offers, and Announcements.
- **Menu Management:** Browse menu items with category filters, search, pricing, and availability.
- **Table Reservations:** Check availability, book tables, track booking status, and cancel reservations.
- **Staff Dashboard:** Manage reservations, menu categories, menu items, offers, and announcements.
- **Reservation Management:** Confirm, reject, search, filter, and export reservations.
- **Customer Inquiries:** Receive and manage contact form submissions.
- **Email Notifications:** Booking updates, cancellations, and inquiry notifications.
- **REST API:** Endpoints for menu, cafe settings, offers, announcements, and reservations.
- **Responsive Design:** Optimized for desktop and mobile devices.

## Tech Stack

| Technology | Purpose |
|---|---|
| Python 3.13 | Backend language |
| Django 5.2 | Web framework |
| Django REST Framework | REST API |
| SQLite | Development database |
| PostgreSQL | Production database |
| Bootstrap 5.3 | Frontend framework |
| JavaScript | Interactive functionality |
| WhiteNoise | Static file serving |
| Gunicorn | Production application server |

## Getting Started

### Prerequisites

- Python 3.13
- Git
- pip

### Installation

**1. Clone the repository**

```bash
git clone <your-repository-url>
cd CafeWeb
```

**2. Create and activate a virtual environment**

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

**3. Install dependencies**

```bash
pip install -r requirements.txt
```

**4. Configure environment variables**

```powershell
Copy-Item .env.example .env
```

Update the `.env` file with your local configuration and a secure Django secret key.

**5. Apply database migrations**

```bash
python manage.py migrate
```

**6. (Optional) Load demo data**

```bash
python manage.py seed_demo
```

**7. Create a staff account**

```bash
python manage.py createsuperuser
```

**8. Start the development server**

```bash
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser.

## Testing

Run the Django test suite:

```bash
python manage.py test -v 2
```

Run system checks:

```bash
python manage.py check
```

Check for missing migrations:

```bash
python manage.py makemigrations --check --dry-run
```

## Database

- **Development:** SQLite
- **Production:** PostgreSQL

## Deployment

The application is deployed on **Render**.

Live URL: https://cafeweb-fhp8.onrender.com/

Production deployment requires appropriate environment variables, database configuration, static file handling, and secure Django settings.

## License

This project is licensed under the [MIT License](LICENSE).

---

**Built with Django and Python.**
