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
