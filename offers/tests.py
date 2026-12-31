from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Offer


class OfferValidationTests(TestCase):
    def setUp(self):
        self.client_api = APIClient()
        self.admin = User.objects.create_superuser(
            username="offeradmin",
            email="offeradmin@example.com",
            password="StrongPass!2026",
        )
        self.client_api.force_authenticate(user=self.admin)
        self.today = timezone.localdate()

    def test_api_creates_valid_offer(self):
        resp = self.client_api.post(
            "/api/offers/admin/offers/",
            {
                "name": "Morning Brew",
                "description": "15% off before noon",
                "discount_type": Offer.DiscountType.PERCENTAGE,
                "discount_value": "15.00",
                "start_date": self.today.isoformat(),
                "expiry_date": (self.today + timedelta(days=7)).isoformat(),
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Offer.objects.count(), 1)

    def test_api_rejects_expiry_before_start(self):
        resp = self.client_api.post(
            "/api/offers/admin/offers/",
            {
                "name": "Backwards Offer",
                "discount_type": Offer.DiscountType.FIXED,
                "discount_value": "50.00",
                "start_date": self.today.isoformat(),
                "expiry_date": (self.today - timedelta(days=1)).isoformat(),
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("expiry_date", resp.json())

    def test_api_rejects_percentage_over_100(self):
        resp = self.client_api.post(
            "/api/offers/admin/offers/",
            {
                "name": "Too Good Offer",
                "discount_type": Offer.DiscountType.PERCENTAGE,
                "discount_value": "120.00",
                "start_date": self.today.isoformat(),
                "expiry_date": (self.today + timedelta(days=7)).isoformat(),
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("discount_value", resp.json())

    def test_api_partial_patch_rejects_invalid_dates_and_percentage(self):
        offer = Offer.objects.create(
            name="Valid Offer",
            discount_type=Offer.DiscountType.PERCENTAGE,
            discount_value=Decimal("20.00"),
            start_date=self.today,
            expiry_date=self.today + timedelta(days=5),
            is_active=True,
        )
        url = f"/api/offers/admin/offers/{offer.pk}/"

        bad_date = self.client_api.patch(
            url,
            {"expiry_date": (self.today - timedelta(days=1)).isoformat()},
            format="json",
        )
        self.assertEqual(bad_date.status_code, 400)
        self.assertIn("expiry_date", bad_date.json())

        bad_pct = self.client_api.patch(
            url,
            {"discount_value": "150.00"},
            format="json",
        )
        self.assertEqual(bad_pct.status_code, 400)
        self.assertIn("discount_value", bad_pct.json())

        bad_type = self.client_api.patch(
            url,
            {"discount_type": Offer.DiscountType.FIXED, "discount_value": "150.00"},
            format="json",
        )
        self.assertEqual(bad_type.status_code, 200)

        switch_back = self.client_api.patch(
            url,
            {"discount_type": Offer.DiscountType.PERCENTAGE},
            format="json",
        )
        self.assertEqual(switch_back.status_code, 400)
        self.assertIn("discount_value", switch_back.json())

    def test_db_check_constraints_raise_integrity_error(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Offer.objects.create(
                    name="Bad Dates",
                    discount_type=Offer.DiscountType.FIXED,
                    discount_value=Decimal("10.00"),
                    start_date=self.today,
                    expiry_date=self.today - timedelta(days=1),
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Offer.objects.create(
                    name="Negative Discount",
                    discount_type=Offer.DiscountType.FIXED,
                    discount_value=Decimal("-5.00"),
                    start_date=self.today,
                    expiry_date=self.today + timedelta(days=1),
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Offer.objects.create(
                    name="Over 100 Pct",
                    discount_type=Offer.DiscountType.PERCENTAGE,
                    discount_value=Decimal("100.01"),
                    start_date=self.today,
                    expiry_date=self.today + timedelta(days=1),
                )


class PublicOfferFlowTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_superuser(
            username="offerflowadmin",
            email="offerflowadmin@example.com",
            password="StrongPass!2026",
        )
        self.client.force_login(self.admin)
        self.public_api = APIClient()
        self.admin_api = APIClient()
        self.admin_api.force_authenticate(user=self.admin)

    def _public_offer_names(self):
        response = self.public_api.get("/api/offers/")
        self.assertEqual(response.status_code, 200)
        return [offer["name"] for offer in response.data["results"]]

    def _assert_customer_visibility(self, name, *, visible):
        self.assertEqual(name in self._public_offer_names(), visible)
        for path in ("/", "/offers/"):
            with self.subTest(path=path, name=name):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                if visible:
                    self.assertContains(response, name)
                else:
                    self.assertNotContains(response, name)

    def test_dashboard_offer_lifecycle_is_reflected_on_customer_site_and_api(self):
        offer_data = {
            "name": "Dashboard Launch Offer",
            "description": "A current customer promotion",
            "discount_type": Offer.DiscountType.PERCENTAGE,
            "discount_value": "15.00",
            "start_date": self.today.isoformat(),
            "expiry_date": (self.today + timedelta(days=7)).isoformat(),
            "is_active": "on",
        }
        created = self.client.post("/dashboard/offers/", offer_data)
        self.assertRedirects(created, "/dashboard/offers/")

        offer = Offer.objects.get(name="Dashboard Launch Offer")
        self.assertTrue(offer.is_active)
        self._assert_customer_visibility(offer.name, visible=True)

        offer_data["name"] = "Updated Dashboard Offer"
        offer_data["description"] = "Updated customer promotion"
        updated = self.client.post(
            f"/dashboard/offers/{offer.pk}/",
            offer_data,
        )
        self.assertRedirects(updated, "/dashboard/offers/")
        offer.refresh_from_db()
        self._assert_customer_visibility("Dashboard Launch Offer", visible=False)
        self._assert_customer_visibility("Updated Dashboard Offer", visible=True)

        offer_data.pop("is_active")
        deactivated = self.client.post(
            f"/dashboard/offers/{offer.pk}/",
            offer_data,
        )
        self.assertRedirects(deactivated, "/dashboard/offers/")
        self._assert_customer_visibility("Updated Dashboard Offer", visible=False)

        deleted = self.admin_api.delete(f"/api/offers/admin/offers/{offer.pk}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(Offer.objects.filter(pk=offer.pk).exists())
        self._assert_customer_visibility("Updated Dashboard Offer", visible=False)

    def test_public_api_and_customer_pages_only_show_active_offers_in_date_window(self):
        current = Offer.objects.create(
            name="Current Offer",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("25.00"),
            start_date=self.today,
            expiry_date=self.today,
            is_active=True,
        )
        Offer.objects.create(
            name="Future Offer",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("25.00"),
            start_date=self.today + timedelta(days=1),
            expiry_date=self.today + timedelta(days=2),
            is_active=True,
        )
        Offer.objects.create(
            name="Expired Offer",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("25.00"),
            start_date=self.today - timedelta(days=2),
            expiry_date=self.today - timedelta(days=1),
            is_active=True,
        )
        Offer.objects.create(
            name="Inactive Offer",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("25.00"),
            start_date=self.today,
            expiry_date=self.today + timedelta(days=1),
            is_active=False,
        )

        active_response = self.public_api.get("/api/offers/active/")
        self.assertEqual(active_response.status_code, 200)
        self.assertEqual(
            [offer["name"] for offer in active_response.data["results"]],
            [current.name],
        )
        self._assert_customer_visibility("Current Offer", visible=True)
        for name in ("Future Offer", "Expired Offer", "Inactive Offer"):
            self._assert_customer_visibility(name, visible=False)


class OfferExactDatetimeLifecycleTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.today = timezone.localdate()
        self.admin = User.objects.create_superuser(
            username="offerdatetimeadmin",
            email="offerdatetimeadmin@example.com",
            password="StrongPass!2026",
        )
        self.api = APIClient()
        self.api.force_authenticate(user=self.admin)

    def test_exact_start_expiry_boundaries_and_statuses(self):
        from datetime import time

        start = timezone.localtime(self.now).replace(second=0, microsecond=0)
        offer = Offer.objects.create(
            name="Midnight Campaign",
            discount_type=Offer.DiscountType.PERCENTAGE,
            discount_value=Decimal("50.00"),
            start_date=start.date(),
            start_time=start.time(),
            expiry_date=(start + timedelta(hours=1)).date(),
            expiry_time=(start + timedelta(hours=1)).time().replace(second=0, microsecond=0),
            is_active=True,
        )

        before_start = start - timedelta(microseconds=1)
        self.assertEqual(offer.get_lifecycle_status(before_start), Offer.LifecycleStatus.UPCOMING)
        self.assertFalse(offer.is_available_at(before_start))

        at_start = start
        self.assertEqual(offer.get_lifecycle_status(at_start), Offer.LifecycleStatus.ACTIVE)
        self.assertTrue(offer.is_available_at(at_start))

        before_expiry = offer.expiry_datetime - timedelta(microseconds=1)
        self.assertTrue(offer.is_available_at(before_expiry))

        at_expiry = offer.expiry_datetime
        self.assertEqual(offer.get_lifecycle_status(at_expiry), Offer.LifecycleStatus.EXPIRED)
        self.assertFalse(offer.is_available_at(at_expiry))

    def test_inactive_offer_is_inactive_regardless_of_dates(self):
        offer = Offer.objects.create(
            name="Hidden Campaign",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("100.00"),
            start_date=self.today,
            start_time=self.now.time(),
            expiry_date=self.today + timedelta(days=1),
            expiry_time=self.now.time(),
            is_active=False,
        )
        self.assertEqual(offer.get_lifecycle_status(self.now), Offer.LifecycleStatus.INACTIVE)
        self.assertFalse(offer.is_available_at(self.now))

    def test_expiry_must_be_later_than_start(self):
        start = timezone.now()
        response = self.api.post(
            "/api/offers/admin/offers/",
            {
                "name": "Invalid Range",
                "description": "",
                "discount_type": Offer.DiscountType.PERCENTAGE,
                "discount_value": "20.00",
                "start_date": start.date().isoformat(),
                "start_time": start.time().isoformat(),
                "expiry_date": start.date().isoformat(),
                "expiry_time": start.time().isoformat(),
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("expiry_date", response.json())


class OfferCurrentlyActiveQueryTests(TestCase):
    def setUp(self):
        from datetime import date, time

        self.tz = timezone.get_current_timezone()
        self.same_day_offer = Offer.objects.create(
            name="Same Day Lunch",
            discount_type=Offer.DiscountType.PERCENTAGE,
            discount_value=Decimal("10.00"),
            start_date=date(2026, 12, 31),
            start_time=time(10, 0),
            expiry_date=date(2026, 12, 31),
            expiry_time=time(14, 0),
            is_active=True,
        )
        self.multi_day_offer = Offer.objects.create(
            name="Multi Day Festival",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("50.00"),
            start_date=date(2026, 12, 20),
            start_time=time(12, 0),
            expiry_date=date(2026, 12, 22),
            expiry_time=time(11, 0),
            is_active=True,
        )
        self.inactive_offer = Offer.objects.create(
            name="Inactive Same Day",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("25.00"),
            start_date=date(2026, 12, 31),
            start_time=time(9, 0),
            expiry_date=date(2026, 12, 31),
            expiry_time=time(18, 0),
            is_active=False,
        )

    def _aware(self, year, month, day, hour, minute, second=0, microsecond=0):
        from datetime import datetime

        return timezone.make_aware(
            datetime(year, month, day, hour, minute, second, microsecond),
            self.tz,
        )

    def test_currently_active_qs_uses_single_sql_query(self):
        at = self._aware(2026, 12, 31, 11, 0)
        with self.assertNumQueries(1):
            active = list(Offer.currently_active_qs(at=at))
        self.assertEqual([offer.pk for offer in active], [self.same_day_offer.pk])

    def test_same_day_boundaries(self):
        cases = [
            (self._aware(2026, 12, 31, 9, 59, 59, 999999), []),
            (self._aware(2026, 12, 31, 10, 0), [self.same_day_offer.pk]),
            (self._aware(2026, 12, 31, 13, 59, 59, 999999), [self.same_day_offer.pk]),
            (self._aware(2026, 12, 31, 14, 0), []),
        ]
        for at, expected_pks in cases:
            with self.subTest(at=at):
                self.assertEqual(
                    [offer.pk for offer in Offer.currently_active_qs(at=at)],
                    expected_pks,
                )

    def test_multi_day_boundaries(self):
        cases = [
            (self._aware(2026, 12, 20, 11, 59, 59, 999999), []),
            (self._aware(2026, 12, 20, 12, 0), [self.multi_day_offer.pk]),
            # Middle date outside start_time..expiry_time window (11:00..12:00)
            (self._aware(2026, 12, 21, 11, 30), [self.multi_day_offer.pk]),
            (self._aware(2026, 12, 21, 0, 0), [self.multi_day_offer.pk]),
            (self._aware(2026, 12, 22, 10, 59, 59, 999999), [self.multi_day_offer.pk]),
            (self._aware(2026, 12, 22, 11, 0), []),
        ]
        for at, expected_pks in cases:
            with self.subTest(at=at):
                self.assertEqual(
                    [offer.pk for offer in Offer.currently_active_qs(at=at)],
                    expected_pks,
                )

    def test_inactive_offer_excluded_inside_window(self):
        at = self._aware(2026, 12, 31, 12, 0)
        active_pks = [offer.pk for offer in Offer.currently_active_qs(at=at)]
        self.assertNotIn(self.inactive_offer.pk, active_pks)

    def test_naive_and_utc_datetimes_use_current_timezone(self):
        from datetime import datetime, timezone as dt_timezone

        # 10:00 naive -> treated as 10:00 Asia/Kolkata (active)
        naive_at = datetime(2026, 12, 31, 10, 0)
        self.assertEqual(
            [offer.pk for offer in Offer.currently_active_qs(at=naive_at)],
            [self.same_day_offer.pk],
        )

        # 05:00 UTC -> 10:30 Asia/Kolkata (active)
        utc_at = datetime(2026, 12, 31, 5, 0, tzinfo=dt_timezone.utc)
        self.assertEqual(
            [offer.pk for offer in Offer.currently_active_qs(at=utc_at)],
            [self.same_day_offer.pk],
        )
