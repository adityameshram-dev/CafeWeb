from django.test import TestCase
from django.contrib.auth import get_user
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta

from .models import CafeSettings
from menu.models import Category, MenuItem
from reservations.models import CafeTable, Reservation


class HealthCheckTests(TestCase):
    def test_health_check(self):
        response = self.client.get("/api/health/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "message": "Cafe backend is running",
            },
        )

    def test_admin_login_page(self):
        response = self.client.get("/admin/login/")

        self.assertEqual(response.status_code, 200)


class WebsiteAndReservationTests(TestCase):
    def setUp(self):
        CafeSettings.load()
        self.category = Category.objects.create(name="Coffee")
        MenuItem.objects.create(category=self.category, name="Espresso", price="120")
        self.table = CafeTable.objects.create(table_number="A1", capacity=4)

    def test_customer_pages_load(self):
        for url in (
            "/", "/about/", "/menu/", "/offers/",
            "/announcements/", "/reservation/",
            "/booking-status/", "/contact/",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_successful_reservation_and_status_lookup(self):
        booking_date = timezone.localdate() + timedelta(days=1)
        response = self.client.post("/api/reservations/", {
            "customer_name": "Test Customer",
            "email": "test@example.com",
            "phone": "9999999999",
            "booking_date": booking_date.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
            "special_requests": "",
        }, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        reference = response.json()["booking_reference"]
        self.assertTrue(Reservation.objects.filter(booking_reference=reference).exists())

        lookup = self.client.post("/booking-status/", {
            "reference": reference,
            "phone": "9999999999",
        })
        self.assertContains(lookup, "Pending")

    def test_overlapping_pending_reservation_is_rejected(self):
        booking_date = timezone.localdate() + timedelta(days=1)
        data = {
            "customer_name": "Test Customer",
            "email": "test@example.com",
            "phone": "9999999999",
            "booking_date": booking_date.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
            "special_requests": "",
        }
        first = self.client.post("/api/reservations/", data, content_type="application/json")
        second = self.client.post("/api/reservations/", data, content_type="application/json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 409)

    def test_dashboard_requires_staff(self):
        response = self.client.get("/dashboard/")
        self.assertEqual(response.status_code, 302)

        user = User.objects.create_user(username="staff", password="StrongPass!2026", is_staff=True)
        self.client.login(username="staff", password="StrongPass!2026")
        response = self.client.get("/dashboard/")
        self.assertEqual(response.status_code, 200)

    def test_public_api_denies_modification(self):
        response = self.client.post("/api/menu/admin/categories/", {"name": "Unauthorized"})
        self.assertIn(response.status_code, (401, 403))
