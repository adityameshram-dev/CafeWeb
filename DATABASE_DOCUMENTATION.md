# Database Documentation

The application contains **8 concrete domain models** (7 core/menu/offers/announcements/reservations models plus `core.ContactInquiry` — `CafeSettings`, `ContactInquiry`, `Category`, `MenuItem`, `Offer`, `Announcement`, `CafeTable`, and `Reservation`) across `core`, `menu`, `offers`, `announcements`, and `reservations`, alongside Django's built-in auth/admin/session models. `accounts` currently contains no custom models.

## Models Overview

### 1. `core.CafeSettings` (Singleton, `pk=1`)
Stores cafe profile, operating hours, booking rules, logo, and map embed URL. Always saved with `pk=1` and loaded via `CafeSettings.load()`.

Key fields:
- `name`, `description`, `address`, `phone`, `email`
- `opening_time` (default `09:00`), `closing_time` (default `22:00`), `is_open` (default `True`)
- `reservation_duration_minutes` (`PositiveSmallIntegerField`, default `90`)
- `cancellation_cutoff_hours` (`PositiveSmallIntegerField`, default `2`)
- `logo` (`ImageField`, `upload_to="cafe/"`, extensions `jpg/jpeg/png/webp`, max 5 MB)
- `map_embed_url` (`URLField`, validated against HTTPS `ALLOWED_MAP_EMBED_HOSTS` allowlist)
- `updated_at` (`auto_now=True`)

Check constraints:
- `cafe_closing_after_opening`: `closing_time > opening_time`
- `cafe_duration_range`: `15 <= reservation_duration_minutes <= 480`
- `cafe_cutoff_range`: `cancellation_cutoff_hours <= 72`

### 2. `core.ContactInquiry`
Stores customer messages submitted via `/contact/`.

Key fields:
- `name`, `email`, `phone` (optional), `subject`, `message`
- `is_resolved` (`BooleanField`, default `False`, `db_index=True`)
- `created_at`, `updated_at`
- Default ordering: `("is_resolved", "-created_at")` (open inquiries first, newest first)

### 3. `menu.Category`
Menu groupings ordered by `("display_order", "name")`.
- `name` (unique), `description`, `display_order`, `is_active`, `created_at`, `updated_at`
- Referenced by `MenuItem.category` with `on_delete=models.PROTECT` (prevents deleting categories that still contain items).

### 4. `menu.MenuItem`
Individual menu entries ordered by `("category__display_order", "name")`.
- `category` (FK → `Category`, `PROTECT`)
- `name`, `description`, `price` (`Decimal(10, 2)`, `MinValueValidator(0)`)
- `image` (`ImageField`, `upload_to="menu/"`, `jpg/jpeg/png/webp`, max 5 MB)
- `is_available`, `is_featured`, `created_at`, `updated_at`
- Unique constraint: `unique_item_name_per_category` on `("category", "name")`
- Index: `menu_avail_featured` on `("is_available", "is_featured")`

### 5. `offers.Offer`
Promotional discounts ordered by `("-start_date", "name")`.
- `name`, `description`, `discount_type` (`percentage` | `fixed`), `discount_value` (`Decimal(10, 2)`, `MinValueValidator(0)`)
- `start_date`, `expiry_date`, `is_active`, `created_at`, `updated_at`
- Index: `offer_active_dates` on `("is_active", "start_date", "expiry_date")`
- Check constraints:
  - `offer_expiry_gte_start`: `expiry_date >= start_date`
  - `offer_discount_non_negative`: `discount_value >= 0`
  - `offer_percentage_lte_100`: `~(discount_type="percentage" AND discount_value > 100)`

### 6. `announcements.Announcement`
Time-windowed cafe updates ordered by `("-publish_at",)`.
- `title`, `message`, `publish_at` (default `timezone.now`), `expiry_at`, `is_active`, `created_at`, `updated_at`
- Index: `announcement_active` on `("is_active", "publish_at", "expiry_at")`
- Check constraint:
  - `announcement_expiry_after_publish`: `expiry_at > publish_at`

### 7. `reservations.CafeTable`
Physical cafe seating ordered by `("table_number",)`.
- `table_number` (`CharField(20)`, unique), `capacity` (`PositiveSmallIntegerField`, `MinValueValidator(1)`), `is_active`, `created_at`, `updated_at`

### 8. `reservations.Reservation`
Customer table bookings ordered by `("-booking_date", "-booking_time")`.
- `booking_reference` (`CharField(24)`, unique, non-editable, format `CAF-...`)
- `idempotency_key` (`CharField(64)`, `null=True`, `blank=True`, unique, `db_index=True`)
- `customer_name`, `email`, `phone` (validated & normalized on `save()` and `clean()`)
- `booking_date` (`db_index=True`), `booking_time` (`db_index=True`), `end_time`
- `number_of_guests` (`PositiveSmallIntegerField`, `MinValueValidator(1)`)
- `special_requests`
- `table` (FK → `CafeTable`, `on_delete=models.PROTECT`, `related_name="reservations"`)
- `status` (`db_index=True`, default `pending`): `pending`, `confirmed`, `rejected`, `cancelled`, `completed`
- `created_at`, `updated_at`
- Index: `reservation_overlap` on `("table", "booking_date", "booking_time", "end_time")`
- Check constraints:
  - `reservation_end_after_start`: `end_time > booking_time`
  - `reservation_guests_gte_1`: `number_of_guests >= 1`

## Reservation Status Classification

- **`BLOCKING_STATUSES`:** `("pending", "confirmed")` — hold the table and block overlapping bookings (`booking_time < requested_end AND end_time > requested_start`).
- **`NON_BLOCKING_STATUSES`:** `("rejected", "cancelled", "completed")` — release the table for other guests.

## Canonical Phone Format

`core.validators.normalize_phone()` strips whitespace and punctuation (` `, `-`, `(`, `)`, `.`) and normalizes numbers to E.164 style (`+<country><digits>`):
- Explicit `+` prefix with 10–15 ASCII digits is preserved as `+<digits>`.
- Local Indian numbers default to `+91`:
  - 10 digits → `+91XXXXXXXXXX`
  - 11 digits starting with `0` → `+91XXXXXXXXXX`
  - 12 digits starting with `91` → `+91XXXXXXXXXX`
  - 14 digits starting with `0091` → `+91XXXXXXXXXX`

> **Legacy Data Note:** If importing historical reservation rows created before canonical normalization, run a one-time backfill script using `normalize_phone()` on `Reservation.phone` so customer lookups (`booking-status/`) and self-cancellations match consistently.

## Concurrency & Locking: SQLite vs PostgreSQL

`reservations/services.py` intentionally handles the two engines differently:

| Aspect | SQLite (local dev default) | PostgreSQL (production via `DATABASE_URL`) |
| --- | --- | --- |
| `select_for_update()` | Silent no-op in SQLite | Row-level locks (`SELECT ... FOR UPDATE ORDER BY id`) |
| Transaction acquisition | Sets `connection.transaction_mode = "IMMEDIATE"` before top-level `transaction.atomic()` so Django emits `BEGIN IMMEDIATE` and takes the write lock up front | Standard `transaction.atomic()` with deterministic `order_by("id")` locking on candidate/target `CafeTable` rows |
| Busy timeout / retries | `OPTIONS: {"timeout": 20}`; retries `"locked"`/`"busy"` `OperationalError` up to 2 times with jittered backoff (20–80 ms), then raises HTTP `503` (`code: "busy"`) | Lock contention waits at the database row level without blocking unrelated tables |
| Verification status | Covered by unit & service tests in SQLite | **Not yet tested against a live PostgreSQL server** — verify concurrent bookings in staging before launch |

PostgreSQL connection settings use `dj_database_url.parse(DATABASE_URL, conn_max_age=600, conn_health_checks=True)`.
