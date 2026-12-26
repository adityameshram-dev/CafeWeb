# Admin & Owner Dashboard Guide

All staff management screens live under `/dashboard/` and require an active user with `is_staff=True`. Unauthenticated visitors are redirected to `/dashboard/login/`; authenticated non-staff users are redirected back to login with a danger alert.

Django's built-in admin remains available at `/admin/` for superusers.

## Dashboard Overview (`/dashboard/`)
Displays 6 KPI cards:
- Total Reservations
- Pending Reservations
- Confirmed Reservations
- Total Menu Items
- Active Offers
- Open Inquiries

Below the KPIs is a responsive table of **today's reservations** ordered by start time.

## Categories (`/dashboard/categories/`)
- Create, edit, and order menu categories (`display_order`, `is_active`).
- **Protected Delete:** Deleting a category that still has linked menu items is blocked (`ProtectedError`) with a clear danger alert. Move or delete dependent items first.

## Menu Items (`/dashboard/menu/`)
- Search by item name or description (`q`) and filter by category (`category`).
- Shows image thumbnails, pricing, availability, and a **Featured** badge.
- Includes a quick link to **Manage Categories** and warns if no categories exist yet.
- Image uploads are validated for allowed extensions (`jpg`, `jpeg`, `png`, `webp`) and maximum size (5 MB).

## Offers (`/dashboard/offers/`)
- Create/edit percentage (0–100%) or fixed-amount (≥ 0) offers with `start_date`, `expiry_date`, and `is_active`.
- Database constraints ensure `expiry_date >= start_date`, non-negative values, and percentage discounts ≤ 100.

## Announcements (`/dashboard/announcements/`)
- Create/edit announcements with `publish_at`, `expiry_at`, and `is_active`.
- Only active items where `publish_at <= now < expiry_at` appear on the public website.

## Tables (`/dashboard/tables/`)
- Manage cafe seating (`table_number`, `capacity`, `is_active`).
- Only active tables with `capacity >= number_of_guests` are eligible for automatic reservation assignment.

## Reservations (`/dashboard/reservations/`)
- **Search (`q`):** Matches booking reference, customer name, email, or phone.
- **Filters:** Filter by `status` and booking `date` (invalid dates are ignored with a danger alert).
- **Pagination:** 20 reservations per page.
- **Details:** Displays booking reference, guest contact info (email, canonical phone), date, start–end time window, guests, assigned table, status badge, and special requests.
- **Status Updates:** Updating a status preserves active search/filter query params and current page number in the redirect URL. Re-activating a cancelled/rejected booking into `pending` or `confirmed` checks table overlap conflicts and rejects conflicts with an alert.
- **CSV Export (`/dashboard/reservations/export/`):** Exports the currently filtered reservation list as `reservations.csv`. Values starting with spreadsheet formula characters (`=`, `+`, `-`, `@`, etc.) are neutralized to prevent CSV formula injection.

## Contact Inquiries Inbox (`/dashboard/inquiries/`)
- Lists messages submitted via `/contact/`, ordered with open inquiries first and newest first.
- Filter by `All`, `Open`, or `Resolved` (20 per page).
- Actions: toggle between **Open** and **Resolved**, or **Delete** an inquiry.

## Cafe Settings (`/dashboard/settings/`)
- Singleton settings record (`pk=1`) showing a **Last updated** timestamp.
- Configure cafe name, description, address, contact phone/email, opening/closing hours (`closing_time > opening_time`), and `is_open` toggle.
- **Reservation Duration:** 15–480 minutes (default 90).
- **Cancellation Cutoff (`cancellation_cutoff_hours`):** 0–72 hours before booking start (default 2).
- **Logo Upload & Preview:** Shows the currently uploaded logo thumbnail (note: in production, ensure persistent media storage; see [DEPLOYMENT.md](DEPLOYMENT.md)).
- **Map Embed URL:** Must be a valid HTTPS embed URL from `www.google.com`, `maps.google.com`, or `www.openstreetmap.org`. Invalid or non-HTTPS URLs are rejected on save and never rendered as an iframe on `/contact/`.
