# API Documentation

Base URL (local dev): `http://127.0.0.1:8000`

## Conventions

- **Authentication:** DRF `SessionAuthentication` and `BasicAuthentication`.
- **Permissions:** Public endpoints use `AllowAny`. All `/api/.../admin/...` and `/api/admin/...` endpoints require `IsAdminUser` (`is_staff=True`).
- **Pagination:** `PageNumberPagination` with `PAGE_SIZE = 20` on list endpoints (`?page=N`).
- **Filtering / Search / Ordering:** Backed by `django-filter` (`DjangoFilterBackend`), `SearchFilter` (`?search=`), and `OrderingFilter` (`?ordering=`).
- **Throttling:**
  - Global default (`AnonRateThrottle`): `anon` = **`120/hour`**
  - `POST /api/reservations/`: `ScopedRateThrottle` scope `reservation_create` = **`10/hour`**
  - `POST /api/reservations/cancel/`: `ScopedRateThrottle` scope `booking_cancel` = **`15/hour`**
  - `NUM_PROXIES`: defaults to **`0`** (`DJANGO_NUM_PROXIES` env var). With `0`, untrusted `X-Forwarded-For` headers are ignored when throttling.
  - Multi-worker note: default `LocMemCache` is per-process; configure a shared `CACHES` backend (e.g., Redis) in production so rate limits apply globally across Gunicorn workers.
- **Phone Normalization:** Phone fields accept formatted numbers (spaces, `-`, `(`, `)`, `.`) and normalize to E.164 (`+91` default for local Indian numbers). Invalid numbers return `400 Bad Request`.

---

## Health & Cafe Settings

| Method | Endpoint | Auth | Notes |
| --- | --- | --- | --- |
| `GET` | `/api/health/` | Public | Returns `{"status": "ok", "message": "Cafe backend is running"}` |
| `GET` | `/api/cafe/` | Public | Returns singleton `CafeSettings` |
| `GET` | `/api/admin/cafe/` | Staff | Returns singleton `CafeSettings` |
| `PUT` | `/api/admin/cafe/` | Staff | Full update of `CafeSettings` |
| `PATCH` | `/api/admin/cafe/` | Staff | Partial update of `CafeSettings` |

`CafeSettings` fields: `name`, `description`, `address`, `phone`, `email`, `opening_time`, `closing_time`, `is_open`, `reservation_duration_minutes` (15–480), `cancellation_cutoff_hours` (0–72), `logo`, `map_embed_url` (validated against HTTPS `ALLOWED_MAP_EMBED_HOSTS`), `updated_at` (read-only).

---

## Menu API (`/api/menu/`)

### Public (Read-Only)
| Method | Endpoint | Query Parameters |
| --- | --- | --- |
| `GET` | `/api/menu/categories/` | `?search=` (`name`), `?ordering=` (`name`, `display_order`) |
| `GET` | `/api/menu/categories/{id}/` | Active categories only |
| `GET` | `/api/menu/items/` | `?category={id}`, `?is_featured={true\|false}`, `?search=` (`name`, `description`, `category__name`), `?ordering=` (`name`, `price`) |
| `GET` | `/api/menu/items/{id}/` | Available items in active categories only |
| `GET` | `/api/menu/items/featured/` | Supports same filters/search/ordering; paginated |

### Staff (`IsAdminUser`)
| Method | Endpoint | Query Parameters |
| --- | --- | --- |
| `GET`, `POST` | `/api/menu/admin/categories/` | `?search=` (`name`) |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/menu/admin/categories/{id}/` | — |
| `GET`, `POST` | `/api/menu/admin/items/` | `?category={id}`, `?is_available={true\|false}`, `?is_featured={true\|false}`, `?search=` (`name`, `description`, `category__name`) |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/menu/admin/items/{id}/` | — |

---

## Offers API (`/api/offers/`)

### Public (Read-Only — active & date-windowed)
| Method | Endpoint | Query Parameters |
| --- | --- | --- |
| `GET` | `/api/offers/` | `?search=` (`name`, `description`) |
| `GET` | `/api/offers/{id}/` | — |
| `GET` | `/api/offers/active/` | Active offers where `start_date <= today <= expiry_date` |

### Staff (`IsAdminUser`)
| Method | Endpoint | Query Parameters |
| --- | --- | --- |
| `GET`, `POST` | `/api/offers/admin/offers/` | `?search=` (`name`, `description`) |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/offers/admin/offers/{id}/` | — |

---

## Announcements API (`/api/announcements/`)

### Public (Read-Only — active & publish/expiry-windowed)
| Method | Endpoint | Notes |
| --- | --- | --- |
| `GET` | `/api/announcements/` | Where `is_active=True`, `publish_at <= now < expiry_at` |
| `GET` | `/api/announcements/{id}/` | — |
| `GET` | `/api/announcements/active/` | Same active filter; paginated |

### Staff (`IsAdminUser`)
| Method | Endpoint | Notes |
| --- | --- | --- |
| `GET`, `POST` | `/api/announcements/admin/announcements/` | Full CRUD |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/announcements/admin/announcements/{id}/` | Full CRUD |

---

## Reservations API (`/api/reservations/`)

### 1. Check Live Availability
`GET /api/reservations/availability/?date=YYYY-MM-DD&time=HH:MM&guests=2`

Response (`200 OK`):
```json
{
  "date": "2026-12-27",
  "time": "12:00:00",
  "end_time": "13:30:00",
  "tables": [
    {"id": 1, "table_number": "T1", "capacity": 2, "is_active": true}
  ]
}
```
Errors return `400` (`detail`, and `code` for domain errors such as `closed`, `invalid_guests`, `past_datetime`, `outside_hours`, `midnight_overflow`).

### 2. Create Reservation (Idempotent)
`POST /api/reservations/` (throttle: `10/hour`)

Optional idempotency key (max 64 chars): pass either as HTTP header **`Idempotency-Key: <key>`** or in the JSON body as **`"idempotency_key": "<key>"`** (header takes precedence).

Request body:
```json
{
  "customer_name": "Alex Rivera",
  "email": "alex@example.com",
  "phone": "9876543210",
  "booking_date": "2026-12-27",
  "booking_time": "12:00",
  "number_of_guests": 2,
  "special_requests": "Window seat if available",
  "idempotency_key": "optional-client-key-max-64"
}
```
- **`201 Created`** — new reservation created (starts as `pending`; server computes `end_time`, assigns smallest suitable active table, generates `booking_reference`).
- **`200 OK`** — idempotent replay matching an existing `idempotency_key`; returns the original reservation without creating a duplicate or re-sending email.
- **`400 Bad Request`** — validation errors (`invalid_phone`, `past_datetime`, `outside_hours`, `midnight_overflow`, `closed`, `invalid_guests`, `invalid_idempotency_key`).
- **`409 Conflict`** — no available table (`code: "no_table"`).
- **`429 Too Many Requests`** — rate limit exceeded.
- **`503 Service Unavailable`** — SQLite write-lock contention after retries (`code: "busy"`).

### 3. Customer Self-Cancellation
`POST /api/reservations/cancel/` (throttle: `15/hour`)

Request body (must be a JSON object):
```json
{
  "reference": "CAF-ABC1234567",
  "phone": "9876543210"
}
```
- **`200 OK`** — returns `{"reservation": { ... }, "cancelled": true}` when transitioned to `cancelled`, or `{"reservation": { ... }, "cancelled": false}` if already cancelled.
- **`400 Bad Request`** — missing/invalid payload (`code: "invalid_payload"`), non-blocking status (`code: "invalid_status"`), or past `cancellation_cutoff_hours` (`code: "cutoff_passed"`).
- **`404 Not Found`** — no matching reference + normalized phone (`code: "not_found"`).
- **`429 Too Many Requests`** — rate limit exceeded.

### Staff Reservation & Table Endpoints (`IsAdminUser`)
| Method | Endpoint | Query Parameters / Notes |
| --- | --- | --- |
| `GET`, `POST` | `/api/reservations/admin/tables/` | `?is_active={true\|false}`, `?search=` (`table_number`) |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/reservations/admin/tables/{id}/` | — |
| `GET`, `POST` | `/api/reservations/admin/reservations/` | `?status=`, `?booking_date=YYYY-MM-DD`, `?table={id}`, `?search=` (`booking_reference`, `customer_name`, `phone`, `email`). `POST` supports `Idempotency-Key` (`201` new / `200` replay). |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/reservations/admin/reservations/{id}/` | Updates validate hours, capacity, and table overlaps |
| `POST` | `/api/reservations/admin/reservations/{id}/status/` | Body: `{"status": "confirmed" \| "rejected" \| "cancelled" \| "completed" \| "pending"}` |

Note: HTML staff CSV export is at `/dashboard/reservations/export/` (session auth, staff-only, not under `/api/`).
