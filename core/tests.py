from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.contrib.auth import get_user
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta

from .models import CafeSettings
from announcements.models import Announcement
from menu.models import Category, MenuItem
from offers.models import Offer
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


class SeedDemoCommandTests(TestCase):
    def test_seed_demo_populates_expected_records_and_reminds_superuser(self):
        stdout = StringIO()
        call_command("seed_demo", stdout=stdout)

        settings = CafeSettings.load()
        self.assertTrue(settings.name and settings.name != "Cafe")
        self.assertTrue(settings.description)
        self.assertTrue(settings.address)
        self.assertTrue(settings.phone)
        self.assertTrue(settings.email)
        self.assertTrue(settings.is_open)
        self.assertEqual(settings.reservation_duration_minutes, 90)

        self.assertEqual(Category.objects.count(), 4)
        self.assertEqual(MenuItem.objects.count(), 10)
        self.assertEqual(MenuItem.objects.filter(is_available=True).count(), 10)
        self.assertGreaterEqual(MenuItem.objects.filter(is_featured=True).count(), 4)

        self.assertEqual(Offer.objects.count(), 2)
        self.assertTrue(all(offer.is_current for offer in Offer.objects.all()))
        discount_types = set(Offer.objects.values_list("discount_type", flat=True))
        self.assertEqual(
            discount_types,
            {Offer.DiscountType.PERCENTAGE, Offer.DiscountType.FIXED},
        )

        self.assertEqual(Announcement.objects.count(), 2)
        self.assertTrue(all(ann.is_current for ann in Announcement.objects.all()))

        table_numbers = list(
            CafeTable.objects.order_by("table_number").values_list("table_number", flat=True)
        )
        self.assertEqual(table_numbers, ["T1", "T2", "T3", "T4", "T5", "T6"])
        self.assertEqual(CafeTable.objects.filter(is_active=True).count(), 6)

        self.assertIn("createsuperuser", stdout.getvalue())

    def test_seed_demo_is_idempotent(self):
        call_command("seed_demo", stdout=StringIO())
        call_command("seed_demo", stdout=StringIO())

        self.assertEqual(CafeSettings.objects.count(), 1)
        self.assertEqual(Category.objects.count(), 4)
        self.assertEqual(MenuItem.objects.count(), 10)
        self.assertEqual(Offer.objects.count(), 2)
        self.assertEqual(Announcement.objects.count(), 2)
        self.assertEqual(CafeTable.objects.count(), 6)

    def test_seed_demo_preserves_customized_cafe_settings(self):
        CafeSettings.objects.create(
            pk=1,
            name="My Real Cafe",
            description="Existing description",
            address="123 Main St",
            phone="+91 9876543210",
            email="hello@myrealcafe.example",
        )

        call_command("seed_demo", stdout=StringIO())

        settings = CafeSettings.load()
        self.assertEqual(settings.name, "My Real Cafe")
        self.assertEqual(settings.description, "Existing description")
        self.assertEqual(settings.address, "123 Main St")
        self.assertEqual(settings.phone, "+91 9876543210")
        self.assertEqual(settings.email, "hello@myrealcafe.example")

    def test_seed_demo_handles_existing_duplicate_offers_and_announcements(self):
        today = timezone.localdate()
        now = timezone.now()
        for _ in range(2):
            Offer.objects.create(
                name="Morning Brew 15% Off",
                description="Existing offer",
                discount_type=Offer.DiscountType.PERCENTAGE,
                discount_value="15.00",
                start_date=today,
                expiry_date=today + timedelta(days=10),
                is_active=True,
            )
            Announcement.objects.create(
                title="Seasonal Single-Origin Pour Over",
                message="Existing announcement",
                publish_at=now - timedelta(hours=1),
                expiry_at=now + timedelta(days=10),
                is_active=True,
            )

        call_command("seed_demo", stdout=StringIO())

        self.assertEqual(Offer.objects.filter(name="Morning Brew 15% Off").count(), 2)
        self.assertEqual(Offer.objects.count(), 3)
        self.assertEqual(
            Announcement.objects.filter(title="Seasonal Single-Origin Pour Over").count(),
            2,
        )
        self.assertEqual(Announcement.objects.count(), 3)


class Milestone1Tests(TestCase):
    def setUp(self):
        CafeSettings.load()
        self.category = Category.objects.create(name="Coffee")
        self.available_item = MenuItem.objects.create(
            category=self.category,
            name="Available Latte",
            price="150",
            is_available=True,
        )
        self.unavailable_item = MenuItem.objects.create(
            category=self.category,
            name="Sold Out Mocha",
            price="180",
            is_available=False,
        )
        self.table = CafeTable.objects.create(table_number="M1", capacity=4)
        self.booking_date = timezone.localdate() + timedelta(days=1)
        self.reservation = Reservation.objects.create(
            table=self.table,
            customer_name="Jane Doe",
            email="jane@example.com",
            phone="9876543210",
            booking_date=self.booking_date,
            booking_time="12:00",
            end_time="13:30",
            number_of_guests=2,
            status=Reservation.Status.PENDING,
        )
        self.staff_user = User.objects.create_user(
            username="m1staff", password="StrongPass!2026", is_staff=True
        )
        self.regular_user = User.objects.create_user(
            username="m1user", password="StrongPass!2026", is_staff=False
        )

    def test_menu_invalid_category_non_numeric_returns_200(self):
        response = self.client.get("/menu/?category=abc")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Available Latte")

    def test_menu_invalid_category_negative_returns_200(self):
        response = self.client.get("/menu/?category=-1")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Available Latte")

    def test_menu_hides_unavailable_items(self):
        response = self.client.get("/menu/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Available Latte")
        self.assertNotContains(response, "Sold Out Mocha")

    def test_dashboard_reservations_invalid_date_returns_200_with_danger_alert(self):
        self.client.force_login(self.staff_user)
        response = self.client.get("/dashboard/reservations/?date=bad-date")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "alert-danger")
        self.assertContains(response, "Invalid date filter ignored.")

    def test_dashboard_reservations_post_invalid_pk_redirects_with_danger_alert(self):
        self.client.force_login(self.staff_user)
        response = self.client.post(
            "/dashboard/reservations/",
            {"reservation": "abc", "status": Reservation.Status.CONFIRMED},
        )
        self.assertEqual(response.status_code, 302)
        followed = self.client.get(response["Location"])
        self.assertContains(followed, "alert-danger")
        self.assertContains(followed, "Invalid reservation ID.")

    def test_dashboard_reservations_post_invalid_status_redirects_with_danger_alert(self):
        self.client.force_login(self.staff_user)
        response = self.client.post(
            "/dashboard/reservations/",
            {"reservation": self.reservation.pk, "status": "bogus"},
        )
        self.assertEqual(response.status_code, 302)
        followed = self.client.get(response["Location"])
        self.assertContains(followed, "alert-danger")
        self.assertContains(followed, "Invalid reservation status.")

    def test_dashboard_reservations_post_preserves_filter_query_params(self):
        self.client.force_login(self.staff_user)
        date_str = self.booking_date.isoformat()
        response = self.client.post(
            f"/dashboard/reservations/?date={date_str}&status=pending",
            {"reservation": self.reservation.pk, "status": Reservation.Status.CONFIRMED},
        )
        self.assertEqual(response.status_code, 302)
        location = response["Location"]
        self.assertIn(f"date={date_str}", location)
        self.assertIn("status=pending", location)

    def test_booking_status_failed_lookup_renders_alert_danger_not_error(self):
        response = self.client.post(
            "/booking-status/",
            {"reference": "NOPE123", "phone": "0000000000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "alert-danger")
        self.assertNotContains(response, "alert-error")

    def test_non_staff_authenticated_user_redirected_with_message(self):
        self.client.force_login(self.regular_user)
        response = self.client.get("/dashboard/")
        self.assertRedirects(
            response,
            "/dashboard/login/?next=/dashboard/",
            fetch_redirect_response=False,
        )
        followed = self.client.get(response["Location"])
        self.assertEqual(followed.status_code, 200)
        self.assertContains(followed, "alert-danger")
        self.assertContains(followed, "Staff access is required to view the dashboard.")
