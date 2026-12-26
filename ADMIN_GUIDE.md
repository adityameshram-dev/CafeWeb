# Admin and Owner Guide

Use Django Admin at `/admin/` or the owner dashboard at `/dashboard/`.

The owner/staff can manage:
- Cafe settings
- Menu categories and items
- Offers
- Announcements
- Tables
- Reservations

Create a staff account:
```powershell
python manage.py createsuperuser
```

The reservation screen filters and updates Pending, Confirmed, Rejected, Cancelled, and Completed statuses.
