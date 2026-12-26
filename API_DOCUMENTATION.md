# API Documentation

Public:
- `GET /api/health/`
- `GET /api/cafe/`
- `GET /api/menu/categories/`
- `GET /api/menu/items/`
- `GET /api/menu/items/{id}/`
- `GET /api/menu/items/featured/`
- `GET /api/offers/`
- `GET /api/offers/active/`
- `GET /api/announcements/`
- `GET /api/announcements/active/`
- `GET /api/reservations/availability/?date=YYYY-MM-DD&time=HH:MM&guests=2`
- `POST /api/reservations/`

Staff only:
- `/api/menu/admin/categories/`
- `/api/menu/admin/items/`
- `/api/offers/admin/offers/`
- `/api/announcements/admin/announcements/`
- `/api/reservations/admin/tables/`
- `/api/reservations/admin/reservations/`
- `/api/admin/cafe/`

Public reservation creation returns a booking reference and pending status.
