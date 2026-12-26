# Database Documentation

SQLite is used in development.

Models:
- `core.CafeSettings`
- `menu.Category`
- `menu.MenuItem`
- `offers.Offer`
- `announcements.Announcement`
- `reservations.CafeTable`
- `reservations.Reservation`

Relationships:
- Category has many MenuItems.
- CafeTable has many Reservations.
- Reservations use `PROTECT` deletion for tables to preserve history.

Reservations block pending and confirmed overlapping time ranges. Cancelled and rejected reservations do not block availability.
