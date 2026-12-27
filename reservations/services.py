"""Reservation domain service layer.

Concurrency strategy:
- SQLite ignores ``select_for_update()`` silently (it is a no-op). Outside an
  existing atomic block, we set ``connection.transaction_mode = "IMMEDIATE"``
  before entering ``transaction.atomic()`` so Django issues ``BEGIN IMMEDIATE``
  and acquires SQLite's write lock up front, avoiding mid-transaction upgrade
  deadlocks. Contention raises ``OperationalError`` ("locked"/"busy"), which
  we retry up to ``_MAX_LOCK_RETRIES`` times with short jittered backoff before
  returning a ``503`` ``ReservationError``.
- PostgreSQL (and other row-locking backends) use
  ``select_for_update().order_by("id")`` on candidate ``CafeTable`` rows inside
  ``transaction.atomic()`` so concurrent bookings serialize deterministically
  without deadlocks.
"""

from contextlib import contextmanager
from datetime import datetime, time, timedelta
import random
import time as time_module

from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import QuerySet
from django.utils import timezone

from core.models import CafeSettings
from core.validators import normalize_phone

from .models import CafeTable, Reservation
from .notifications import send_reservation_notification

_MAX_LOCK_RETRIES = 2
_MAX_CREATE_INTEGRITY_RETRIES = 3
_VALID_STATUSES = {choice.value for choice in Reservation.Status}
_STATUS_NOTIFICATION_EVENTS = {
    Reservation.Status.CONFIRMED,
    Reservation.Status.REJECTED,
    Reservation.Status.CANCELLED,
    Reservation.Status.COMPLETED,
}


class ReservationError(Exception):
    def __init__(self, message: str, code: str = "invalid", http_status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


def _is_sqlite_lock_error(exc: OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


@contextmanager
def _enter_write_transaction():
    """Enter a write transaction using engine-appropriate locking.

    On SQLite, ``select_for_update()`` is a silent no-op, so we instruct
    Django to emit ``BEGIN IMMEDIATE`` when opening a new top-level atomic
    block. We call ``ensure_connection()`` first because Django's SQLite
    ``get_connection_params()`` initializes/overwrites ``transaction_mode``
    when opening a new connection. Inside Django's ``TestCase`` (where
    ``in_atomic_block`` is already ``True``), SQLite forbids starting a nested
    ``BEGIN IMMEDIATE``, so we delegate directly to ``transaction.atomic()``.
    """
    if connection.vendor == "sqlite" and not connection.in_atomic_block:
        connection.ensure_connection()
        if hasattr(connection, "transaction_mode"):
            previous_mode = connection.transaction_mode
            connection.transaction_mode = "IMMEDIATE"
            try:
                with transaction.atomic():
                    yield
            finally:
                connection.transaction_mode = previous_mode
            return
    with transaction.atomic():
        yield


def _run_with_write_lock(operation):
    for attempt in range(_MAX_LOCK_RETRIES + 1):
        try:
            with _enter_write_transaction():
                return operation()
        except OperationalError as exc:
            if not _is_sqlite_lock_error(exc):
                raise
            if attempt >= _MAX_LOCK_RETRIES:
                raise ReservationError(
                    "The booking system is busy. Please retry.",
                    code="busy",
                    http_status=503,
                ) from exc
            time_module.sleep(random.uniform(0.02, 0.08))


def _get_by_idempotency_key(idempotency_key: str) -> Reservation | None:
    return (
        Reservation.objects.select_related("table")
        .filter(idempotency_key=idempotency_key)
        .first()
    )


def _lock_candidate_tables_if_supported(guests: int) -> None:
    if connection.vendor != "sqlite":
        list(
            CafeTable.objects.select_for_update()
            .filter(is_active=True, capacity__gte=guests)
            .order_by("id")
        )


def _lock_table_if_supported(table_id: int) -> None:
    if connection.vendor != "sqlite":
        CafeTable.objects.select_for_update().filter(pk=table_id).order_by("id").first()


def validate_booking_window(
    cafe: CafeSettings,
    booking_date,
    booking_time: time,
    guests: int,
) -> tuple[time, CafeSettings]:
    if not cafe.is_open:
        raise ReservationError(
            "The cafe is currently not accepting reservations.",
            code="closed",
            http_status=400,
        )
    if guests is None or guests < 1:
        raise ReservationError(
            "Number of guests must be at least 1.",
            code="invalid_guests",
            http_status=400,
        )

    now = timezone.localtime()
    today = now.date()
    if booking_date < today:
        raise ReservationError(
            "Past-date reservations are not allowed.",
            code="past_datetime",
            http_status=400,
        )
    if booking_date == today and booking_time <= now.time():
        raise ReservationError(
            "Booking time must be in the future.",
            code="past_datetime",
            http_status=400,
        )
    if booking_time < cafe.opening_time:
        raise ReservationError(
            "Booking must fall within cafe opening hours.",
            code="outside_hours",
            http_status=400,
        )

    end_datetime = datetime.combine(booking_date, booking_time) + timedelta(
        minutes=cafe.reservation_duration_minutes
    )
    if end_datetime.date() != booking_date:
        raise ReservationError(
            "Bookings cannot extend past midnight.",
            code="midnight_overflow",
            http_status=400,
        )
    end_time = end_datetime.time()
    if end_time > cafe.closing_time:
        raise ReservationError(
            "Booking must finish within cafe opening hours.",
            code="outside_hours",
            http_status=400,
        )
    return end_time, cafe


def find_available_tables(
    booking_date,
    start_time: time,
    end_time: time,
    guests: int,
    exclude_reservation_id: int | None = None,
) -> QuerySet[CafeTable]:
    conflicts = Reservation.objects.filter(
        booking_date=booking_date,
        status__in=Reservation.BLOCKING_STATUSES,
        booking_time__lt=end_time,
        end_time__gt=start_time,
    )
    if exclude_reservation_id is not None:
        conflicts = conflicts.exclude(pk=exclude_reservation_id)
    conflicting_table_ids = conflicts.values_list("table_id", flat=True)
    return (
        CafeTable.objects.filter(is_active=True, capacity__gte=guests)
        .exclude(id__in=conflicting_table_ids)
        .order_by("capacity", "table_number")
    )


def has_table_conflict(
    table_id: int,
    booking_date,
    start_time: time,
    end_time: time,
    exclude_reservation_id: int | None = None,
) -> bool:
    qs = Reservation.objects.filter(
        table_id=table_id,
        booking_date=booking_date,
        status__in=Reservation.BLOCKING_STATUSES,
        booking_time__lt=end_time,
        end_time__gt=start_time,
    )
    if exclude_reservation_id is not None:
        qs = qs.exclude(pk=exclude_reservation_id)
    return qs.exists()


def create_reservation(
    *,
    customer_name: str,
    email: str,
    phone: str,
    booking_date,
    booking_time: time,
    number_of_guests: int,
    special_requests: str = "",
    idempotency_key: str | None = None,
) -> tuple[Reservation, bool]:
    cleaned_key = (idempotency_key or "").strip() or None
    if cleaned_key and len(cleaned_key) > 64:
        raise ReservationError(
            "Idempotency key must be 64 characters or fewer.",
            code="invalid_idempotency_key",
            http_status=400,
        )

    if cleaned_key:
        existing = _get_by_idempotency_key(cleaned_key)
        if existing is not None:
            return existing, False

    try:
        normalized_phone = normalize_phone(phone)
    except ValidationError as exc:
        raise ReservationError(exc.messages[0], code="invalid_phone", http_status=400) from exc

    cafe = CafeSettings.load()
    end_time, cafe = validate_booking_window(cafe, booking_date, booking_time, number_of_guests)

    def _create():
        if cleaned_key:
            existing_inner = _get_by_idempotency_key(cleaned_key)
            if existing_inner is not None:
                return existing_inner, False

        _lock_candidate_tables_if_supported(number_of_guests)
        table = find_available_tables(
            booking_date, booking_time, end_time, number_of_guests
        ).first()
        if table is None:
            raise ReservationError(
                "No table is available for the selected date and time.",
                code="no_table",
                http_status=409,
            )

        for _ in range(_MAX_CREATE_INTEGRITY_RETRIES):
            candidate_reference = Reservation.generate_reference()
            try:
                with transaction.atomic():
                    reservation = Reservation.objects.create(
                        booking_reference=candidate_reference,
                        idempotency_key=cleaned_key,
                        customer_name=customer_name,
                        email=email,
                        phone=normalized_phone,
                        booking_date=booking_date,
                        booking_time=booking_time,
                        end_time=end_time,
                        number_of_guests=number_of_guests,
                        special_requests=special_requests or "",
                        table=table,
                        status=Reservation.Status.PENDING,
                    )
                transaction.on_commit(
                    lambda r=reservation: send_reservation_notification(r, "created")
                )
                return reservation, True
            except IntegrityError as exc:
                if cleaned_key:
                    existing_after_err = _get_by_idempotency_key(cleaned_key)
                    if existing_after_err is not None:
                        return existing_after_err, False
                err_msg = str(exc).lower()
                is_ref_collision = (
                    "booking_reference" in err_msg
                    or Reservation.objects.filter(booking_reference=candidate_reference).exists()
                )
                if not is_ref_collision:
                    raise
        raise ReservationError(
            "Could not complete the reservation due to a conflict. Please retry.",
            code="conflict",
            http_status=409,
        )

    return _run_with_write_lock(_create)


def update_reservation(reservation_id: int, updates: dict) -> Reservation:
    allowed_fields = (
        "customer_name",
        "email",
        "phone",
        "booking_date",
        "booking_time",
        "number_of_guests",
        "special_requests",
        "status",
        "table",
    )
    filtered = {k: v for k, v in updates.items() if k in allowed_fields}

    if "phone" in filtered:
        try:
            filtered["phone"] = normalize_phone(filtered["phone"])
        except ValidationError as exc:
            raise ReservationError(exc.messages[0], code="invalid_phone", http_status=400) from exc

    if "status" in filtered and filtered["status"] not in _VALID_STATUSES:
        raise ReservationError(
            "Invalid reservation status.",
            code="invalid_status",
            http_status=400,
        )

    def _update():
        existing = (
            Reservation.objects.filter(pk=reservation_id)
            .only("id", "table_id")
            .first()
        )
        if existing is None:
            raise ReservationError(
                "Reservation not found.",
                code="not_found",
                http_status=404,
            )

        if connection.vendor != "sqlite":
            table_ids = {existing.table_id}
            if "table" in filtered and filtered["table"] is not None:
                table_ids.add(filtered["table"].pk)
            list(
                CafeTable.objects.select_for_update()
                .filter(pk__in=sorted(table_ids))
                .order_by("id")
            )

        current = (
            Reservation.objects.select_related("table")
            .filter(pk=reservation_id)
            .first()
        )
        if current is None:
            raise ReservationError(
                "Reservation not found.",
                code="not_found",
                http_status=404,
            )

        new_table = filtered.get("table", current.table)
        new_date = filtered.get("booking_date", current.booking_date)
        new_time = filtered.get("booking_time", current.booking_time)
        new_guests = filtered.get("number_of_guests", current.number_of_guests)
        new_status = filtered.get("status", current.status)

        schedule_changed = (
            new_date != current.booking_date
            or new_time != current.booking_time
            or new_guests != current.number_of_guests
            or new_table.pk != current.table_id
        )
        reactivating = (
            current.status not in Reservation.BLOCKING_STATUSES
            and new_status in Reservation.BLOCKING_STATUSES
        )
        entering_blocking = (
            current.status != new_status
            and new_status in Reservation.BLOCKING_STATUSES
        )
        new_end_time = current.end_time

        if schedule_changed or reactivating:
            cafe = CafeSettings.load()
            validated_end_time, _ = validate_booking_window(
                cafe, new_date, new_time, new_guests
            )
            if new_guests > new_table.capacity:
                raise ReservationError(
                    "Number of guests cannot exceed table capacity.",
                    code="exceeds_capacity",
                    http_status=400,
                )
            if new_date != current.booking_date or new_time != current.booking_time:
                new_end_time = validated_end_time

        if (
            (schedule_changed or entering_blocking)
            and new_status in Reservation.BLOCKING_STATUSES
            and has_table_conflict(
                new_table.pk,
                new_date,
                new_time,
                new_end_time,
                exclude_reservation_id=current.pk,
            )
        ):
            raise ReservationError(
                "Cannot update reservation because the table has an overlapping booking.",
                code="conflict",
                http_status=409,
            )

        old_status = current.status
        for attr, value in filtered.items():
            setattr(current, attr, value)
        current.end_time = new_end_time
        current.save()
        if old_status != current.status and current.status in _STATUS_NOTIFICATION_EVENTS:
            event = current.status
            transaction.on_commit(
                lambda r=current, e=event: send_reservation_notification(r, e)
            )
        return current

    return _run_with_write_lock(_update)


def update_reservation_status(
    reservation: Reservation,
    new_status: str,
) -> tuple[Reservation, bool]:
    if new_status not in _VALID_STATUSES:
        raise ReservationError(
            "Invalid reservation status.",
            code="invalid_status",
            http_status=400,
        )

    def _update():
        _lock_table_if_supported(reservation.table_id)
        try:
            current = Reservation.objects.select_related("table").get(pk=reservation.pk)
        except Reservation.DoesNotExist as exc:
            raise ReservationError(
                "Reservation not found.",
                code="not_found",
                http_status=404,
            ) from exc
        if current.status == new_status:
            return current, False

        if new_status in Reservation.BLOCKING_STATUSES:
            if has_table_conflict(
                current.table_id,
                current.booking_date,
                current.booking_time,
                current.end_time,
                exclude_reservation_id=current.pk,
            ):
                raise ReservationError(
                    "Cannot set this status because the table has an overlapping booking.",
                    code="conflict",
                    http_status=409,
                )

        current.status = new_status
        current.save(update_fields=("status", "updated_at"))
        if new_status in _STATUS_NOTIFICATION_EVENTS:
            transaction.on_commit(
                lambda r=current, e=new_status: send_reservation_notification(r, e)
            )
        return current, True

    return _run_with_write_lock(_update)


def lookup_reservation(reference: str, phone: str) -> Reservation | None:
    cleaned_ref = (reference or "").strip().upper()
    if not cleaned_ref:
        return None
    try:
        normalized_phone = normalize_phone(phone)
    except ValidationError:
        return None
    return (
        Reservation.objects.select_related("table")
        .filter(booking_reference=cleaned_ref, phone=normalized_phone)
        .first()
    )


def _cutoff_deadline(reservation: Reservation, cafe: CafeSettings):
    booking_start = timezone.make_aware(
        datetime.combine(reservation.booking_date, reservation.booking_time),
        timezone.get_current_timezone(),
    )
    return booking_start - timedelta(hours=cafe.cancellation_cutoff_hours)


def can_customer_cancel(
    reservation: Reservation,
    cafe: CafeSettings | None = None,
) -> tuple[bool, str]:
    if cafe is None:
        cafe = CafeSettings.load()
    if reservation.status == Reservation.Status.CANCELLED:
        return False, "This reservation is already cancelled."
    if reservation.status not in Reservation.BLOCKING_STATUSES:
        return False, "Only pending or confirmed reservations can be cancelled."
    if timezone.now() > _cutoff_deadline(reservation, cafe):
        return (
            False,
            f"Cancellations must be made at least {cafe.cancellation_cutoff_hours} hours before your booking.",
        )
    return True, ""


def cancel_reservation_by_customer(
    reference: str,
    phone: str,
) -> tuple[Reservation, bool]:
    cleaned_ref = (reference or "").strip().upper()
    try:
        normalized_phone = normalize_phone(phone)
    except ValidationError as exc:
        raise ReservationError(
            "No reservation matched that reference and phone number.",
            code="not_found",
            http_status=404,
        ) from exc

    if not cleaned_ref:
        raise ReservationError(
            "No reservation matched that reference and phone number.",
            code="not_found",
            http_status=404,
        )

    def _cancel():
        reservation = (
            Reservation.objects.select_related("table")
            .filter(booking_reference=cleaned_ref, phone=normalized_phone)
            .first()
        )
        if reservation is None:
            raise ReservationError(
                "No reservation matched that reference and phone number.",
                code="not_found",
                http_status=404,
            )

        _lock_table_if_supported(reservation.table_id)
        reservation = (
            Reservation.objects.select_related("table")
            .filter(pk=reservation.pk)
            .first()
        )
        if reservation is None:
            raise ReservationError(
                "Reservation no longer exists.",
                code="not_found",
                http_status=404,
            )
        if reservation.status == Reservation.Status.CANCELLED:
            return reservation, False
        if reservation.status not in Reservation.BLOCKING_STATUSES:
            raise ReservationError(
                "Only pending or confirmed reservations can be cancelled.",
                code="invalid_status",
                http_status=400,
            )

        cafe = CafeSettings.load()
        if timezone.now() > _cutoff_deadline(reservation, cafe):
            raise ReservationError(
                f"Cancellations must be made at least {cafe.cancellation_cutoff_hours} hours before your booking.",
                code="cutoff_passed",
                http_status=400,
            )

        reservation.status = Reservation.Status.CANCELLED
        reservation.save(update_fields=("status", "updated_at"))
        transaction.on_commit(
            lambda r=reservation: send_reservation_notification(r, "cancelled")
        )
        return reservation, True

    return _run_with_write_lock(_cancel)
