from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, connection
from django.db.backends.utils import CursorWrapper
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import CafeSettings
from core.validators import normalize_phone, validate_phone
from reservations.models import CafeTable, Reservation
from reservations.services import (
    ReservationError,
    _enter_write_transaction,
    can_customer_cancel,
    cancel_reservation_by_customer,
    create_reservation,
    find_available_tables,
    has_table_conflict,
    lookup_reservation,
    update_reservation_status,
    validate_booking_window,
)


def _aware(booking_date: date, booking_time: time):
    return timezone.make_aware(
        datetime.combine(booking_date, booking_time),
        timezone.get_current_timezone(),
    )


class PhoneNormalizationTests(TestCase):
    def test_valid_indian_and_international_formats_normalize_to_e164(self):
        cases = [
            ("+91 98765-43210", "+919876543210"),
            ("98765 43210", "+919876543210"),
            ("98765-43210", "+919876543210"),
            ("919876543210", "+919876543210"),
            ("0091 9876543210", "+919876543210"),
            ("09876543210", "+919876543210"),
            ("(987) 654.3210", "+919876543210"),
            ("+1 (415) 555-2671", "+14155552671"),
            ("+44 20 7946 0958", "+442079460958"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_phone(raw), expected)
                validate_phone(raw)

    def test_invalid_phone_numbers_are_rejected(self):
        invalid = [
            "",
            "   ",
            "abc",
            "12345",
            "++919876543210",
            "91+9876543210",
            "98765-abcd",
            "1234567890123456",
            "+1234567890123456",
            "98765/43210",
        ]
        for raw in invalid:
            with self.subTest(raw=raw):
                with self.assertRaises(ValidationError):
                    normalize_phone(raw)
                with self.assertRaises(ValidationError):
                    validate_phone(raw)


class CafeSettingsModelTests(TestCase):
    def test_load_returns_singleton_with_default_cutoff(self):
        cafe = CafeSettings.load()
        self.assertEqual(cafe.pk, 1)
        self.assertEqual(cafe.cancellation_cutoff_hours, 2)
        self.assertEqual(CafeSettings.load().pk, cafe.pk)

    def test_cutoff_hours_validation_bounds(self):
        cafe = CafeSettings.load()
        cafe.cancellation_cutoff_hours = 0
        cafe.full_clean()
        cafe.cancellation_cutoff_hours = 72
        cafe.full_clean()

        cafe.cancellation_cutoff_hours = 73
        with self.assertRaises(ValidationError):
            cafe.full_clean()


class ReservationModelPhoneTests(TestCase):
    def setUp(self):
        CafeSettings.load()
        self.table = CafeTable.objects.create(table_number="P1", capacity=4)
        self.booking_date = timezone.localdate() + timedelta(days=1)

    def test_reservation_save_normalizes_phone(self):
        res = Reservation.objects.create(
            table=self.table,
            customer_name="Norm Test",
            email="norm@example.com",
            phone="+91 98765-43210",
            booking_date=self.booking_date,
            booking_time=time(12, 0),
            end_time=time(13, 30),
            number_of_guests=2,
        )
        res.refresh_from_db()
        self.assertEqual(res.phone, "+919876543210")

    def test_reservation_clean_and_save_reject_invalid_phone(self):
        res = Reservation(
            table=self.table,
            customer_name="Bad Phone",
            email="bad@example.com",
            phone="abc",
            booking_date=self.booking_date,
            booking_time=time(12, 0),
            end_time=time(13, 30),
            number_of_guests=2,
        )
        with self.assertRaises(ValidationError):
            res.clean()
        with self.assertRaises(ValidationError):
            res.save()


class ReservationWindowAndAvailabilityTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(22, 0)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.is_open = True
        self.cafe.save()
        self.table_small = CafeTable.objects.create(table_number="T1", capacity=2)
        self.table_large = CafeTable.objects.create(table_number="T2", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)

    def test_exact_opening_and_closing_boundary_times_allowed(self):
        end_open, _ = validate_booking_window(self.cafe, self.tomorrow, time(9, 0), 2)
        self.assertEqual(end_open, time(10, 30))

        end_close, _ = validate_booking_window(self.cafe, self.tomorrow, time(20, 30), 2)
        self.assertEqual(end_close, time(22, 0))

    def test_outside_opening_hours_rejected(self):
        with self.assertRaises(ReservationError) as ctx:
            validate_booking_window(self.cafe, self.tomorrow, time(8, 59), 2)
        self.assertEqual(ctx.exception.code, "outside_hours")
        self.assertEqual(ctx.exception.http_status, 400)

        with self.assertRaises(ReservationError) as ctx:
            validate_booking_window(self.cafe, self.tomorrow, time(20, 31), 2)
        self.assertEqual(ctx.exception.code, "outside_hours")
        self.assertEqual(ctx.exception.http_status, 400)

    def test_midnight_rollover_rejected(self):
        self.cafe.closing_time = time(23, 30)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.save()

        with self.assertRaises(ReservationError) as ctx:
            validate_booking_window(self.cafe, self.tomorrow, time(23, 0), 2)
        self.assertEqual(ctx.exception.code, "midnight_overflow")
        self.assertEqual(ctx.exception.http_status, 400)

    def test_past_time_today_rejected(self):
        today = timezone.localdate()
        now_dt = _aware(today, time(14, 0))
        with patch("reservations.services.timezone.now", return_value=now_dt), patch(
            "reservations.services.timezone.localdate", return_value=today
        ), patch("reservations.services.timezone.localtime", return_value=now_dt):
            with self.assertRaises(ReservationError) as ctx:
                validate_booking_window(self.cafe, today, time(14, 0), 2)
            self.assertEqual(ctx.exception.code, "past_datetime")
            self.assertEqual(ctx.exception.http_status, 400)

            with self.assertRaises(ReservationError) as ctx:
                validate_booking_window(self.cafe, today, time(12, 0), 2)
            self.assertEqual(ctx.exception.code, "past_datetime")

    def test_back_to_back_reservations_allowed(self):
        r1, created1 = create_reservation(
            customer_name="First",
            email="first@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
        )
        r2, created2 = create_reservation(
            customer_name="Second",
            email="second@example.com",
            phone="9876543211",
            booking_date=self.tomorrow,
            booking_time=time(13, 30),
            number_of_guests=2,
        )
        self.assertTrue(created1)
        self.assertTrue(created2)
        self.assertEqual(r1.table, self.table_small)
        self.assertEqual(r2.table, self.table_small)

    def test_find_available_tables_uses_single_query(self):
        create_reservation(
            customer_name="Busy",
            email="busy@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
        )
        with self.assertNumQueries(1):
            tables = list(
                find_available_tables(self.tomorrow, time(12, 30), time(14, 0), 2)
            )
        self.assertEqual(tables, [self.table_large])

    def test_blocking_vs_non_blocking_statuses(self):
        for status in Reservation.NON_BLOCKING_STATUSES:
            with self.subTest(status=status):
                Reservation.objects.all().delete()
                Reservation.objects.create(
                    table=self.table_small,
                    customer_name="NonBlocking",
                    email="nb@example.com",
                    phone="9876543210",
                    booking_date=self.tomorrow,
                    booking_time=time(12, 0),
                    end_time=time(13, 30),
                    number_of_guests=2,
                    status=status,
                )
                self.assertFalse(
                    has_table_conflict(self.table_small.id, self.tomorrow, time(12, 0), time(13, 30))
                )

        for status in Reservation.BLOCKING_STATUSES:
            with self.subTest(status=status):
                Reservation.objects.all().delete()
                Reservation.objects.create(
                    table=self.table_small,
                    customer_name="Blocking",
                    email="b@example.com",
                    phone="9876543210",
                    booking_date=self.tomorrow,
                    booking_time=time(12, 0),
                    end_time=time(13, 30),
                    number_of_guests=2,
                    status=status,
                )
                self.assertTrue(
                    has_table_conflict(self.table_small.id, self.tomorrow, time(12, 30), time(14, 0))
                )


class ReservationStatusAndCancellationTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(22, 0)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.cancellation_cutoff_hours = 2
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="S1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)

    def test_duplicate_status_update_is_noop(self):
        res, _ = create_reservation(
            customer_name="Dup",
            email="dup@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
        )
        updated, changed = update_reservation_status(res, Reservation.Status.PENDING)
        self.assertFalse(changed)
        self.assertEqual(updated.status, Reservation.Status.PENDING)

    def test_reactivation_blocked_when_overlapping_and_allowed_when_free(self):
        for inactive in Reservation.NON_BLOCKING_STATUSES:
            for target in Reservation.BLOCKING_STATUSES:
                with self.subTest(from_status=inactive, to_status=target):
                    Reservation.objects.all().delete()
                    old = Reservation.objects.create(
                        table=self.table,
                        customer_name="Old",
                        email="old@example.com",
                        phone="9876543210",
                        booking_date=self.tomorrow,
                        booking_time=time(12, 0),
                        end_time=time(13, 30),
                        number_of_guests=2,
                        status=inactive,
                    )
                    active = Reservation.objects.create(
                        table=self.table,
                        customer_name="Active",
                        email="active@example.com",
                        phone="9876543211",
                        booking_date=self.tomorrow,
                        booking_time=time(12, 30),
                        end_time=time(14, 0),
                        number_of_guests=2,
                        status=Reservation.Status.CONFIRMED,
                    )
                    with self.assertRaises(ReservationError) as ctx:
                        update_reservation_status(old, target)
                    self.assertEqual(ctx.exception.code, "conflict")
                    self.assertEqual(ctx.exception.http_status, 409)

                    active.status = Reservation.Status.CANCELLED
                    active.save()
                    updated, changed = update_reservation_status(old, target)
                    self.assertTrue(changed)
                    self.assertEqual(updated.status, target)

    def test_cancel_cutoff_exact_before_and_after(self):
        booking_time = time(18, 0)
        res, _ = create_reservation(
            customer_name="CancelMe",
            email="c@example.com",
            phone="+91 98765-43210",
            booking_date=self.tomorrow,
            booking_time=booking_time,
            number_of_guests=2,
        )
        # 1 second after cutoff -> blocked
        after_cutoff = _aware(self.tomorrow, time(16, 0, 1))
        with patch("reservations.services.timezone.now", return_value=after_cutoff):
            allowed, reason = can_customer_cancel(res, self.cafe)
            self.assertFalse(allowed)
            self.assertIn("2 hours", reason)
            with self.assertRaises(ReservationError) as ctx:
                cancel_reservation_by_customer(res.booking_reference, "09876543210")
            self.assertEqual(ctx.exception.code, "cutoff_passed")
            self.assertEqual(ctx.exception.http_status, 400)

        # At exact cutoff -> allowed
        exact_cutoff = _aware(self.tomorrow, time(16, 0, 0))
        with patch("reservations.services.timezone.now", return_value=exact_cutoff):
            allowed, reason = can_customer_cancel(res, self.cafe)
            self.assertTrue(allowed)
            self.assertEqual(reason, "")
            cancelled, changed = cancel_reservation_by_customer(
                res.booking_reference.lower(), "98765 43210"
            )
            self.assertTrue(changed)
            self.assertEqual(cancelled.status, Reservation.Status.CANCELLED)

            # Re-cancelling is idempotent no-op
            again, changed2 = cancel_reservation_by_customer(
                res.booking_reference, "0091 9876543210"
            )
            self.assertFalse(changed2)
            self.assertEqual(again.status, Reservation.Status.CANCELLED)

    def test_cancel_rejects_non_blocking_statuses_and_invalid_lookup(self):
        for status in (Reservation.Status.REJECTED, Reservation.Status.COMPLETED):
            with self.subTest(status=status):
                res = Reservation.objects.create(
                    table=self.table,
                    customer_name="Done",
                    email="done@example.com",
                    phone="9876543210",
                    booking_date=self.tomorrow,
                    booking_time=time(18, 0),
                    end_time=time(19, 30),
                    number_of_guests=2,
                    status=status,
                )
                before_cutoff = _aware(self.tomorrow, time(10, 0))
                with patch("reservations.services.timezone.now", return_value=before_cutoff):
                    with self.assertRaises(ReservationError) as ctx:
                        cancel_reservation_by_customer(res.booking_reference, "9876543210")
                    self.assertEqual(ctx.exception.code, "invalid_status")
                    self.assertEqual(ctx.exception.http_status, 400)
                res.delete()

        with self.assertRaises(ReservationError) as ctx:
            cancel_reservation_by_customer("CAF-UNKNOWN", "abc")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.http_status, 404)

    def test_lookup_reservation_normalizes_phone_and_handles_invalid(self):
        res, _ = create_reservation(
            customer_name="Lookup",
            email="lookup@example.com",
            phone="+91 98765-43210",
            booking_date=self.tomorrow,
            booking_time=time(15, 0),
            number_of_guests=2,
        )
        self.assertEqual(lookup_reservation(res.booking_reference.lower(), "09876543210"), res)
        self.assertEqual(lookup_reservation(res.booking_reference, "0091 9876543210"), res)
        self.assertIsNone(lookup_reservation(res.booking_reference, "abc"))

    def test_update_status_returns_404_when_deleted_concurrently(self):
        res, _ = create_reservation(
            customer_name="Ghost",
            email="ghost@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
        )
        res_id = res.pk
        res.delete()
        with self.assertRaises(ReservationError) as ctx:
            update_reservation_status(res, Reservation.Status.CONFIRMED)
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.http_status, 404)
        self.assertFalse(Reservation.objects.filter(pk=res_id).exists())

    def test_cancel_returns_404_when_deleted_between_lookup_and_refetch(self):
        res, _ = create_reservation(
            customer_name="Vanishing",
            email="vanish@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(18, 0),
            number_of_guests=2,
        )
        def delete_before_refetch(_table_id):
            Reservation.objects.filter(pk=res.pk).delete()

        with patch(
            "reservations.services._lock_table_if_supported",
            side_effect=delete_before_refetch,
        ):
            with self.assertRaises(ReservationError) as ctx:
                cancel_reservation_by_customer(res.booking_reference, "9876543210")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.http_status, 404)


class IdempotencyAndConcurrencyTests(TestCase):
    def setUp(self):
        CafeSettings.load()
        self.table = CafeTable.objects.create(table_number="I1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)

    def test_create_reservation_idempotency_returns_same_record(self):
        r1, c1 = create_reservation(
            customer_name="Idem",
            email="idem@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
            idempotency_key="key-123",
        )
        r2, c2 = create_reservation(
            customer_name="Idem",
            email="idem@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
            idempotency_key="key-123",
        )
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(r1.pk, r2.pk)
        self.assertEqual(Reservation.objects.count(), 1)

    def test_sqlite_lock_retries_and_raises_busy_503(self):
        with patch.object(
            Reservation.objects,
            "create",
            side_effect=OperationalError("database is locked"),
        ) as create_mock, patch("reservations.services.time_module.sleep"):
            with self.assertRaises(ReservationError) as ctx:
                create_reservation(
                    customer_name="Busy",
                    email="busy@example.com",
                    phone="9876543210",
                    booking_date=self.tomorrow,
                    booking_time=time(12, 0),
                    number_of_guests=2,
                )
        self.assertEqual(ctx.exception.code, "busy")
        self.assertEqual(ctx.exception.http_status, 503)
        self.assertEqual(create_mock.call_count, 3)

    def test_non_unique_integrity_error_is_reraised_not_masked_as_409(self):
        with patch.object(
            Reservation.objects,
            "create",
            side_effect=IntegrityError("NOT NULL constraint failed: reservations_reservation.customer_name"),
        ) as create_mock:
            with self.assertRaises(IntegrityError):
                create_reservation(
                    customer_name="BadConstraint",
                    email="bad@example.com",
                    phone="9876543210",
                    booking_date=self.tomorrow,
                    booking_time=time(12, 0),
                    number_of_guests=2,
                )
        self.assertEqual(create_mock.call_count, 1)

    def test_integrity_error_retries_on_booking_reference_collision(self):
        real_create = Reservation.objects.create
        calls = {"n": 0}

        def flaky_create(**kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise IntegrityError("UNIQUE constraint failed: booking_reference")
            return real_create(**kwargs)

        with patch.object(Reservation.objects, "create", side_effect=flaky_create):
            res, created = create_reservation(
                customer_name="RetryRef",
                email="retry@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
            )
        self.assertTrue(created)
        self.assertEqual(calls["n"], 2)
        self.assertIsNotNone(res.pk)

    def test_integrity_error_returns_existing_on_idempotency_race(self):
        existing = Reservation.objects.create(
            table=self.table,
            customer_name="Winner",
            email="winner@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            end_time=time(13, 30),
            number_of_guests=2,
            idempotency_key="race-key",
        )
        # Simulate pre-check missing the row, then unique constraint firing on create
        with patch.object(
            Reservation.objects,
            "create",
            side_effect=IntegrityError("UNIQUE constraint failed: idempotency_key"),
        ), patch(
            "reservations.services._get_by_idempotency_key",
            side_effect=[None, None, existing],
        ):
            # Make table appear free by using a second table
            CafeTable.objects.create(table_number="I2", capacity=4)
            res, created = create_reservation(
                customer_name="Loser",
                email="loser@example.com",
                phone="9876543211",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
                idempotency_key="race-key",
            )
        self.assertFalse(created)
        self.assertEqual(res.pk, existing.pk)


class ReservationAPITests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(22, 0)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="A1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        self.client_api = APIClient()
        self.admin = User.objects.create_superuser(
            username="admin2", email="admin2@example.com", password="StrongPass!2026"
        )

    def test_availability_rejects_non_positive_guests(self):
        for guests in (0, -2):
            with self.subTest(guests=guests):
                resp = self.client_api.get(
                    f"/api/reservations/availability/?date={self.tomorrow.isoformat()}&time=12:00&guests={guests}"
                )
                self.assertEqual(resp.status_code, 400)

    def test_api_create_idempotency_header_and_body(self):
        payload = {
            "customer_name": "API Idem",
            "email": "api@example.com",
            "phone": "+91 98765-43210",
            "booking_date": self.tomorrow.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
            "special_requests": "",
        }
        first = self.client_api.post(
            "/api/reservations/", payload, format="json", HTTP_IDEMPOTENCY_KEY="hdr-key-1"
        )
        second = self.client_api.post(
            "/api/reservations/", payload, format="json", HTTP_IDEMPOTENCY_KEY="hdr-key-1"
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["booking_reference"], second.json()["booking_reference"])
        self.assertEqual(Reservation.objects.count(), 1)

        # Body idempotency_key
        body_payload = {**payload, "booking_time": "15:00", "idempotency_key": "body-key-1"}
        third = self.client_api.post("/api/reservations/", body_payload, format="json")
        fourth = self.client_api.post("/api/reservations/", body_payload, format="json")
        self.assertEqual(third.status_code, 201)
        self.assertEqual(fourth.status_code, 200)
        self.assertEqual(third.json()["booking_reference"], fourth.json()["booking_reference"])
        self.assertEqual(Reservation.objects.count(), 2)

    def test_admin_viewset_create_returns_201_and_patch_conflict_returns_409(self):
        self.client_api.force_authenticate(user=self.admin)
        payload = {
            "customer_name": "Admin Made",
            "email": "admin@example.com",
            "phone": "98765 43210",
            "booking_date": self.tomorrow.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
        }
        created = self.client_api.post("/api/reservations/admin/reservations/", payload, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["phone"], "+919876543210")

        # Create a cancelled overlapping booking, then try to PATCH it to confirmed -> 409
        cancelled = Reservation.objects.create(
            table=self.table,
            customer_name="Cancelled",
            email="cancelled@example.com",
            phone="9876543211",
            booking_date=self.tomorrow,
            booking_time=time(12, 30),
            end_time=time(14, 0),
            number_of_guests=2,
            status=Reservation.Status.CANCELLED,
        )
        patch_resp = self.client_api.patch(
            f"/api/reservations/admin/reservations/{cancelled.pk}/",
            {"status": Reservation.Status.CONFIRMED},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, 409)

        # Status action also blocks reactivation conflict -> 409
        action_resp = self.client_api.post(
            f"/api/reservations/admin/reservations/{cancelled.pk}/status/",
            {"status": Reservation.Status.CONFIRMED},
            format="json",
        )
        self.assertEqual(action_resp.status_code, 409)

    def test_whitespace_idempotency_header_falls_back_to_body_key(self):
        payload = {
            "customer_name": "Fallback",
            "email": "fallback@example.com",
            "phone": "9876543210",
            "booking_date": self.tomorrow.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
            "idempotency_key": "body-fallback-1",
        }
        first = self.client_api.post(
            "/api/reservations/", payload, format="json", HTTP_IDEMPOTENCY_KEY="   "
        )
        second = self.client_api.post(
            "/api/reservations/", payload, format="json", HTTP_IDEMPOTENCY_KEY="  \t "
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["booking_reference"], second.json()["booking_reference"])
        self.assertEqual(Reservation.objects.count(), 1)

    def test_admin_viewset_update_validates_window_and_capacity(self):
        self.client_api.force_authenticate(user=self.admin)
        res, _ = create_reservation(
            customer_name="Editable",
            email="edit@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
        )
        url = f"/api/reservations/admin/reservations/{res.pk}/"

        # Past date rejected
        yesterday = timezone.localdate() - timedelta(days=1)
        r_past = self.client_api.patch(url, {"booking_date": yesterday.isoformat()}, format="json")
        self.assertEqual(r_past.status_code, 400)
        self.assertEqual(r_past.json()["code"], "past_datetime")

        # Outside opening hours rejected
        r_hours = self.client_api.patch(url, {"booking_time": "08:00"}, format="json")
        self.assertEqual(r_hours.status_code, 400)
        self.assertEqual(r_hours.json()["code"], "outside_hours")

        # Guests exceeding table capacity rejected
        r_cap = self.client_api.patch(url, {"number_of_guests": 5}, format="json")
        self.assertEqual(r_cap.status_code, 400)
        self.assertEqual(r_cap.json()["code"], "exceeds_capacity")

        # Valid update succeeds
        r_ok = self.client_api.patch(
            url, {"booking_time": "14:00", "number_of_guests": 3}, format="json"
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["booking_time"], "14:00:00")
        self.assertEqual(r_ok.json()["end_time"], "15:30:00")
        self.assertEqual(r_ok.json()["number_of_guests"], 3)


class ReservationWebViewsTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(23, 30)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="W1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        self.staff = User.objects.create_user(
            username="staff2", password="StrongPass!2026", is_staff=True
        )

    def test_web_reservation_rejects_midnight_past_time_and_invalid_phone(self):
        # Midnight overflow
        resp_mid = self.client.post(
            "/reservation/",
            {
                "customer_name": "Late",
                "email": "late@example.com",
                "phone": "9876543210",
                "booking_date": self.tomorrow.isoformat(),
                "booking_time": "23:00",
                "number_of_guests": 2,
            },
        )
        self.assertEqual(resp_mid.status_code, 200)
        self.assertEqual(Reservation.objects.count(), 0)
        self.assertContains(resp_mid, "midnight")

        # Past time today
        today = timezone.localdate()
        now_dt = _aware(today, time(14, 0))
        with patch("reservations.services.timezone.now", return_value=now_dt), patch(
            "reservations.services.timezone.localdate", return_value=today
        ), patch("reservations.services.timezone.localtime", return_value=now_dt):
            resp_past = self.client.post(
                "/reservation/",
                {
                    "customer_name": "Past",
                    "email": "past@example.com",
                    "phone": "9876543210",
                    "booking_date": today.isoformat(),
                    "booking_time": "12:00",
                    "number_of_guests": 2,
                },
            )
            self.assertEqual(resp_past.status_code, 200)
            self.assertEqual(Reservation.objects.count(), 0)

        # Invalid phone
        resp_phone = self.client.post(
            "/reservation/",
            {
                "customer_name": "BadPhone",
                "email": "bad@example.com",
                "phone": "abc",
                "booking_date": self.tomorrow.isoformat(),
                "booking_time": "12:00",
                "number_of_guests": 2,
            },
        )
        self.assertEqual(resp_phone.status_code, 200)
        self.assertEqual(Reservation.objects.count(), 0)

    def test_booking_status_matches_normalized_phone(self):
        res, _ = create_reservation(
            customer_name="WebLookup",
            email="wl@example.com",
            phone="+91 98765-43210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            number_of_guests=2,
        )
        resp = self.client.post(
            "/booking-status/",
            {"reference": res.booking_reference.lower(), "phone": "09876543210"},
        )
        self.assertEqual(resp.context["reservation"], res)
        self.assertContains(resp, "Pending")
        self.assertContains(resp, "Table W1")

    def test_dashboard_reservations_blocks_overlapping_reactivation(self):
        Reservation.objects.create(
            table=self.table,
            customer_name="Active",
            email="active@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(12, 0),
            end_time=time(13, 30),
            number_of_guests=2,
            status=Reservation.Status.CONFIRMED,
        )
        cancelled = Reservation.objects.create(
            table=self.table,
            customer_name="Cancelled",
            email="cancelled@example.com",
            phone="9876543211",
            booking_date=self.tomorrow,
            booking_time=time(12, 30),
            end_time=time(14, 0),
            number_of_guests=2,
            status=Reservation.Status.CANCELLED,
        )
        self.client.force_login(self.staff)
        resp = self.client.post(
            f"/dashboard/reservations/?status=cancelled",
            {"reservation": cancelled.pk, "status": Reservation.Status.CONFIRMED},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("status=cancelled", resp["Location"])
        followed = self.client.get(resp["Location"])
        self.assertContains(followed, "alert-danger")
        cancelled.refresh_from_db()
        self.assertEqual(cancelled.status, Reservation.Status.CANCELLED)


class SqliteImmediateLockTests(TransactionTestCase):
    def test_enter_write_transaction_emits_begin_immediate_on_sqlite(self):
        if connection.vendor != "sqlite":
            self.skipTest("SQLite-specific test")

        executed_sql = []
        original_execute = CursorWrapper.execute

        def spy_execute(cursor_self, sql, params=None):
            executed_sql.append(sql)
            return original_execute(cursor_self, sql, params)

        connection.close()
        with patch.object(CursorWrapper, "execute", spy_execute):
            with _enter_write_transaction():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1")

        self.assertIn("BEGIN IMMEDIATE", executed_sql)
        self.assertIsNone(connection.transaction_mode)


class CancelAPITests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(22, 0)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.cancellation_cutoff_hours = 2
        self.cafe.is_open = True
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="C1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        self.client_api = APIClient()

    def test_cancel_api_valid_and_idempotent_repeat(self):
        res, _ = create_reservation(
            customer_name="API Cancel",
            email="apicancel@example.com",
            phone="+91 98765-43210",
            booking_date=self.tomorrow,
            booking_time=time(18, 0),
            number_of_guests=2,
        )
        before_cutoff = _aware(self.tomorrow, time(12, 0))
        with patch("reservations.services.timezone.now", return_value=before_cutoff):
            first = self.client_api.post(
                "/api/reservations/cancel/",
                {"reference": res.booking_reference, "phone": "09876543210"},
                format="json",
            )
            self.assertEqual(first.status_code, 200)
            self.assertTrue(first.json()["cancelled"])
            self.assertEqual(first.json()["reservation"]["status"], Reservation.Status.CANCELLED)

            second = self.client_api.post(
                "/api/reservations/cancel/",
                {"reference": res.booking_reference, "phone": "98765 43210"},
                format="json",
            )
            self.assertEqual(second.status_code, 200)
            self.assertFalse(second.json()["cancelled"])
            self.assertEqual(second.json()["reservation"]["status"], Reservation.Status.CANCELLED)

    def test_cancel_api_past_cutoff_returns_400(self):
        res, _ = create_reservation(
            customer_name="Late Cancel",
            email="latecancel@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(18, 0),
            number_of_guests=2,
        )
        after_cutoff = _aware(self.tomorrow, time(16, 30))
        with patch("reservations.services.timezone.now", return_value=after_cutoff):
            resp = self.client_api.post(
                "/api/reservations/cancel/",
                {"reference": res.booking_reference, "phone": "9876543210"},
                format="json",
            )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["code"], "cutoff_passed")
        res.refresh_from_db()
        self.assertEqual(res.status, Reservation.Status.PENDING)

    def test_cancel_api_wrong_ref_or_phone_returns_404(self):
        res, _ = create_reservation(
            customer_name="Not Found",
            email="nf@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time=time(18, 0),
            number_of_guests=2,
        )
        r_ref = self.client_api.post(
            "/api/reservations/cancel/",
            {"reference": "CAF-NOPE", "phone": "9876543210"},
            format="json",
        )
        self.assertEqual(r_ref.status_code, 404)
        self.assertEqual(r_ref.json()["code"], "not_found")
        r_phone = self.client_api.post(
            "/api/reservations/cancel/",
            {"reference": res.booking_reference, "phone": "9111111111"},
            format="json",
        )
        self.assertEqual(r_phone.status_code, 404)
        self.assertEqual(r_phone.json()["code"], "not_found")

    def test_cancel_api_missing_fields_returns_400(self):
        resp = self.client_api.post("/api/reservations/cancel/", {"reference": ""}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_cancel_api_non_dict_json_payload_returns_400(self):
        resp = self.client_api.post("/api/reservations/cancel/", [], format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["code"], "invalid_payload")


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="noreply@cafe.test",
    CAFE_NOTIFICATION_EMAIL="owner@cafe.test",
)
class EmailNotificationTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.name = "Roast & Crumb"
        self.cafe.email = "cafe-fallback@cafe.test"
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(22, 0)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.cancellation_cutoff_hours = 2
        self.cafe.is_open = True
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="N1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)

    def test_created_reservation_sends_customer_and_owner_emails(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            res, created = create_reservation(
                customer_name="Email Guest",
                email="guest@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
            )
        self.assertTrue(created)
        self.assertEqual(len(mail.outbox), 2)
        recipients = [m.to[0] for m in mail.outbox]
        self.assertEqual(recipients, ["guest@example.com", "owner@cafe.test"])
        for msg in mail.outbox:
            self.assertIn(res.booking_reference, msg.subject + msg.body)
            self.assertIn("Roast & Crumb", msg.subject + msg.body)
            self.assertIn("N1", msg.body)
            self.assertIn("12:00", msg.body)
            self.assertIn("13:30", msg.body)
            self.assertIn("2", msg.body)

    def test_status_transitions_send_customer_email(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            res, _ = create_reservation(
                customer_name="Status Email",
                email="status@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
            )
        mail.outbox.clear()

        for target_status in (
            Reservation.Status.CONFIRMED,
            Reservation.Status.REJECTED,
            Reservation.Status.COMPLETED,
        ):
            with self.subTest(status=target_status):
                with self.captureOnCommitCallbacks(execute=True):
                    res, changed = update_reservation_status(res, target_status)
                self.assertTrue(changed)
                self.assertEqual(len(mail.outbox), 1)
                self.assertEqual(mail.outbox[0].to, ["status@example.com"])
                self.assertIn(res.booking_reference, mail.outbox[0].subject + mail.outbox[0].body)
                self.assertIn(res.get_status_display(), mail.outbox[0].body)
                mail.outbox.clear()

    def test_customer_cancellation_sends_customer_and_owner_emails(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            res, _ = create_reservation(
                customer_name="Cancel Email",
                email="cancel@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(18, 0),
                number_of_guests=2,
            )
        mail.outbox.clear()

        before_cutoff = _aware(self.tomorrow, time(12, 0))
        with patch("reservations.services.timezone.now", return_value=before_cutoff):
            with self.captureOnCommitCallbacks(execute=True):
                res, changed = cancel_reservation_by_customer(res.booking_reference, "9876543210")

        self.assertTrue(changed)
        self.assertEqual(len(mail.outbox), 2)
        recipients = [m.to[0] for m in mail.outbox]
        self.assertEqual(recipients, ["cancel@example.com", "owner@cafe.test"])
        for msg in mail.outbox:
            self.assertIn(res.booking_reference, msg.subject + msg.body)
            self.assertIn("Cancelled", msg.subject + msg.body)

    def test_rolled_back_transaction_sends_zero_emails(self):
        from django.core import mail
        from django.db import transaction

        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    create_reservation(
                        customer_name="Rollback Guest",
                        email="rollback@example.com",
                        phone="9876543210",
                        booking_date=self.tomorrow,
                        booking_time=time(12, 0),
                        number_of_guests=2,
                    )
                    raise RuntimeError("boom")

        self.assertEqual(Reservation.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_idempotent_replay_sends_no_extra_emails(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            r1, c1 = create_reservation(
                customer_name="Idem Mail",
                email="idem@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
                idempotency_key="mail-idem-1",
            )
            r2, c2 = create_reservation(
                customer_name="Idem Mail",
                email="idem@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
                idempotency_key="mail-idem-1",
            )
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(r1.pk, r2.pk)
        self.assertEqual(len(mail.outbox), 2)

    def test_duplicate_update_status_sends_no_extra_emails(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            res, _ = create_reservation(
                customer_name="Dup Status Mail",
                email="dupstatus@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
            )
        mail.outbox.clear()

        with self.captureOnCommitCallbacks(execute=True):
            res, changed1 = update_reservation_status(res, Reservation.Status.CONFIRMED)
        self.assertTrue(changed1)
        self.assertEqual(len(mail.outbox), 1)

        with self.captureOnCommitCallbacks(execute=True):
            res, changed2 = update_reservation_status(res, Reservation.Status.CONFIRMED)
        self.assertFalse(changed2)
        self.assertEqual(len(mail.outbox), 1)

    def test_duplicate_update_reservation_same_status_sends_no_extra_emails(self):
        from django.core import mail
        from reservations.services import update_reservation

        with self.captureOnCommitCallbacks(execute=True):
            res, _ = create_reservation(
                customer_name="Update Same",
                email="updatesame@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(12, 0),
                number_of_guests=2,
            )
        mail.outbox.clear()

        with self.captureOnCommitCallbacks(execute=True):
            updated = update_reservation(res.pk, {"status": Reservation.Status.PENDING, "number_of_guests": 3})
        self.assertEqual(updated.number_of_guests, 3)
        self.assertEqual(len(mail.outbox), 0)

        with self.captureOnCommitCallbacks(execute=True):
            updated2 = update_reservation(res.pk, {"status": Reservation.Status.CONFIRMED})
        self.assertEqual(updated2.status, Reservation.Status.CONFIRMED)
        self.assertEqual(len(mail.outbox), 1)

    def test_duplicate_customer_cancel_sends_no_extra_emails(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            res, _ = create_reservation(
                customer_name="Dup Cancel",
                email="dupcancel@example.com",
                phone="9876543210",
                booking_date=self.tomorrow,
                booking_time=time(18, 0),
                number_of_guests=2,
            )
        mail.outbox.clear()

        before_cutoff = _aware(self.tomorrow, time(12, 0))
        with patch("reservations.services.timezone.now", return_value=before_cutoff):
            with self.captureOnCommitCallbacks(execute=True):
                _, changed1 = cancel_reservation_by_customer(res.booking_reference, "9876543210")
            self.assertTrue(changed1)
            self.assertEqual(len(mail.outbox), 2)

            with self.captureOnCommitCallbacks(execute=True):
                _, changed2 = cancel_reservation_by_customer(res.booking_reference, "9876543210")
            self.assertFalse(changed2)
            self.assertEqual(len(mail.outbox), 2)

    def test_smtp_exception_logs_error_and_booking_remains_saved(self):
        from smtplib import SMTPException

        with patch("reservations.notifications.send_mail", side_effect=SMTPException("SMTP down")):
            with self.assertLogs("reservations.notifications", level="ERROR") as log_ctx:
                with self.captureOnCommitCallbacks(execute=True):
                    res, created = create_reservation(
                        customer_name="SMTP Fail",
                        email="smtpfail@example.com",
                        phone="9876543210",
                        booking_date=self.tomorrow,
                        booking_time=time(12, 0),
                        number_of_guests=2,
                    )
        self.assertTrue(created)
        self.assertTrue(Reservation.objects.filter(pk=res.pk).exists())
        self.assertTrue(any("Failed to send reservation email" in msg for msg in log_ctx.output))


class ReservationFilterAndConstraintTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.client_api = APIClient()
        self.admin = User.objects.create_superuser(
            username="resfilteradmin",
            email="resfilteradmin@example.com",
            password="StrongPass!2026",
        )
        self.client_api.force_authenticate(user=self.admin)
        self.t1 = CafeTable.objects.create(table_number="F1", capacity=4, is_active=True)
        self.t2 = CafeTable.objects.create(table_number="F2", capacity=4, is_active=False)
        self.day1 = timezone.localdate() + timedelta(days=1)
        self.day2 = timezone.localdate() + timedelta(days=2)

        Reservation.objects.create(
            table=self.t1,
            customer_name="Confirmed One",
            email="c1@example.com",
            phone="9876543210",
            booking_date=self.day1,
            booking_time=time(12, 0),
            end_time=time(13, 30),
            number_of_guests=2,
            status=Reservation.Status.CONFIRMED,
        )
        Reservation.objects.create(
            table=self.t1,
            customer_name="Pending One",
            email="p1@example.com",
            phone="9876543211",
            booking_date=self.day2,
            booking_time=time(14, 0),
            end_time=time(15, 30),
            number_of_guests=2,
            status=Reservation.Status.PENDING,
        )
        Reservation.objects.create(
            table=self.t2,
            customer_name="Confirmed Two",
            email="c2@example.com",
            phone="9876543212",
            booking_date=self.day1,
            booking_time=time(16, 0),
            end_time=time(17, 30),
            number_of_guests=3,
            status=Reservation.Status.CONFIRMED,
        )

    def test_admin_reservations_filter_by_status_date_and_table(self):
        r_status = self.client_api.get(
            "/api/reservations/admin/reservations/?status=confirmed"
        )
        self.assertEqual(r_status.status_code, 200)
        self.assertEqual(r_status.json()["count"], 2)

        r_date = self.client_api.get(
            f"/api/reservations/admin/reservations/?booking_date={self.day2.isoformat()}"
        )
        self.assertEqual(r_date.status_code, 200)
        self.assertEqual(r_date.json()["count"], 1)
        self.assertEqual(r_date.json()["results"][0]["customer_name"], "Pending One")

        r_table = self.client_api.get(
            f"/api/reservations/admin/reservations/?table={self.t2.pk}"
        )
        self.assertEqual(r_table.status_code, 200)
        self.assertEqual(r_table.json()["count"], 1)
        self.assertEqual(r_table.json()["results"][0]["customer_name"], "Confirmed Two")

    def test_admin_tables_filter_by_is_active(self):
        resp = self.client_api.get("/api/reservations/admin/tables/?is_active=false")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)
        self.assertEqual(resp.json()["results"][0]["table_number"], "F2")

    def test_reservation_db_check_constraints_raise_integrity_error(self):
        from django.db import transaction

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Reservation.objects.create(
                    table=self.t1,
                    customer_name="Bad Window",
                    email="bw@example.com",
                    phone="+919876543299",
                    booking_date=self.day1,
                    booking_time=time(14, 0),
                    end_time=time(14, 0),
                    number_of_guests=2,
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Reservation.objects.create(
                    table=self.t1,
                    customer_name="Zero Guests",
                    email="zg@example.com",
                    phone="+919876543298",
                    booking_date=self.day1,
                    booking_time=time(18, 0),
                    end_time=time(19, 30),
                    number_of_guests=0,
                )


class ThrottlingAPITests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(22, 0)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="TH1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        self.client_api = APIClient()

    def test_reservation_create_api_throttled_on_11th_request(self):
        payload = {
            "customer_name": "Throttle Guest",
            "email": "throttle@example.com",
            "phone": "not-a-phone",
            "booking_date": self.tomorrow.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
        }
        for i in range(10):
            resp = self.client_api.post("/api/reservations/", payload, format="json")
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on request {i + 1}")
        blocked = self.client_api.post("/api/reservations/", payload, format="json")
        self.assertEqual(blocked.status_code, 429)

    def test_reservation_cancel_api_throttled_on_16th_request(self):
        payload = {"reference": "CAF-NOPE", "phone": "9876543210"}
        for i in range(15):
            resp = self.client_api.post("/api/reservations/cancel/", payload, format="json")
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on request {i + 1}")
        blocked = self.client_api.post("/api/reservations/cancel/", payload, format="json")
        self.assertEqual(blocked.status_code, 429)

    def test_xff_spoofing_does_not_bypass_reservation_create_throttle(self):
        payload = {
            "customer_name": "Spoof Guest",
            "email": "spoof@example.com",
            "phone": "not-a-phone",
            "booking_date": self.tomorrow.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
        }
        for i in range(10):
            resp = self.client_api.post(
                "/api/reservations/",
                payload,
                format="json",
                HTTP_X_FORWARDED_FOR=f"198.51.100.{i + 1}",
            )
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on request {i + 1}")
        blocked = self.client_api.post(
            "/api/reservations/",
            payload,
            format="json",
            HTTP_X_FORWARDED_FOR="203.0.113.99",
        )
        self.assertEqual(blocked.status_code, 429)


class FinalReviewReservationRegressionTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = time(9, 0)
        self.cafe.closing_time = time(22, 0)
        self.cafe.reservation_duration_minutes = 90
        self.cafe.is_open = True
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="R1", capacity=4)
        self.staff = User.objects.create_user(
            username="final_staff", password="StrongPass!2026", is_staff=True
        )

    def test_availability_api_rejects_huge_guests_without_500(self):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        for bad_guests in ("0", "-5", "32768", str(10**25)):
            with self.subTest(guests=bad_guests):
                resp = self.client.get(
                    f"/api/reservations/availability/?date={tomorrow}&time=12:00&guests={bad_guests}"
                )
                self.assertEqual(resp.status_code, 400)

    def test_update_reservation_allows_pending_to_confirmed_when_closed_or_past_start(self):
        today = timezone.localdate()
        res = Reservation.objects.create(
            customer_name="Past Pending",
            email="past@example.com",
            phone="9876543210",
            booking_date=today - timedelta(days=1),
            booking_time=time(12, 0),
            end_time=time(13, 30),
            number_of_guests=2,
            table=self.table,
            status=Reservation.Status.PENDING,
        )
        self.cafe.is_open = False
        self.cafe.save()

        self.client.force_login(self.staff)
        resp = self.client.patch(
            f"/api/reservations/admin/reservations/{res.pk}/",
            {"status": "confirmed"},
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        res.refresh_from_db()
        self.assertEqual(res.status, Reservation.Status.CONFIRMED)

    def test_notification_sanitizes_subject_newlines_and_logs_recipient_type(self):
        from django.core import mail
        from smtplib import SMTPException
        from reservations.notifications import (
            send_contact_inquiry_notification,
            send_reservation_notification,
        )
        from core.models import ContactInquiry

        tomorrow = timezone.localdate() + timedelta(days=1)
        res = Reservation.objects.create(
            customer_name="NL Guest",
            email="nl@example.com",
            phone="9876543210",
            booking_date=tomorrow,
            booking_time=time(12, 0),
            end_time=time(13, 30),
            number_of_guests=2,
            table=self.table,
        )
        inq = ContactInquiry.objects.create(
            name="Alice",
            email="alice@example.com",
            subject="Hello\r\nWorld",
            message="Testing line breaks.",
        )
        with override_settings(
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
            CAFE_NOTIFICATION_EMAIL="owner@cafe.test",
        ):
            ok = send_contact_inquiry_notification(inq)
            self.assertTrue(ok)
            self.assertNotIn("\r", mail.outbox[0].subject)
            self.assertNotIn("\n", mail.outbox[0].subject)

            with patch("reservations.notifications.send_mail", side_effect=SMTPException("down")):
                with self.assertLogs("reservations.notifications", level="ERROR") as cm:
                    send_reservation_notification(res, "created")
                self.assertEqual(cm.records[0].recipient_type, "customer")
                self.assertEqual(cm.records[1].recipient_type, "owner")


