from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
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


class Milestone3DashboardTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.staff_user = User.objects.create_user(
            username="m3staff", password="StrongPass!2026", is_staff=True
        )
        self.table = CafeTable.objects.create(table_number="D1", capacity=4)
        self.booking_date = timezone.localdate() + timedelta(days=2)

    def test_categories_requires_staff(self):
        response = self.client.get("/dashboard/categories/")
        self.assertEqual(response.status_code, 302)

    def test_categories_crud_and_protected_delete(self):
        self.client.force_login(self.staff_user)

        # Sidebar link present
        dash = self.client.get("/dashboard/")
        self.assertContains(dash, 'href="/dashboard/categories/"')
        self.assertContains(dash, "Categories")

        # Create
        create_resp = self.client.post("/dashboard/categories/", {
            "name": "Pastries",
            "description": "Fresh baked goods",
            "display_order": 2,
            "is_active": True,
        })
        self.assertEqual(create_resp.status_code, 302)
        self.assertTrue(Category.objects.filter(name="Pastries").exists())
        cat = Category.objects.get(name="Pastries")

        # List shows created category
        list_resp = self.client.get("/dashboard/categories/")
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, "Pastries")

        # Edit
        edit_resp = self.client.post(f"/dashboard/categories/{cat.pk}/", {
            "name": "Artisan Pastries",
            "description": "Updated desc",
            "display_order": 1,
            "is_active": True,
        })
        self.assertEqual(edit_resp.status_code, 302)
        cat.refresh_from_db()
        self.assertEqual(cat.name, "Artisan Pastries")

        # Delete blocked when MenuItem references category (ProtectedError)
        MenuItem.objects.create(
            category=cat,
            name="Croissant",
            price="140",
            is_available=True,
        )
        blocked_resp = self.client.post(
            f"/dashboard/categories/{cat.pk}/",
            {"delete": "1"},
        )
        self.assertEqual(blocked_resp.status_code, 302)
        followed = self.client.get(blocked_resp["Location"])
        self.assertContains(followed, "alert-danger")
        self.assertContains(
            followed,
            "Category could not be deleted because other records depend on it.",
        )
        self.assertTrue(Category.objects.filter(pk=cat.pk).exists())

        # Delete succeeds for unused category
        unused = Category.objects.create(name="Unused Cat")
        del_resp = self.client.post(
            f"/dashboard/categories/{unused.pk}/",
            {"delete": "1"},
        )
        self.assertEqual(del_resp.status_code, 302)
        self.assertFalse(Category.objects.filter(pk=unused.pk).exists())

    def test_menu_dashboard_empty_categories_and_manage_link(self):
        self.client.force_login(self.staff_user)
        response = self.client.get("/dashboard/menu/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Manage Categories")
        self.assertContains(
            response,
            "No categories exist yet. Create a category before adding menu items.",
        )

    def test_menu_dashboard_search_category_filter_and_featured_badge(self):
        self.client.force_login(self.staff_user)
        cat1 = Category.objects.create(name="Coffee")
        cat2 = Category.objects.create(name="Tea")
        MenuItem.objects.create(
            category=cat1,
            name="Signature Cortado",
            description="Double ristretto",
            price="160",
            is_available=True,
            is_featured=True,
        )
        MenuItem.objects.create(
            category=cat2,
            name="Matcha Latte",
            description="Ceremonial green tea",
            price="210",
            is_available=True,
            is_featured=False,
        )

        # Featured badge shown
        resp = self.client.get("/dashboard/menu/")
        self.assertContains(resp, "Featured")
        self.assertContains(resp, "Signature Cortado")
        self.assertContains(resp, "Matcha Latte")
        self.assertNotContains(resp, "No categories exist yet.")

        # Search by name/description
        resp_q = self.client.get("/dashboard/menu/?q=ristretto")
        self.assertContains(resp_q, "Signature Cortado")
        self.assertNotContains(resp_q, "Matcha Latte")

        # Valid category filter
        resp_cat = self.client.get(f"/dashboard/menu/?category={cat2.pk}")
        self.assertNotContains(resp_cat, "Signature Cortado")
        self.assertContains(resp_cat, "Matcha Latte")

        # Invalid category filter handled safely
        resp_bad = self.client.get("/dashboard/menu/?category=abc")
        self.assertEqual(resp_bad.status_code, 200)
        self.assertContains(resp_bad, "Signature Cortado")
        self.assertContains(resp_bad, "Matcha Latte")

    def test_reservations_search_pagination_and_details(self):
        self.client.force_login(self.staff_user)
        # Create 23 reservations
        target = None
        for i in range(23):
            res = Reservation.objects.create(
                table=self.table,
                customer_name=f"Guest {i:02d}" if i != 5 else "Alice Wonderland",
                email=f"guest{i}@example.com" if i != 5 else "alice@wonder.example",
                phone=f"+9198000000{i:02d}",
                booking_date=self.booking_date + timedelta(days=i),
                booking_time="12:00",
                end_time="13:30",
                number_of_guests=2,
                special_requests="Window seat please" if i == 5 else "",
                status=Reservation.Status.PENDING,
            )
            if i == 5:
                target = res

        # Page 1 has 20 items, page 2 has 3 items
        page1 = self.client.get("/dashboard/reservations/")
        self.assertEqual(page1.status_code, 200)
        self.assertEqual(len(page1.context["page_obj"].object_list), 20)
        self.assertEqual(page1.context["page_obj"].paginator.count, 23)

        page2 = self.client.get("/dashboard/reservations/?page=2")
        self.assertEqual(page2.status_code, 200)
        self.assertEqual(len(page2.context["page_obj"].object_list), 3)

        # Search by name, email, phone, booking_reference
        for query in ("Alice", "alice@wonder.example", "00000005", target.booking_reference):
            with self.subTest(query=query):
                resp = self.client.get(f"/dashboard/reservations/?q={query}")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.context["page_obj"].paginator.count, 1)
                self.assertContains(resp, "alice@wonder.example")
                self.assertContains(resp, "13:30")
                self.assertContains(resp, "Window seat please")

        # POST preserves q filter in redirect
        post_resp = self.client.post(
            "/dashboard/reservations/?q=Alice&status=pending",
            {"reservation": target.pk, "status": Reservation.Status.CONFIRMED},
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertIn("q=Alice", post_resp["Location"])
        self.assertIn("status=pending", post_resp["Location"])

    def test_reservations_csv_export_requires_staff_filters_and_neutralizes_formulas(self):
        import csv
        import io

        # Anonymous redirected
        anon = self.client.get("/dashboard/reservations/export/")
        self.assertEqual(anon.status_code, 302)

        self.client.force_login(self.staff_user)
        included = Reservation.objects.create(
            table=self.table,
            customer_name="=HYPERLINK('http://evil.test')",
            email="csv@example.com",
            phone="+919876543210",
            booking_date=self.booking_date,
            booking_time="14:00",
            end_time="15:30",
            number_of_guests=2,
            special_requests="-cmd @sum",
            status=Reservation.Status.CONFIRMED,
        )
        Reservation.objects.create(
            table=self.table,
            customer_name="Other Guest",
            email="other@example.com",
            phone="+919111111111",
            booking_date=self.booking_date,
            booking_time="16:00",
            end_time="17:30",
            number_of_guests=2,
            special_requests="@sum(1,2)",
            status=Reservation.Status.PENDING,
        )

        resp = self.client.get("/dashboard/reservations/export/?status=confirmed")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp["Content-Type"])
        self.assertIn('filename="reservations.csv"', resp["Content-Disposition"])

        rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8"))))
        self.assertEqual(
            rows[0],
            [
                "Reference", "Customer", "Email", "Phone", "Date",
                "Start Time", "End Time", "Guests", "Table", "Status",
                "Special Requests",
            ],
        )
        self.assertEqual(len(rows), 2)
        data = rows[1]
        self.assertEqual(data[0], included.booking_reference)
        self.assertEqual(data[1], "'=HYPERLINK('http://evil.test')")
        self.assertEqual(data[3], "'+919876543210")
        self.assertEqual(data[10], "'-cmd @sum")

        # Also verify '@' prefix neutralization directly
        resp_all = self.client.get("/dashboard/reservations/export/?q=other@example.com")
        rows_all = list(csv.reader(io.StringIO(resp_all.content.decode("utf-8"))))
        self.assertEqual(len(rows_all), 2)
        self.assertEqual(rows_all[1][10], "'@sum(1,2)")

    def test_settings_dashboard_cutoff_updated_at_and_logo_preview(self):
        self.client.force_login(self.staff_user)
        resp = self.client.get("/dashboard/settings/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'name="cancellation_cutoff_hours"')
        self.assertContains(resp, "Last updated:")

        # Set a logo name without requiring PIL disk save
        CafeSettings.objects.filter(pk=1).update(logo="cafe/test-logo.png")
        resp_logo = self.client.get("/dashboard/settings/")
        self.assertEqual(resp_logo.status_code, 200)
        self.assertContains(resp_logo, "cafe/test-logo.png")

    def test_huge_category_id_does_not_overflow_500(self):
        self.client.force_login(self.staff_user)
        cat = Category.objects.create(name="Coffee")
        MenuItem.objects.create(
            category=cat,
            name="Espresso",
            price="120",
            is_available=True,
        )
        for url in (
            "/dashboard/menu/?category=99999999999999999999",
            "/menu/?category=99999999999999999999",
        ):
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, "Espresso")

    def test_reservations_post_preserves_page_and_filters(self):
        self.client.force_login(self.staff_user)
        res = Reservation.objects.create(
            table=self.table,
            customer_name="Page Two Guest",
            email="p2@example.com",
            phone="+919800000099",
            booking_date=self.booking_date,
            booking_time="12:00",
            end_time="13:30",
            number_of_guests=2,
            status=Reservation.Status.PENDING,
        )
        get_resp = self.client.get("/dashboard/reservations/?page=2&status=pending")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.context["redirect_query"], "status=pending&page=2")
        self.assertNotIn("page=", get_resp.context["filter_query"])

        post_resp = self.client.post(
            "/dashboard/reservations/?page=2&status=pending",
            {"reservation": res.pk, "status": Reservation.Status.CONFIRMED},
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertIn("page=2", post_resp["Location"])
        self.assertIn("status=pending", post_resp["Location"])


class Milestone4CustomerTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.opening_time = "09:00"
        self.cafe.closing_time = "22:00"
        self.cafe.reservation_duration_minutes = 90
        self.cafe.cancellation_cutoff_hours = 2
        self.cafe.is_open = True
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="C1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        self.staff_user = User.objects.create_user(
            username="m4staff", password="StrongPass!2026", is_staff=True
        )

    def _extract_idempotency_key(self, response):
        import re

        html = response.content.decode("utf-8")
        match = re.search(
            r'name=["\']idempotency_key["\'][^>]*value=["\']([^"\']+)["\']',
            html,
        )
        if not match:
            match = re.search(
                r'value=["\']([^"\']+)["\'][^>]*name=["\']idempotency_key["\']',
                html,
            )
        self.assertIsNotNone(match, "Expected hidden idempotency_key input with value.")
        return match.group(1)

    def test_reservation_get_emits_idempotency_key_and_static_js(self):
        resp = self.client.get("/reservation/")
        self.assertEqual(resp.status_code, 200)
        key1 = self._extract_idempotency_key(resp)
        self.assertRegex(key1, r"^[0-9a-f]{32}$")
        self.assertContains(resp, 'type="hidden"')
        self.assertContains(resp, "js/reservation.js")
        self.assertContains(resp, 'id="availability-status"')

        resp2 = self.client.get("/reservation/")
        key2 = self._extract_idempotency_key(resp2)
        self.assertNotEqual(key1, key2)

    def test_reservation_post_prg_confirmation_and_refresh(self):
        get_resp = self.client.get("/reservation/")
        idem_key = self._extract_idempotency_key(get_resp)

        post_resp = self.client.post(
            "/reservation/",
            {
                "customer_name": "PRG Guest",
                "email": "prg@example.com",
                "phone": "9876543210",
                "booking_date": self.tomorrow.isoformat(),
                "booking_time": "12:00",
                "number_of_guests": 2,
                "special_requests": "Corner table",
                "idempotency_key": idem_key,
            },
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertEqual(post_resp["Location"], "/reservation/?submitted=1")
        self.assertEqual(Reservation.objects.count(), 1)
        res = Reservation.objects.get()

        # First GET after redirect shows confirmation card without resubmittable form
        confirm_resp = self.client.get(post_resp["Location"])
        self.assertEqual(confirm_resp.status_code, 200)
        self.assertContains(confirm_resp, res.booking_reference)
        self.assertContains(confirm_resp, "PRG Guest")
        self.assertContains(confirm_resp, "C1")
        self.assertContains(confirm_resp, "12:00")
        self.assertContains(confirm_resp, "13:30")
        self.assertContains(confirm_resp, "Pending")
        self.assertNotContains(confirm_resp, 'id="id_customer_name"')
        self.assertContains(confirm_resp, "Check Booking Status")
        self.assertContains(confirm_resp, "Book Another Table")

        # Refreshing ?submitted=1 keeps showing confirmation card
        refresh_resp = self.client.get("/reservation/?submitted=1")
        self.assertEqual(refresh_resp.status_code, 200)
        self.assertContains(refresh_resp, res.booking_reference)
        self.assertNotContains(refresh_resp, 'id="id_customer_name"')

    def test_reservation_duplicate_idempotency_key_creates_only_one(self):
        idem_key = "a" * 32
        payload = {
            "customer_name": "Double Click",
            "email": "dbl@example.com",
            "phone": "9876543210",
            "booking_date": self.tomorrow.isoformat(),
            "booking_time": "14:00",
            "number_of_guests": 2,
            "special_requests": "",
            "idempotency_key": idem_key,
        }
        r1 = self.client.post("/reservation/", payload)
        r2 = self.client.post("/reservation/", payload)
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(r1["Location"], "/reservation/?submitted=1")
        self.assertEqual(r2["Location"], "/reservation/?submitted=1")
        self.assertEqual(Reservation.objects.count(), 1)

    def test_booking_status_card_shows_details_and_cancel_button(self):
        from datetime import time

        res = Reservation.objects.create(
            table=self.table,
            customer_name="Status Guest",
            email="status@example.com",
            phone="+919876543210",
            booking_date=self.tomorrow,
            booking_time=time(18, 0),
            end_time=time(19, 30),
            number_of_guests=3,
            special_requests="High chair please",
            status=Reservation.Status.CONFIRMED,
        )
        resp = self.client.post(
            "/booking-status/",
            {"reference": res.booking_reference, "phone": "98765 43210"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, res.booking_reference)
        self.assertContains(resp, "Status Guest")
        self.assertContains(resp, "19:30")
        self.assertContains(resp, "High chair please")
        self.assertContains(resp, "/booking-status/cancel/")
        self.assertContains(resp, "Cancel Reservation")

    def test_booking_cancel_eligible_past_cutoff_and_wrong_phone(self):
        from datetime import datetime, time
        from unittest.mock import patch

        res = Reservation.objects.create(
            table=self.table,
            customer_name="Cancel Guest",
            email="cancel@example.com",
            phone="+919876543210",
            booking_date=self.tomorrow,
            booking_time=time(18, 0),
            end_time=time(19, 30),
            number_of_guests=2,
            status=Reservation.Status.PENDING,
        )

        # Wrong phone rejected
        wrong = self.client.post(
            "/booking-status/cancel/",
            {"reference": res.booking_reference, "phone": "9111111111"},
        )
        self.assertEqual(wrong.status_code, 200)
        self.assertContains(wrong, "alert-danger")
        res.refresh_from_db()
        self.assertEqual(res.status, Reservation.Status.PENDING)

        # Past cutoff rejected with alert-danger and button hidden
        after_cutoff = timezone.make_aware(
            datetime.combine(self.tomorrow, time(16, 30)),
            timezone.get_current_timezone(),
        )
        with patch("reservations.services.timezone.now", return_value=after_cutoff):
            past_resp = self.client.post(
                "/booking-status/cancel/",
                {"reference": res.booking_reference, "phone": "9876543210"},
            )
        self.assertEqual(past_resp.status_code, 200)
        self.assertContains(past_resp, "alert-danger")
        self.assertNotContains(past_resp, "Cancel Reservation")
        res.refresh_from_db()
        self.assertEqual(res.status, Reservation.Status.PENDING)

        # Eligible booking cancelled
        before_cutoff = timezone.make_aware(
            datetime.combine(self.tomorrow, time(12, 0)),
            timezone.get_current_timezone(),
        )
        with patch("reservations.services.timezone.now", return_value=before_cutoff):
            ok_resp = self.client.post(
                "/booking-status/cancel/",
                {"reference": res.booking_reference, "phone": "09876543210"},
            )
            self.assertEqual(ok_resp.status_code, 200)
            self.assertContains(ok_resp, "alert-success")
            self.assertContains(ok_resp, "Cancelled")
            res.refresh_from_db()
            self.assertEqual(res.status, Reservation.Status.CANCELLED)

            # Idempotent re-cancel shows info message
            repeat = self.client.post(
                "/booking-status/cancel/",
                {"reference": res.booking_reference, "phone": "9876543210"},
            )
            self.assertEqual(repeat.status_code, 200)
            self.assertContains(repeat, "already cancelled")

    def test_contact_inquiry_form_saves_and_validates(self):
        from .models import ContactInquiry

        # Valid POST with phone normalizes and PRG redirects
        ok = self.client.post(
            "/contact/",
            {
                "name": "Alice",
                "email": "alice@example.com",
                "phone": "98765 43210",
                "subject": "Private event",
                "message": "Can we book for 20 people?",
            },
        )
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(ok["Location"], "/contact/")
        followed = self.client.get(ok["Location"])
        self.assertContains(followed, "Thank you for contacting us.")
        inquiry = ContactInquiry.objects.get()
        self.assertEqual(inquiry.phone, "+919876543210")
        self.assertFalse(inquiry.is_resolved)

        # Valid POST with blank optional phone
        blank_phone = self.client.post(
            "/contact/",
            {
                "name": "Bob",
                "email": "bob@example.com",
                "phone": "",
                "subject": "Hours",
                "message": "Are you open Sundays?",
            },
        )
        self.assertEqual(blank_phone.status_code, 302)
        self.assertEqual(ContactInquiry.objects.count(), 2)

        # Invalid phone rejected
        bad_phone = self.client.post(
            "/contact/",
            {
                "name": "Bad Phone",
                "email": "bad@example.com",
                "phone": "not-a-phone",
                "subject": "Hi",
                "message": "Test",
            },
        )
        self.assertEqual(bad_phone.status_code, 200)
        self.assertEqual(ContactInquiry.objects.count(), 2)

        # Invalid email rejected
        bad_email = self.client.post(
            "/contact/",
            {
                "name": "Bad Email",
                "email": "not-an-email",
                "phone": "",
                "subject": "Hi",
                "message": "Test",
            },
        )
        self.assertEqual(bad_email.status_code, 200)
        self.assertEqual(ContactInquiry.objects.count(), 2)

    def test_dashboard_inquiries_and_open_inquiries_context(self):
        from .models import ContactInquiry

        # Anonymous redirected
        anon = self.client.get("/dashboard/inquiries/")
        self.assertEqual(anon.status_code, 302)

        inq_open = ContactInquiry.objects.create(
            name="Open Sender",
            email="open@example.com",
            subject="Open Subject",
            message="Needs reply",
            is_resolved=False,
        )
        inq_resolved = ContactInquiry.objects.create(
            name="Resolved Sender",
            email="resolved@example.com",
            subject="Resolved Subject",
            message="Done",
            is_resolved=True,
        )

        self.client.force_login(self.staff_user)

        # Dashboard context includes open_inquiries and sidebar link
        dash = self.client.get("/dashboard/")
        self.assertEqual(dash.status_code, 200)
        self.assertEqual(dash.context["open_inquiries"], 1)
        self.assertContains(dash, 'href="/dashboard/inquiries/"')
        self.assertContains(dash, "Inquiries")

        # Filter open
        open_resp = self.client.get("/dashboard/inquiries/?status=open")
        self.assertEqual(open_resp.status_code, 200)
        self.assertContains(open_resp, "Open Subject")
        self.assertNotContains(open_resp, "Resolved Subject")

        # Filter resolved
        res_resp = self.client.get("/dashboard/inquiries/?status=resolved")
        self.assertEqual(res_resp.status_code, 200)
        self.assertContains(res_resp, "Resolved Subject")
        self.assertNotContains(res_resp, "Open Subject")

        # Toggle resolve -> reopen preserving status filter
        toggle1 = self.client.post(
            "/dashboard/inquiries/?status=open",
            {"inquiry": inq_open.pk, "action": "toggle"},
        )
        self.assertEqual(toggle1.status_code, 302)
        self.assertIn("status=open", toggle1["Location"])
        inq_open.refresh_from_db()
        self.assertTrue(inq_open.is_resolved)

        toggle2 = self.client.post(
            "/dashboard/inquiries/?status=resolved",
            {"inquiry": inq_open.pk, "action": "toggle"},
        )
        self.assertEqual(toggle2.status_code, 302)
        inq_open.refresh_from_db()
        self.assertFalse(inq_open.is_resolved)

        # Invalid PK guarded
        bad_pk = self.client.post(
            "/dashboard/inquiries/",
            {"inquiry": "abc", "action": "toggle"},
        )
        self.assertEqual(bad_pk.status_code, 302)
        followed = self.client.get(bad_pk["Location"])
        self.assertContains(followed, "alert-danger")

        # Delete inquiry
        del_resp = self.client.post(
            "/dashboard/inquiries/",
            {"inquiry": inq_resolved.pk, "action": "delete"},
        )
        self.assertEqual(del_resp.status_code, 302)
        self.assertFalse(ContactInquiry.objects.filter(pk=inq_resolved.pk).exists())

    def test_fresh_reservation_get_clears_last_reservation_reference(self):
        get_resp = self.client.get("/reservation/")
        idem_key = self._extract_idempotency_key(get_resp)

        post_resp = self.client.post(
            "/reservation/",
            {
                "customer_name": "Previous Guest",
                "email": "prev@example.com",
                "phone": "9876543210",
                "booking_date": self.tomorrow.isoformat(),
                "booking_time": "12:00",
                "number_of_guests": 2,
                "special_requests": "",
                "idempotency_key": idem_key,
            },
        )
        self.assertEqual(post_resp.status_code, 302)
        res = Reservation.objects.get()

        # Refreshing ?submitted=1 still shows confirmation
        confirm = self.client.get("/reservation/?submitted=1")
        self.assertContains(confirm, res.booking_reference)

        # Fresh GET /reservation/ clears the session reference
        fresh = self.client.get("/reservation/")
        self.assertEqual(fresh.status_code, 200)
        self.assertNotIn("last_reservation_reference", self.client.session)
        self.assertContains(fresh, 'id="id_customer_name"')

        # Subsequent ?submitted=1 shows the form, NOT the previous customer's confirmation
        after = self.client.get("/reservation/?submitted=1")
        self.assertEqual(after.status_code, 200)
        self.assertNotContains(after, res.booking_reference)
        self.assertNotContains(after, "Previous Guest")
        self.assertContains(after, 'id="id_customer_name"')

    def test_deleted_reservation_in_session_pops_ref_and_shows_info_banner(self):
        session = self.client.session
        session["last_reservation_reference"] = "CAF-DELETED"
        session.save()

        resp = self.client.get("/reservation/?submitted=1")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("last_reservation_reference", self.client.session)
        self.assertContains(resp, "alert-info")
        self.assertContains(resp, "Your previous booking confirmation is no longer available.")
        self.assertContains(resp, 'id="id_customer_name"')


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="noreply@cafe.test",
    CAFE_NOTIFICATION_EMAIL="owner@cafe.test",
)
class ContactNotificationTests(TestCase):
    def setUp(self):
        self.cafe = CafeSettings.load()
        self.cafe.name = "Roast & Crumb"
        self.cafe.email = "fallback@cafe.test"
        self.cafe.save()

    def test_contact_inquiry_notifies_owner_after_commit(self):
        from django.core import mail
        from .models import ContactInquiry

        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(
                "/contact/",
                {
                    "name": "Eve",
                    "email": "eve@example.com",
                    "phone": "9876543210",
                    "subject": "Catering",
                    "message": "Do you cater birthdays?",
                },
            )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(ContactInquiry.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["owner@cafe.test"])
        self.assertIn("Catering", mail.outbox[0].subject + mail.outbox[0].body)
        self.assertIn("Eve", mail.outbox[0].body)
        self.assertIn("Do you cater birthdays?", mail.outbox[0].body)

    def test_contact_inquiry_smtp_failure_logs_error_and_saves_inquiry(self):
        from smtplib import SMTPException
        from unittest.mock import patch
        from .models import ContactInquiry

        with patch("reservations.notifications.send_mail", side_effect=SMTPException("SMTP down")):
            with self.assertLogs("reservations.notifications", level="ERROR") as log_ctx:
                with self.captureOnCommitCallbacks(execute=True):
                    resp = self.client.post(
                        "/contact/",
                        {
                            "name": "Mallory",
                            "email": "mallory@example.com",
                            "phone": "",
                            "subject": "Help",
                            "message": "Testing SMTP failure handling",
                        },
                    )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(ContactInquiry.objects.count(), 1)
        self.assertTrue(any("Failed to send contact inquiry email" in msg for msg in log_ctx.output))

    @override_settings(CAFE_NOTIFICATION_EMAIL="")
    def test_contact_inquiry_falls_back_to_cafe_email_or_skips_cleanly(self):
        from django.core import mail

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                "/contact/",
                {
                    "name": "Frank",
                    "email": "frank@example.com",
                    "phone": "",
                    "subject": "Fallback",
                    "message": "Should go to cafe.email",
                },
            )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["fallback@cafe.test"])

        mail.outbox.clear()
        self.cafe.email = ""
        self.cafe.save()
        with self.assertLogs("reservations.notifications", level="INFO"):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(
                    "/contact/",
                    {
                        "name": "Grace",
                        "email": "grace@example.com",
                        "phone": "",
                        "subject": "No owner",
                        "message": "No recipient configured",
                    },
                )
        self.assertEqual(len(mail.outbox), 0)


class CafeSettingsAPIAndConstraintTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.cafe = CafeSettings.load()
        self.cafe.opening_time = "09:00"
        self.cafe.closing_time = "22:00"
        self.cafe.reservation_duration_minutes = 90
        self.cafe.cancellation_cutoff_hours = 2
        self.cafe.save()
        self.client_api = APIClient()
        self.admin = User.objects.create_superuser(
            username="cafeadmin",
            email="cafeadmin@example.com",
            password="StrongPass!2026",
        )

    def test_public_and_admin_get_return_serialized_fields(self):
        pub = self.client_api.get("/api/cafe/")
        self.assertEqual(pub.status_code, 200)
        data = pub.json()
        self.assertEqual(data["cancellation_cutoff_hours"], 2)
        self.assertIn("updated_at", data)
        self.assertIsNone(data["logo"])

        self.client_api.force_authenticate(user=self.admin)
        adm = self.client_api.get("/api/admin/cafe/")
        self.assertEqual(adm.status_code, 200)
        self.assertEqual(adm.json()["name"], self.cafe.name)
        self.assertIn("updated_at", adm.json())

    def test_admin_put_and_patch_validate_times_duration_and_cutoff(self):
        self.client_api.force_authenticate(user=self.admin)

        bad_times = self.client_api.put(
            "/api/admin/cafe/",
            {"opening_time": "22:00", "closing_time": "09:00"},
            format="json",
        )
        self.assertEqual(bad_times.status_code, 400)
        self.assertIn("closing_time", bad_times.json())
        self.assertNotIn("ValidationError", bad_times.content.decode())

        bad_patch_time = self.client_api.patch(
            "/api/admin/cafe/",
            {"closing_time": "09:00"},
            format="json",
        )
        self.assertEqual(bad_patch_time.status_code, 400)
        self.assertIn("closing_time", bad_patch_time.json())

        for duration in (10, 481):
            with self.subTest(duration=duration):
                resp = self.client_api.patch(
                    "/api/admin/cafe/",
                    {"reservation_duration_minutes": duration},
                    format="json",
                )
                self.assertEqual(resp.status_code, 400)
                self.assertIn("reservation_duration_minutes", resp.json())

        bad_cutoff = self.client_api.patch(
            "/api/admin/cafe/",
            {"cancellation_cutoff_hours": 73},
            format="json",
        )
        self.assertEqual(bad_cutoff.status_code, 400)
        self.assertIn("cancellation_cutoff_hours", bad_cutoff.json())

        ok = self.client_api.patch(
            "/api/admin/cafe/",
            {
                "name": "Updated Cafe",
                "reservation_duration_minutes": 120,
                "cancellation_cutoff_hours": 4,
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["name"], "Updated Cafe")
        self.assertEqual(ok.json()["reservation_duration_minutes"], 120)
        self.assertEqual(ok.json()["cancellation_cutoff_hours"], 4)

    def test_admin_patch_rejects_invalid_logo_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client_api.force_authenticate(user=self.admin)
        fake_png = SimpleUploadedFile(
            "bad.png",
            b"not-really-an-image",
            content_type="image/png",
        )
        resp = self.client_api.patch(
            "/api/admin/cafe/",
            {"logo": fake_png},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("logo", resp.json())
        self.assertNotIn("Traceback", resp.content.decode())

    def test_cafe_settings_db_check_constraints_raise_integrity_error(self):
        from datetime import time
        from django.db import IntegrityError, transaction

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CafeSettings.objects.filter(pk=1).update(
                    opening_time=time(22, 0),
                    closing_time=time(9, 0),
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CafeSettings.objects.filter(pk=1).update(
                    reservation_duration_minutes=10,
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CafeSettings.objects.filter(pk=1).update(
                    reservation_duration_minutes=481,
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CafeSettings.objects.filter(pk=1).update(
                    cancellation_cutoff_hours=73,
                )


class Milestone6SecurityTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.cafe = CafeSettings.load()
        self.cafe.name = "Security Test Cafe"
        self.cafe.opening_time = "09:00"
        self.cafe.closing_time = "22:00"
        self.cafe.save()
        self.table = CafeTable.objects.create(table_number="SEC1", capacity=4)
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        self.staff = User.objects.create_user(
            username="secstaff", password="StrongPass!2026", is_staff=True
        )

    def test_html_reservation_rate_limited_on_11th_post_but_get_allowed(self):
        payload = {
            "customer_name": "Rate Guest",
            "email": "rate@example.com",
            "phone": "not-a-phone",
            "booking_date": self.tomorrow.isoformat(),
            "booking_time": "12:00",
            "number_of_guests": 2,
        }
        for i in range(10):
            resp = self.client.post("/reservation/", payload)
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on request {i + 1}")
        blocked = self.client.post("/reservation/", payload)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked["Retry-After"], "3600")
        self.assertEqual(self.client.get("/reservation/").status_code, 200)

    def test_html_contact_rate_limited_on_11th_post_but_get_allowed(self):
        payload = {
            "name": "Spammer",
            "email": "bad-email",
            "phone": "",
            "subject": "Hi",
            "message": "Hello",
        }
        for i in range(10):
            resp = self.client.post("/contact/", payload)
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on request {i + 1}")
        blocked = self.client.post("/contact/", payload)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(self.client.get("/contact/").status_code, 200)

    def test_html_booking_lookup_and_cancel_rate_limited(self):
        for i in range(30):
            resp = self.client.post("/booking-status/", {"reference": "NOPE", "phone": "000"})
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on lookup {i + 1}")
        self.assertEqual(
            self.client.post("/booking-status/", {"reference": "NOPE", "phone": "000"}).status_code,
            429,
        )
        self.assertEqual(self.client.get("/booking-status/").status_code, 200)

        for i in range(15):
            resp = self.client.post(
                "/booking-status/cancel/", {"reference": "NOPE", "phone": "000"}
            )
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on cancel {i + 1}")
        self.assertEqual(
            self.client.post(
                "/booking-status/cancel/", {"reference": "NOPE", "phone": "000"}
            ).status_code,
            429,
        )

    def test_dashboard_login_rate_limited_on_11th_post_but_get_allowed(self):
        payload = {"username": "secstaff", "password": "wrong-password"}
        for i in range(10):
            resp = self.client.post("/dashboard/login/", payload)
            self.assertNotEqual(resp.status_code, 429, f"Unexpected 429 on login {i + 1}")
        blocked = self.client.post("/dashboard/login/", payload)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked["Retry-After"], "900")
        self.assertEqual(self.client.get("/dashboard/login/").status_code, 200)

    def test_map_embed_url_validator_allowlist(self):
        from django.core.exceptions import ValidationError
        from core.validators import is_safe_map_embed_url, validate_map_embed_url

        valid_urls = [
            "https://www.google.com/maps/embed?pb=abc",
            "https://www.openstreetmap.org/export/embed.html?bbox=1,2,3,4",
            "https://maps.google.com/maps?q=cafe&output=embed",
        ]
        for url in valid_urls:
            with self.subTest(valid_url=url):
                validate_map_embed_url(url)
                self.assertTrue(is_safe_map_embed_url(url))

        validate_map_embed_url("")
        self.assertFalse(is_safe_map_embed_url(""))

        invalid_urls = [
            "http://www.google.com/maps/embed?pb=1",
            "javascript:alert(1)",
            "https://evil.com/maps/embed",
            "https://www.google.com.evil.com/maps/embed",
            "https://www.google.com/search?q=cafe",
            "https://user:pass@www.google.com/maps/embed",
            "https://@www.google.com/maps/embed",
            "<script>alert(1)</script>",
            "https://www.google.com/maps/embed-evil",
            "https://www.openstreetmap.org/export/embed.html.evil",
            "ht\ttps://www.google.com/maps/embed",
            "https://www.goo\tgle.com/maps/embed",
            "https://www.google.com\r\n/maps/embed",
            " https://www.google.com/maps/embed",
            "https://www.google.com:8443/maps/embed",
            "https://www.google.com:/maps/embed",
            "https://www.google.com:abc/maps/embed",
            "https://www.google.com/maps/embed/../search?q=cafe",
            "https://www.google.com/maps/embed/%2e%2e/search?q=cafe",
            "https://www.google.com/maps/embed/\\..\\search",
            "https://www.google.com/maps/embed//foo",
            "https://maps.google.com/maps/search/?q=cafe",
            "https://maps.google.com/maps?q=cafe",
        ]
        for url in invalid_urls:
            with self.subTest(invalid_url=url):
                with self.assertRaises(ValidationError):
                    validate_map_embed_url(url)
                self.assertFalse(is_safe_map_embed_url(url))

        with override_settings(ALLOWED_MAP_EMBED_HOSTS=("custom.example.com",)):
            with self.assertRaises(ValidationError):
                validate_map_embed_url("https://custom.example.com/embed")

    def test_map_embed_url_enforced_in_model_form_and_serializer(self):
        from django.core.exceptions import ValidationError
        from core.forms import CafeSettingsForm
        from core.serializers import CafeSettingsSerializer

        bad_url = "https://evil.com/maps/embed"
        self.cafe.map_embed_url = bad_url
        with self.assertRaises(ValidationError):
            self.cafe.full_clean()

        form = CafeSettingsForm(
            instance=CafeSettings.load(),
            data={
                "name": "Cafe",
                "opening_time": "09:00",
                "closing_time": "22:00",
                "reservation_duration_minutes": 90,
                "cancellation_cutoff_hours": 2,
                "map_embed_url": bad_url,
            },
        )
        self.assertFalse(form.is_valid())
        self.assertIn("map_embed_url", form.errors)

        serializer = CafeSettingsSerializer(
            instance=CafeSettings.load(),
            data={"map_embed_url": bad_url},
            partial=True,
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("map_embed_url", serializer.errors)

    def test_contact_page_renders_safe_iframe_and_hides_unsafe_db_url(self):
        from core.cache import invalidate_cafe_settings

        safe_url = "https://www.google.com/maps/embed?pb=abc"
        CafeSettings.objects.filter(pk=1).update(map_embed_url=safe_url)
        invalidate_cafe_settings()
        resp = self.client.get("/contact/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "<iframe")
        self.assertContains(resp, f'src="{safe_url}"')
        self.assertContains(resp, 'sandbox="allow-scripts allow-same-origin"')
        self.assertContains(resp, 'loading="lazy"')
        self.assertContains(resp, 'referrerpolicy="strict-origin-when-cross-origin"')
        self.assertNotContains(resp, 'referrerpolicy="no-referrer-when-downgrade"')
        self.assertContains(resp, 'allow="fullscreen"')
        self.assertContains(resp, 'rel="noopener noreferrer"')

        CafeSettings.objects.filter(pk=1).update(map_embed_url="https://evil.com/maps/embed")
        invalidate_cafe_settings()
        resp_bad = self.client.get("/contact/")
        self.assertEqual(resp_bad.status_code, 200)
        self.assertNotContains(resp_bad, "<iframe")
        self.assertNotContains(resp_bad, "https://evil.com/maps/embed")

    def test_templates_include_bootstrap_sri_and_noopener_noreferrer(self):
        import re
        from pathlib import Path

        from django.conf import settings

        templates_dir = Path(settings.BASE_DIR) / "templates"
        for rel_path in ("base.html", "dashboard/base.html", "dashboard/login.html"):
            with self.subTest(template=rel_path):
                content = (templates_dir / rel_path).read_text(encoding="utf-8")
                self.assertIn('integrity="sha384-', content)
                self.assertIn('crossorigin="anonymous"', content)
                if rel_path != "dashboard/login.html":
                    # Both CSS link and JS script must carry SRI hashes
                    self.assertGreaterEqual(content.count('integrity="sha384-'), 2)

        # Every target="_blank" link in rendered public & dashboard pages has rel="noopener noreferrer"
        self.client.force_login(self.staff)
        CafeSettings.objects.filter(pk=1).update(
            map_embed_url="https://www.google.com/maps/embed?pb=abc"
        )
        for url in ("/", "/contact/", "/dashboard/"):
            with self.subTest(url=url):
                html = self.client.get(url).content.decode("utf-8")
                for tag in re.findall(r'<a\b[^>]*target="_blank"[^>]*>', html):
                    self.assertIn('rel="noopener noreferrer"', tag)

    def test_silenced_system_checks_not_set(self):
        from django.conf import settings

        self.assertFalse(getattr(settings, "SILENCED_SYSTEM_CHECKS", []))


class Milestone7UITests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.cafe = CafeSettings.load()
        self.staff = User.objects.create_user(
            username="m7staff",
            password="StrongPass!2026",
            is_staff=True,
        )
        self.category = Category.objects.create(name="Espresso Bar", is_active=True)

    def test_format_price_and_discount_and_status_badge_tags(self):
        from decimal import Decimal
        from core.templatetags.cafe_extras import (
            format_discount,
            format_price,
            status_badge_class,
        )

        self.assertEqual(format_price(Decimal("120.00")), "₹120")
        self.assertEqual(format_price("125.50"), "₹125.50")
        self.assertEqual(format_price(Decimal("0.00")), "₹0")
        self.assertEqual(format_price("-5"), "-₹5")
        self.assertEqual(format_price("-5.50"), "-₹5.50")
        self.assertEqual(format_price("NaN"), "")
        self.assertEqual(format_price("Infinity"), "")
        self.assertEqual(format_price(None), "")
        self.assertEqual(format_price("invalid"), "")

        pct_offer = Offer(
            name="Morning Brew",
            discount_type=Offer.DiscountType.PERCENTAGE,
            discount_value=Decimal("15.00"),
            start_date=timezone.localdate(),
            expiry_date=timezone.localdate() + timedelta(days=5),
        )
        pct_dec_offer = Offer(
            name="Midday Sip",
            discount_type=Offer.DiscountType.PERCENTAGE,
            discount_value=Decimal("12.50"),
            start_date=timezone.localdate(),
            expiry_date=timezone.localdate() + timedelta(days=5),
        )
        fixed_offer = Offer(
            name="Flat Off",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("50.00"),
            start_date=timezone.localdate(),
            expiry_date=timezone.localdate() + timedelta(days=5),
        )
        fixed_dec_offer = Offer(
            name="Flat Dec Off",
            discount_type=Offer.DiscountType.FIXED,
            discount_value=Decimal("50.50"),
            start_date=timezone.localdate(),
            expiry_date=timezone.localdate() + timedelta(days=5),
        )
        self.assertEqual(format_discount(pct_offer), "15% off")
        self.assertEqual(format_discount(pct_dec_offer), "12.5% off")
        self.assertEqual(format_discount(fixed_offer), "₹50 off")
        self.assertEqual(format_discount(fixed_dec_offer), "₹50.50 off")

        self.assertEqual(status_badge_class("pending"), "text-bg-warning")
        self.assertEqual(status_badge_class("confirmed"), "text-bg-success")
        self.assertEqual(status_badge_class("rejected"), "text-bg-danger")
        self.assertEqual(status_badge_class("cancelled"), "text-bg-secondary")
        self.assertEqual(status_badge_class("completed"), "text-bg-primary")

    def test_bootstrap_form_mixin_applies_classes_and_skips_hidden(self):
        from core.forms import (
            AnnouncementForm,
            CafeSettingsForm,
            CafeTableForm,
            CategoryForm,
            ContactInquiryForm,
            MenuItemForm,
            OfferForm,
            ReservationCreateForm,
        )

        # Every one of the 8 forms applies Bootstrap classes
        for form_cls in (
            CafeSettingsForm,
            CategoryForm,
            MenuItemForm,
            OfferForm,
            AnnouncementForm,
            CafeTableForm,
            ReservationCreateForm,
            ContactInquiryForm,
        ):
            form = form_cls()
            for name, field in form.fields.items():
                classes = field.widget.attrs.get("class", "").split()
                widget_cls = field.widget.__class__.__name__
                with self.subTest(form=form_cls.__name__, field=name):
                    if widget_cls == "HiddenInput":
                        self.assertNotIn("form-control", classes)
                        self.assertNotIn("form-select", classes)
                        self.assertNotIn("form-check-input", classes)
                    elif widget_cls == "CheckboxInput":
                        self.assertIn("form-check-input", classes)
                    elif widget_cls in ("Select", "NullBooleanSelect"):
                        self.assertIn("form-select", classes)
                    else:
                        self.assertIn("form-control", classes)

        # Instantiating a bound form must NOT trigger full_clean() prematurely
        bound_cat = CategoryForm(data={"name": ""})
        self.assertIsNone(bound_cat._errors)
        self.assertFalse(bound_cat.is_valid())
        self.assertIn("is-invalid", bound_cat.fields["name"].widget.attrs.get("class", "").split())

        # Bound form with errors gets is-invalid class
        invalid_form = ContactInquiryForm(data={"name": "", "email": "bad"})
        self.assertFalse(invalid_form.is_valid())
        self.assertIn("is-invalid", invalid_form.fields["name"].widget.attrs.get("class", "").split())
        self.assertIn("is-invalid", invalid_form.fields["email"].widget.attrs.get("class", "").split())

    def test_dashboard_tables_wrapped_in_table_responsive(self):
        import re

        self.client.force_login(self.staff)
        urls = (
            "/dashboard/",
            "/dashboard/categories/",
            "/dashboard/menu/",
            "/dashboard/offers/",
            "/dashboard/announcements/",
            "/dashboard/tables/",
            "/dashboard/reservations/",
            "/dashboard/inquiries/",
        )
        for url in urls:
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)
                html = resp.content.decode("utf-8")
                table_count = len(re.findall(r"<table\b", html))
                responsive_count = len(re.findall(r'class="[^"]*\btable-responsive\b[^"]*"', html))
                self.assertGreaterEqual(table_count, 1)
                self.assertGreaterEqual(responsive_count, table_count)

    def test_dashboard_index_displays_open_inquiries_kpi(self):
        from core.models import ContactInquiry

        ContactInquiry.objects.create(
            name="Alice",
            email="alice@example.com",
            subject="Private event",
            message="Can I book for 20 guests?",
            is_resolved=False,
        )
        ContactInquiry.objects.create(
            name="Bob",
            email="bob@example.com",
            subject="Resolved inquiry",
            message="Thanks!",
            is_resolved=True,
        )
        self.client.force_login(self.staff)
        resp = self.client.get("/dashboard/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["open_inquiries"], 1)
        self.assertContains(resp, "Open Inquiries")
        html = resp.content.decode("utf-8")
        self.assertEqual(html.count("kpi-card"), 6)

    def test_menu_search_filters_and_paginates(self):
        for i in range(15):
            MenuItem.objects.create(
                category=self.category,
                name=f"Brew Item {i:02d}",
                description="Special roast" if i == 3 else "Classic house blend",
                price="120.00",
                is_available=True,
            )

        resp = self.client.get("/menu/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("page_obj", resp.context)
        self.assertIn("items", resp.context)
        self.assertEqual(len(resp.context["page_obj"].object_list), 12)
        self.assertEqual(resp.context["page_obj"].paginator.num_pages, 2)

        resp_p2 = self.client.get("/menu/?page=2")
        self.assertEqual(resp_p2.status_code, 200)
        self.assertEqual(len(resp_p2.context["page_obj"].object_list), 3)

        resp_q = self.client.get("/menu/?q=Special+roast")
        self.assertEqual(resp_q.status_code, 200)
        self.assertEqual(resp_q.context["search_query"], "Special roast")
        self.assertContains(resp_q, "Brew Item 03")
        self.assertNotContains(resp_q, "Brew Item 00")

        resp_cat = self.client.get(f"/menu/?category={self.category.id}")
        self.assertEqual(resp_cat.context["active_category_id"], self.category.id)

    def test_home_no_external_unsplash_or_unhashed_fonts(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertNotIn("unsplash.com", html)
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("fonts.gstatic.com", html)
        self.assertIn("site.css", html)

    def test_contact_map_iframe_security_attributes(self):
        from core.cache import invalidate_cafe_settings

        safe_url = "https://www.google.com/maps/embed?pb=m7test"
        CafeSettings.objects.filter(pk=1).update(map_embed_url=safe_url)
        invalidate_cafe_settings()
        resp = self.client.get("/contact/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'src="{safe_url}"')
        self.assertContains(resp, 'title="Cafe location map"')
        self.assertContains(resp, 'loading="lazy"')
        self.assertContains(resp, 'referrerpolicy="strict-origin-when-cross-origin"')
        self.assertContains(resp, 'sandbox="allow-scripts allow-same-origin"')
        self.assertContains(resp, 'allow="fullscreen"')

    @override_settings(DEBUG=False)
    def test_custom_404_and_standalone_500_templates(self):
        from pathlib import Path
        from django.conf import settings

        resp = self.client.get("/this-page-does-not-exist-m7/")
        self.assertEqual(resp.status_code, 404)
        self.assertContains(resp, "Page not found", status_code=404)

        tpl_500 = (Path(settings.BASE_DIR) / "templates" / "500.html").read_text(encoding="utf-8")
        self.assertNotIn("{% extends", tpl_500)
        self.assertIn("<html", tpl_500)

    def test_menu_has_no_dead_unavailable_badge(self):
        MenuItem.objects.create(
            category=self.category,
            name="Flat White",
            price="180.00",
            is_available=True,
        )
        MenuItem.objects.create(
            category=self.category,
            name="Sold Out Tea",
            price="100.00",
            is_available=False,
        )
        resp = self.client.get("/menu/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Flat White")
        self.assertNotContains(resp, "Unavailable")

    def test_announcements_displays_publish_date(self):
        publish_at = timezone.now() - timedelta(days=1)
        expiry_at = timezone.now() + timedelta(days=5)
        Announcement.objects.create(
            title="Live Jazz Night",
            message="Join us this Friday evening.",
            publish_at=publish_at,
            expiry_at=expiry_at,
            is_active=True,
        )
        resp = self.client.get("/announcements/")
        self.assertEqual(resp.status_code, 200)
        local_pub = timezone.localtime(publish_at)
        self.assertContains(resp, local_pub.strftime("%b"))
        self.assertContains(resp, str(local_pub.year))

    def test_base_renders_logo_and_omits_stray_separator(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        CafeSettings.objects.filter(pk=1).update(name="Roast House", address="", phone="", email="")
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]
        self.assertNotIn("·", footer)
        self.assertNotIn("&middot;", footer)

        # Tiny 1x1 PNG isolated inside a temporary MEDIA_ROOT
        import tempfile
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
            b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        cafe = CafeSettings.load()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                cafe.logo.save("test_logo_m7.png", SimpleUploadedFile("test_logo_m7.png", png_bytes, content_type="image/png"))
                try:
                    resp_logo = self.client.get("/")
                    self.assertEqual(resp_logo.status_code, 200)
                    self.assertContains(resp_logo, cafe.logo_thumb_url)
                finally:
                    if cafe.logo:
                        cafe.logo.delete(save=True)

    def test_no_safe_filter_in_templates(self):
        from pathlib import Path
        from django.conf import settings

        templates_dir = Path(settings.BASE_DIR) / "templates"
        for tpl in templates_dir.rglob("*.html"):
            content = tpl.read_text(encoding="utf-8")
            with self.subTest(template=str(tpl.relative_to(templates_dir))):
                self.assertNotIn("|safe", content)


class Milestone8DeploymentReadinessTests(TestCase):
    def _reload_settings(self, **env_overrides):
        import importlib
        import os
        from unittest.mock import patch

        import config.settings as settings_module

        env = {
            "DJANGO_SECRET_KEY": "test-secret-key-for-settings-reload",
            "DJANGO_DEBUG": "True",
            "DATABASE_URL": "",
        }
        env.update(env_overrides)
        saved_env = os.environ.copy()
        try:
            with patch("dotenv.load_dotenv", return_value=False):
                os.environ.update(env)
                reloaded = importlib.reload(settings_module)
                return {
                    "DATABASES": reloaded.DATABASES,
                    "MIDDLEWARE": list(reloaded.MIDDLEWARE),
                    "STORAGES": reloaded.STORAGES,
                    "LOGGING": reloaded.LOGGING,
                    "DEBUG": reloaded.DEBUG,
                }
        finally:
            os.environ.clear()
            os.environ.update(saved_env)
            with patch("dotenv.load_dotenv", return_value=False):
                importlib.reload(settings_module)

    def test_empty_database_url_uses_sqlite_with_timeout(self):
        cfg = self._reload_settings(DATABASE_URL="")
        default_db = cfg["DATABASES"]["default"]
        self.assertEqual(default_db["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(default_db["OPTIONS"]["timeout"], 20)

    def test_postgres_database_url_parsed_without_live_connection(self):
        cfg = self._reload_settings(
            DATABASE_URL="postgres://user:pass@db.example.com:5432/cafe"
        )
        default_db = cfg["DATABASES"]["default"]
        self.assertIn("postgresql", default_db["ENGINE"])
        self.assertEqual(default_db["NAME"], "cafe")
        self.assertEqual(default_db["USER"], "user")
        self.assertEqual(default_db["PASSWORD"], "pass")
        self.assertEqual(default_db["HOST"], "db.example.com")
        self.assertEqual(default_db["PORT"], 5432)
        self.assertEqual(default_db["CONN_MAX_AGE"], 600)
        self.assertTrue(default_db["CONN_HEALTH_CHECKS"])

    def test_whitenoise_middleware_follows_security_middleware(self):
        from django.conf import settings

        middleware = list(settings.MIDDLEWARE)
        sec_idx = middleware.index("django.middleware.security.SecurityMiddleware")
        wn_idx = middleware.index("whitenoise.middleware.WhiteNoiseMiddleware")
        self.assertEqual(wn_idx, sec_idx + 1)

    def test_storages_staticfiles_backend_depends_on_debug(self):
        dev_cfg = self._reload_settings(DJANGO_DEBUG="True")
        self.assertEqual(
            dev_cfg["STORAGES"]["default"]["BACKEND"],
            "django.core.files.storage.FileSystemStorage",
        )
        self.assertEqual(
            dev_cfg["STORAGES"]["staticfiles"]["BACKEND"],
            "django.contrib.staticfiles.storage.StaticFilesStorage",
        )

        prod_cfg = self._reload_settings(DJANGO_DEBUG="False")
        self.assertEqual(
            prod_cfg["STORAGES"]["default"]["BACKEND"],
            "django.core.files.storage.FileSystemStorage",
        )
        self.assertEqual(
            prod_cfg["STORAGES"]["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )

    def test_logging_defines_console_handler_and_app_loggers(self):
        from django.conf import settings

        logging_cfg = getattr(settings, "LOGGING", {})
        self.assertIn("handlers", logging_cfg)
        self.assertIn("console", logging_cfg["handlers"])
        self.assertEqual(
            logging_cfg["handlers"]["console"]["class"],
            "logging.StreamHandler",
        )
        loggers = logging_cfg.get("loggers", {})
        for app_name in ("core", "reservations", "menu", "offers", "announcements"):
            with self.subTest(logger=app_name):
                self.assertIn(app_name, loggers)
                self.assertEqual(loggers[app_name]["level"], "INFO")
        self.assertEqual(loggers["django"]["level"], "WARNING")
        self.assertEqual(logging_cfg["root"]["level"], "WARNING")

    def test_procfile_and_requirements_contain_deployment_dependencies(self):
        from pathlib import Path
        from django.conf import settings

        base = Path(settings.BASE_DIR)
        procfile = (base / "Procfile").read_text(encoding="utf-8").strip()
        self.assertEqual(
            procfile,
            "web: gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 60",
        )

        reqs = (base / "requirements.txt").read_text(encoding="utf-8")
        for pin in (
            "dj-database-url==3.2.0",
            "gunicorn==27.0.1",
            "psycopg[binary]==3.3.11",
            "whitenoise==6.12.0",
        ):
            with self.subTest(pin=pin):
                self.assertIn(pin, reqs)


class FinalReviewRegressionTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        CafeSettings.load()

    def test_home_hides_featured_items_from_inactive_categories(self):
        active_cat = Category.objects.create(name="Active Coffee", is_active=True)
        inactive_cat = Category.objects.create(name="Hidden Drinks", is_active=False)
        MenuItem.objects.create(
            category=active_cat, name="Visible Featured", price="150.00", is_available=True, is_featured=True
        )
        MenuItem.objects.create(
            category=inactive_cat, name="Hidden Featured", price="190.00", is_available=True, is_featured=True
        )
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Visible Featured")
        self.assertNotContains(resp, "Hidden Featured")

    def test_map_embed_rejects_duplicate_output_query_param(self):
        from django.core.exceptions import ValidationError
        from core.validators import validate_map_embed_url

        with self.assertRaises(ValidationError):
            validate_map_embed_url("https://maps.google.com/maps?q=cafe&output=embed&output=html")

    def test_dashboard_login_has_inline_favicon(self):
        resp = self.client.get("/dashboard/login/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'rel="icon" type="image/svg+xml"')

    def test_cafe_settings_admin_includes_cancellation_cutoff_hours(self):
        from django.contrib import admin

        model_admin = admin.site._registry[CafeSettings]
        all_fields = [f for _, opts in model_admin.fieldsets for f in opts["fields"]]
        self.assertIn("cancellation_cutoff_hours", all_fields)


class DatabaseSettingsTests(SimpleTestCase):
    def test_postgres_disables_server_side_cursors(self):
        import os
        from unittest import mock
        from config.settings import build_database_config

        env = {"DJANGO_SECRET_KEY": "test-key", "DATABASE_URL": "postgresql://u:p@localhost:5432/db"}
        with mock.patch.dict(os.environ, env, clear=False):
            parsed = build_database_config(env["DATABASE_URL"])
        self.assertTrue(parsed["default"]["DISABLE_SERVER_SIDE_CURSORS"])
        self.assertTrue(parsed["default"]["CONN_HEALTH_CHECKS"])

    def test_conn_health_checks_can_be_disabled_via_env(self):
        import os
        from unittest import mock
        from config.settings import build_database_config

        with mock.patch.dict(os.environ, {"DJANGO_DB_CONN_HEALTH_CHECKS": "False"}, clear=False):
            parsed = build_database_config("postgresql://u:p@localhost:5432/db")
        self.assertFalse(parsed["default"]["CONN_HEALTH_CHECKS"])


class DashboardQueryCountTests(TestCase):
    def setUp(self):
        from .models import ContactInquiry

        self.cafe = CafeSettings.load()
        self.staff_user = User.objects.create_user(
            username="dashqstaff", password="StrongPass!2026", is_staff=True
        )
        self.client.force_login(self.staff_user)
        self.table = CafeTable.objects.create(table_number="Q1", capacity=4)
        today = timezone.localdate()
        Reservation.objects.create(
            table=self.table,
            customer_name="Pending Guest",
            email="p@example.com",
            phone="9876543210",
            booking_date=today,
            booking_time="12:00",
            end_time="13:30",
            number_of_guests=2,
            status=Reservation.Status.PENDING,
        )
        Reservation.objects.create(
            table=self.table,
            customer_name="Confirmed Guest",
            email="c@example.com",
            phone="9876543211",
            booking_date=today + timedelta(days=1),
            booking_time="14:00",
            end_time="15:30",
            number_of_guests=2,
            status=Reservation.Status.CONFIRMED,
        )
        self.cat_coffee = Category.objects.create(name="Coffee")
        self.cat_tea = Category.objects.create(name="Tea")
        MenuItem.objects.create(category=self.cat_coffee, name="Latte", price="150")
        Offer.objects.create(
            name="Happy Hour",
            description="Test offer",
            discount_type=Offer.DiscountType.PERCENTAGE,
            discount_value="10.00",
            start_date=today,
            expiry_date=today + timedelta(days=5),
            is_active=True,
        )
        for i in range(22):
            ContactInquiry.objects.create(
                name=f"Sender {i}",
                email=f"sender{i}@example.com",
                subject=f"Subject {i}",
                message="Hello",
                is_resolved=(i % 2 == 0),
            )

    def test_dashboard_query_count_and_context(self):
        # 2 auth (session + user) + 0 CafeSettings (cached) + 1 Reservation aggregate
        # + 1 MenuItem count + 1 Offer count + 1 ContactInquiry count + 1 today_reservations = 7
        with self.assertNumQueries(7):
            resp = self.client.get("/dashboard/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["total_reservations"], 2)
        self.assertEqual(resp.context["pending_reservations"], 1)
        self.assertEqual(resp.context["confirmed_reservations"], 1)
        self.assertEqual(resp.context["total_menu_items"], 1)
        self.assertEqual(resp.context["active_offers"], 1)
        self.assertEqual(resp.context["open_inquiries"], 11)
        self.assertEqual(len(resp.context["today_reservations"]), 1)

    def test_dashboard_inquiries_query_count_and_pagination_edge_cases(self):
        # 2 auth + 0 CafeSettings (cached) + 1 conditional aggregate + 1 page query = 4
        with self.assertNumQueries(4):
            resp = self.client.get("/dashboard/inquiries/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["total_count"], 22)
        self.assertEqual(resp.context["open_count"], 11)
        self.assertEqual(resp.context["resolved_count"], 11)
        self.assertEqual(resp.context["page_obj"].number, 1)
        self.assertEqual(resp.context["page_obj"].paginator.count, 22)
        self.assertEqual(len(resp.context["page_obj"].object_list), 20)

        with self.assertNumQueries(4):
            open_resp = self.client.get("/dashboard/inquiries/?status=open")
        self.assertEqual(open_resp.status_code, 200)
        self.assertEqual(open_resp.context["page_obj"].paginator.count, 11)
        self.assertEqual(len(open_resp.context["page_obj"].object_list), 11)

        with self.assertNumQueries(4):
            resolved_resp = self.client.get("/dashboard/inquiries/?status=resolved")
        self.assertEqual(resolved_resp.status_code, 200)
        self.assertEqual(resolved_resp.context["page_obj"].paginator.count, 11)

        # Out-of-range page clamps to last page; invalid page returns page 1
        out_of_range = self.client.get("/dashboard/inquiries/?page=999")
        self.assertEqual(out_of_range.status_code, 200)
        self.assertEqual(out_of_range.context["page_obj"].number, 2)
        self.assertEqual(len(out_of_range.context["page_obj"].object_list), 2)

        invalid_page = self.client.get("/dashboard/inquiries/?page=abc")
        self.assertEqual(invalid_page.status_code, 200)
        self.assertEqual(invalid_page.context["page_obj"].number, 1)
        self.assertEqual(len(invalid_page.context["page_obj"].object_list), 20)

    def test_dashboard_menu_evaluates_categories_once_and_paginates(self):
        for i in range(24):
            MenuItem.objects.create(
                category=self.cat_coffee,
                name=f"Brew Item {i:02d}",
                description="Rich coffee brew",
                price="140",
                is_available=True,
            )

        # 2 auth + 0 CafeSettings (cached) + 1 Category list + 1 MenuItem count + 1 MenuItem page = 5
        with self.assertNumQueries(5):
            resp = self.client.get("/dashboard/menu/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["page_obj"].object_list), 20)
        self.assertEqual(resp.context["page_obj"].paginator.count, 25)
        self.assertEqual(len(resp.context["items"]), 20)

        # Preserves q and category filters in page 2 link
        filtered = self.client.get(
            f"/dashboard/menu/?q=Brew&category={self.cat_coffee.pk}"
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.context["page_obj"].paginator.count, 24)
        self.assertContains(
            filtered,
            f"?page=2&amp;q=Brew&amp;category={self.cat_coffee.pk}",
        )

        # Page 2 returns remaining 4 items
        page2 = self.client.get(
            f"/dashboard/menu/?page=2&q=Brew&category={self.cat_coffee.pk}"
        )
        self.assertEqual(page2.status_code, 200)
        self.assertEqual(len(page2.context["page_obj"].object_list), 4)

    def test_dashboard_menu_post_valid_and_invalid_category(self):
        valid_resp = self.client.post(
            "/dashboard/menu/",
            {
                "category": self.cat_tea.pk,
                "name": "Jasmine Tea",
                "description": "Fragrant green tea",
                "price": "110.00",
                "is_available": True,
                "is_featured": False,
            },
        )
        self.assertEqual(valid_resp.status_code, 302)
        self.assertTrue(
            MenuItem.objects.filter(name="Jasmine Tea", category=self.cat_tea).exists()
        )

        invalid_resp = self.client.post(
            "/dashboard/menu/",
            {
                "category": 999999,
                "name": "Bad Category Item",
                "description": "Should fail",
                "price": "110.00",
                "is_available": True,
            },
        )
        self.assertEqual(invalid_resp.status_code, 200)
        self.assertTrue(invalid_resp.context["form"].errors.get("category"))
        self.assertFalse(MenuItem.objects.filter(name="Bad Category Item").exists())

    def test_dashboard_menu_thumbnail_attributes(self):
        MenuItem.objects.filter(name="Latte").update(image="menu/latte.jpg")
        resp = self.client.get("/dashboard/menu/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'loading="lazy"')
        self.assertContains(resp, 'width="48"')
        self.assertContains(resp, 'height="48"')
        self.assertContains(resp, 'decoding="async"')


class CacheLayerTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.today = timezone.localdate()
        self.tomorrow = self.today + timedelta(days=1)
        now = timezone.now()
        self.cafe = CafeSettings.load()
        self.cafe.name = "Warm Roast"
        self.cafe.opening_time = "09:00"
        self.cafe.closing_time = "22:00"
        self.cafe.is_open = True
        self.cafe.reservation_duration_minutes = 90
        self.cafe.save()

        self.coffee = Category.objects.create(name="Coffee", is_active=True)
        self.tea = Category.objects.create(name="Tea", is_active=True)
        self.latte = MenuItem.objects.create(
            category=self.coffee,
            name="House Latte",
            description="Velvety espresso",
            price="160.00",
            is_available=True,
            is_featured=True,
        )
        self.chai = MenuItem.objects.create(
            category=self.tea,
            name="Masala Chai",
            description="Spiced tea",
            price="120.00",
            is_available=True,
            is_featured=False,
        )
        self.offer = Offer.objects.create(
            name="Morning Special",
            description="10% off mornings",
            discount_type=Offer.DiscountType.PERCENTAGE,
            discount_value="10.00",
            start_date=self.today,
            expiry_date=self.today + timedelta(days=5),
            is_active=True,
        )
        self.announcement = Announcement.objects.create(
            title="Live Jazz Friday",
            message="Starts at 7 PM",
            publish_at=now - timedelta(hours=1),
            expiry_at=now + timedelta(days=3),
            is_active=True,
        )
        self.table = CafeTable.objects.create(table_number="C1", capacity=4, is_active=True)

    def tearDown(self):
        from django.core.cache import cache

        cache.clear()

    def test_cache_module_keys_and_helpers(self):
        from core.cache import (
            CACHE_KEYS,
            get_active_announcements,
            get_active_categories,
            get_active_offers,
            get_cafe_settings,
            get_featured_menu_items,
            get_menu_page_cached,
        )

        self.assertIn("cafe_settings", CACHE_KEYS)
        self.assertIn("active_categories", CACHE_KEYS)
        self.assertIn("featured_menu_items", CACHE_KEYS)
        self.assertIn("home_offers", CACHE_KEYS)
        self.assertIn("home_announcements", CACHE_KEYS)
        self.assertIn("menu_items_version", CACHE_KEYS)

        self.assertEqual(get_cafe_settings().name, "Warm Roast")
        self.assertEqual(len(get_active_categories()), 2)
        self.assertEqual(len(get_featured_menu_items()), 1)
        self.assertEqual(len(get_active_offers(limit=6)), 1)
        self.assertEqual(len(get_active_announcements(limit=5)), 1)
        page_data = get_menu_page_cached(None, 1, per_page=12)
        self.assertEqual(len(page_data["items"]), 2)
        self.assertEqual(page_data["total_count"], 2)

    def test_second_home_get_uses_zero_db_queries(self):
        first = self.client.get("/")
        self.assertEqual(first.status_code, 200)
        self.assertContains(first, "Warm Roast")
        self.assertContains(first, "House Latte")
        self.assertContains(first, "Morning Special")
        self.assertContains(first, "Live Jazz Friday")

        with self.assertNumQueries(0):
            second = self.client.get("/")
        self.assertEqual(second.status_code, 200)
        self.assertContains(second, "Warm Roast")

    def test_second_menu_get_uses_zero_db_queries(self):
        first = self.client.get("/menu/")
        self.assertEqual(first.status_code, 200)
        self.assertContains(first, "House Latte")
        self.assertContains(first, "Masala Chai")

        with self.assertNumQueries(0):
            second = self.client.get("/menu/")
        self.assertEqual(second.status_code, 200)
        self.assertContains(second, "House Latte")

        # Category-filtered menu also hits 0 queries on second request
        cat_url = f"/menu/?category={self.coffee.pk}"
        self.assertEqual(self.client.get(cat_url).status_code, 200)
        with self.assertNumQueries(0):
            cat_second = self.client.get(cat_url)
        self.assertEqual(cat_second.status_code, 200)
        self.assertContains(cat_second, "House Latte")
        self.assertNotContains(cat_second, "Masala Chai")

    def test_secondary_pages_use_zero_queries_for_cached_cafe_settings(self):
        # Warm CafeSettings cache once
        self.assertEqual(self.client.get("/").status_code, 200)
        for url in ("/about/", "/reservation/", "/booking-status/", "/contact/"):
            with self.subTest(url=url):
                with self.assertNumQueries(0):
                    resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)

    def test_cafe_settings_save_invalidates_cache_and_availability(self):
        # Warm cache
        home1 = self.client.get("/")
        self.assertContains(home1, "Warm Roast")
        avail_url = f"/api/reservations/availability/?date={self.tomorrow.isoformat()}&time=10:00&guests=2"
        self.assertEqual(self.client.get(avail_url).status_code, 200)

        # Update opening_time & name -> invalidates immediately
        self.cafe.name = "Midnight Brew"
        self.cafe.opening_time = "12:00"
        self.cafe.save()

        home2 = self.client.get("/")
        self.assertContains(home2, "Midnight Brew")
        avail2 = self.client.get(avail_url)
        self.assertEqual(avail2.status_code, 400)
        self.assertEqual(avail2.json()["code"], "outside_hours")

        # Close cafe -> immediately blocks availability
        self.cafe.is_open = False
        self.cafe.save()
        avail3 = self.client.get(avail_url)
        self.assertEqual(avail3.status_code, 400)
        self.assertEqual(avail3.json()["code"], "closed")

    def test_category_menuitem_offer_announcement_signals_invalidate_cache(self):
        # Warm home and menu caches
        self.client.get("/")
        self.client.get("/menu/")

        # MenuItem save invalidates featured + menu page
        self.latte.name = "Signature Vanilla Latte"
        self.latte.save()
        self.assertContains(self.client.get("/"), "Signature Vanilla Latte")
        self.assertContains(self.client.get("/menu/"), "Signature Vanilla Latte")

        # MenuItem delete invalidates
        self.latte.delete()
        self.assertNotContains(self.client.get("/"), "Signature Vanilla Latte")
        self.assertNotContains(self.client.get("/menu/"), "Signature Vanilla Latte")

        # Category save (deactivate) invalidates categories + menu page
        self.tea.is_active = False
        self.tea.save()
        menu_after_cat = self.client.get("/menu/")
        self.assertNotContains(menu_after_cat, "Masala Chai")
        self.assertNotContains(menu_after_cat, f"?category={self.tea.pk}")

        # Category delete invalidates
        extra_cat = Category.objects.create(name="Pastries", is_active=True)
        self.assertContains(self.client.get("/menu/"), "Pastries")
        extra_cat.delete()
        self.assertNotContains(self.client.get("/menu/"), "Pastries")

        # Offer save & delete invalidates home offers
        self.offer.name = "Weekend Deal"
        self.offer.save()
        self.assertContains(self.client.get("/"), "Weekend Deal")
        self.offer.delete()
        self.assertNotContains(self.client.get("/"), "Weekend Deal")

        # Announcement save & delete invalidates home announcements
        self.announcement.title = "Acoustic Sunday"
        self.announcement.save()
        self.assertContains(self.client.get("/"), "Acoustic Sunday")
        self.announcement.delete()
        self.assertNotContains(self.client.get("/"), "Acoustic Sunday")

    def test_availability_never_cached_reflects_new_reservation_immediately(self):
        avail_url = f"/api/reservations/availability/?date={self.tomorrow.isoformat()}&time=12:00&guests=2"
        first = self.client.get(avail_url)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(len(first.json()["tables"]), 1)

        Reservation.objects.create(
            table=self.table,
            customer_name="Blocker",
            email="blocker@example.com",
            phone="9876543210",
            booking_date=self.tomorrow,
            booking_time="12:00",
            end_time="13:30",
            number_of_guests=2,
            status=Reservation.Status.CONFIRMED,
        )

        # Must execute DB availability query and immediately reflect booked table
        with self.assertNumQueries(1):
            second = self.client.get(avail_url)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["tables"], [])

    def test_execute_menu_import_invalidates_menu_cache_after_commit(self):
        from menu.csv_import import execute_menu_import

        # Warm menu cache
        initial_menu = self.client.get("/menu/")
        self.assertNotContains(initial_menu, "CSV Flat White")

        raw_rows = [
            {
                "row_number": 2,
                "name": "CSV Flat White",
                "description": "Imported microfoam",
                "category": "Coffee",
                "price": "190.00",
                "is_available": "true",
                "is_featured": "true",
            }
        ]
        with self.captureOnCommitCallbacks(execute=True):
            result = execute_menu_import(raw_rows)
        self.assertEqual(result["created"], 1)

        self.assertContains(self.client.get("/menu/"), "CSV Flat White")
        self.assertContains(self.client.get("/"), "CSV Flat White")

    def test_menu_search_bypasses_page_cache(self):
        # Warm unfiltered menu cache
        self.assertContains(self.client.get("/menu/"), "House Latte")

        # Update via QuerySet.update() (bypasses post_save) to prove search hits DB directly
        MenuItem.objects.filter(pk=self.latte.pk).update(name="Fresh Roasted Latte")
        search_resp = self.client.get("/menu/?q=Fresh")
        self.assertEqual(search_resp.status_code, 200)
        self.assertContains(search_resp, "Fresh Roasted Latte")
        self.assertNotContains(search_resp, "Masala Chai")

    def test_offers_page_not_truncated_by_home_offer_limit(self):
        for i in range(8):
            Offer.objects.create(
                name=f"Extra Offer {i}",
                description="Promo",
                discount_type=Offer.DiscountType.FIXED,
                discount_value="20.00",
                start_date=self.today,
                expiry_date=self.today + timedelta(days=5),
                is_active=True,
            )
        home_resp = self.client.get("/")
        self.assertEqual(len(home_resp.context["offers"]), 6)

        offers_resp = self.client.get("/offers/")
        self.assertEqual(len(offers_resp.context["offers"]), 9)

    def test_menu_page_normalization_and_nonexistent_category(self):
        from django.core.cache import cache

        out_of_range = self.client.get("/menu/?page=999")
        self.assertEqual(out_of_range.status_code, 200)
        self.assertEqual(out_of_range.context["page_obj"].number, 1)

        invalid_page = self.client.get("/menu/?page=abc")
        self.assertEqual(invalid_page.status_code, 200)
        self.assertEqual(invalid_page.context["page_obj"].number, 1)

        # Ensure arbitrary page=999 didn't create a separate cache key
        keys = list(getattr(cache, "_cache", {}).keys())
        self.assertFalse(any(":999:" in str(k) for k in keys))

        missing_cat = self.client.get("/menu/?category=999999")
        self.assertEqual(missing_cat.status_code, 200)
        self.assertEqual(len(missing_cat.context["page_obj"].object_list), 0)

    def test_get_cafe_settings_returns_typed_times_on_fresh_singleton(self):
        from datetime import time as dt_time

        from django.core.cache import cache

        from core.cache import get_cafe_settings

        CafeSettings.objects.all().delete()
        cache.clear()
        fresh = get_cafe_settings()
        self.assertIsInstance(fresh.opening_time, dt_time)
        self.assertIsInstance(fresh.closing_time, dt_time)
        # Cached copy also keeps proper Python time types
        cached = get_cafe_settings()
        self.assertIsInstance(cached.opening_time, dt_time)
        self.assertIsInstance(cached.closing_time, dt_time)

    def test_admin_cafe_api_bypasses_cache_for_get_and_patch(self):
        from datetime import time as dt_time

        admin_user = User.objects.create_superuser(
            username="cacheadmin",
            email="cacheadmin@example.com",
            password="StrongPass!2026",
        )
        self.client.force_login(admin_user)

        # Prime cache with stale state (name="Warm Roast", is_open=True, opening_time=09:00)
        cached_before = CafeSettings.load()
        self.assertEqual(cached_before.name, "Warm Roast")
        self.assertTrue(cached_before.is_open)

        # Update DB directly bypassing post_save signal (simulates multi-worker stale cache)
        CafeSettings.objects.filter(pk=1).update(
            name="DB Fresh Name",
            is_open=False,
            opening_time=dt_time(11, 0),
        )

        get_resp = self.client.get("/api/admin/cafe/")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["name"], "DB Fresh Name")
        self.assertFalse(get_resp.json()["is_open"])
        self.assertEqual(get_resp.json()["opening_time"], "11:00:00")

        # PATCH only description; fresh DB fields must not revert to stale cached values
        patch_resp = self.client.patch(
            "/api/admin/cafe/",
            {"description": "Updated via API"},
            content_type="application/json",
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertEqual(patch_resp.json()["description"], "Updated via API")
        self.assertEqual(patch_resp.json()["name"], "DB Fresh Name")
        self.assertFalse(patch_resp.json()["is_open"])
        self.assertEqual(patch_resp.json()["opening_time"], "11:00:00")

        fresh_row = CafeSettings.objects.get(pk=1)
        self.assertEqual(fresh_row.name, "DB Fresh Name")
        self.assertFalse(fresh_row.is_open)
        self.assertEqual(fresh_row.opening_time, dt_time(11, 0))
        self.assertEqual(fresh_row.description, "Updated via API")

        # Public cached endpoint now sees fresh invalidated state after PATCH save
        public_resp = self.client.get("/api/cafe/")
        self.assertEqual(public_resp.status_code, 200)
        self.assertEqual(public_resp.json()["name"], "DB Fresh Name")
        self.assertFalse(public_resp.json()["is_open"])


class ImageOptimizationTests(TestCase):
    def setUp(self):
        import tempfile

        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.media_override = override_settings(MEDIA_ROOT=self.media_dir.name)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)

        self.cafe = CafeSettings.load()
        self.category = Category.objects.create(name="Drinks")

    def _create_image_bytes(self, fmt, size, mode="RGB", color=(180, 90, 60)):
        from io import BytesIO
        import random
        from PIL import Image

        rng = random.Random(42)
        img = Image.new(mode, size, color)
        if mode == "RGB" and size[0] >= 200:
            # Add deterministic texture so JPEG/WebP compression comparison is realistic
            pixels = img.load()
            for y in range(0, size[1], 8):
                for x in range(0, size[0], 8):
                    v = rng.randint(0, 255)
                    for dy in range(min(8, size[1] - y)):
                        for dx in range(min(8, size[0] - x)):
                            pixels[x + dx, y + dy] = (v, (v * 2) % 255, (v * 3) % 255)
        elif mode == "RGBA":
            # Keep corners transparent to verify alpha preservation
            pixels = img.load()
            for y in range(size[1] // 4):
                for x in range(size[0] // 4):
                    pixels[x, y] = (0, 0, 0, 0)
        buf = BytesIO()
        save_kwargs = {"quality": 92} if fmt == "JPEG" else {}
        img.save(buf, format=fmt, **save_kwargs)
        return buf.getvalue()

    def _url_to_path(self, url):
        import os
        from urllib.parse import unquote
        from django.conf import settings

        prefix = "/" + settings.MEDIA_URL.lstrip("/")
        rel = unquote(url.removeprefix(prefix))
        return os.path.join(self.media_dir.name, *rel.split("/"))

    def test_ensure_webp_thumbnail_resizes_large_jpeg_and_shrinks_bytes(self):
        import os
        from django.core.files.base import ContentFile
        from PIL import Image
        from core.images import ensure_webp_thumbnail

        data = self._create_image_bytes("JPEG", (1200, 1200), mode="RGB")
        item = MenuItem.objects.create(
            category=self.category,
            name="Large Shake",
            price="220",
            image=ContentFile(data, name="large_shake.jpg"),
        )

        thumb_url = ensure_webp_thumbnail(
            item.image, max_size=(640, 480), quality=80, suffix="card"
        )
        self.assertIn("/thumbs/", thumb_url)
        self.assertTrue(thumb_url.endswith(".webp"))

        thumb_path = self._url_to_path(thumb_url)
        self.assertTrue(os.path.exists(thumb_path))
        self.assertLess(os.path.getsize(thumb_path), os.path.getsize(item.image.path))
        with Image.open(thumb_path) as thumb:
            self.assertEqual(thumb.format, "WEBP")
            self.assertLessEqual(thumb.width, 640)
            self.assertLessEqual(thumb.height, 480)

    def test_ensure_webp_thumbnail_preserves_alpha_for_rgba_png_and_webp(self):
        from django.core.files.base import ContentFile
        from PIL import Image
        from core.images import ensure_webp_thumbnail

        for ext, fmt in (("png", "PNG"), ("webp", "WEBP")):
            with self.subTest(fmt=fmt):
                data = self._create_image_bytes(
                    fmt, (512, 512), mode="RGBA", color=(120, 60, 40, 255)
                )
                self.cafe.logo.save(f"logo_{ext}.{ext}", ContentFile(data), save=True)

                thumb_url = ensure_webp_thumbnail(
                    self.cafe.logo, max_size=(96, 96), quality=82, suffix="96"
                )
                thumb_path = self._url_to_path(thumb_url)
                with Image.open(thumb_path) as thumb:
                    self.assertEqual(thumb.format, "WEBP")
                    self.assertLessEqual(thumb.width, 96)
                    self.assertLessEqual(thumb.height, 96)
                    self.assertIn("A", thumb.getbands())
                    self.assertEqual(thumb.convert("RGBA").getpixel((0, 0))[3], 0)

    def test_ensure_webp_thumbnail_handles_blank_missing_and_corrupt_files(self):
        import os
        from django.core.files.base import ContentFile
        from core.images import ensure_webp_thumbnail

        blank_item = MenuItem.objects.create(
            category=self.category, name="No Image", price="90"
        )
        self.assertEqual(
            ensure_webp_thumbnail(
                blank_item.image, max_size=(640, 480), quality=80, suffix="card"
            ),
            "",
        )

        # Missing file on disk
        MenuItem.objects.filter(pk=blank_item.pk).update(image="menu/does-not-exist.jpg")
        blank_item.refresh_from_db()
        self.assertEqual(
            ensure_webp_thumbnail(
                blank_item.image, max_size=(640, 480), quality=80, suffix="card"
            ),
            blank_item.image.url,
        )

        # Corrupt / non-image bytes
        corrupt_item = MenuItem.objects.create(
            category=self.category,
            name="Corrupt Image",
            price="100",
            image=ContentFile(b"not-a-valid-image", name="corrupt.jpg"),
        )
        self.assertTrue(os.path.exists(corrupt_item.image.path))
        self.assertEqual(
            ensure_webp_thumbnail(
                corrupt_item.image, max_size=(640, 480), quality=80, suffix="card"
            ),
            corrupt_item.image.url,
        )

    def test_ensure_webp_thumbnail_unicode_filename_is_url_safe(self):
        import os
        from django.core.files.base import ContentFile
        from core.images import ensure_webp_thumbnail

        data = self._create_image_bytes("JPEG", (800, 600), mode="RGB")
        item = MenuItem.objects.create(
            category=self.category,
            name="Café Latte",
            price="180",
            image=ContentFile(data, name="Café_Latte.jpeg"),
        )
        thumb_url = ensure_webp_thumbnail(
            item.image, max_size=(640, 480), quality=80, suffix="card"
        )
        self.assertIn("%C3%A9", thumb_url)
        self.assertTrue(os.path.exists(self._url_to_path(thumb_url)))

    def test_ensure_webp_thumbnail_skips_fresh_and_regenerates_when_stale(self):
        import os
        import time
        from django.core.files.base import ContentFile
        from core.images import ensure_webp_thumbnail

        data = self._create_image_bytes("JPEG", (900, 900), mode="RGB")
        item = MenuItem.objects.create(
            category=self.category,
            name="Cold Brew",
            price="190",
            image=ContentFile(data, name="cold_brew.jpg"),
        )
        url1 = ensure_webp_thumbnail(
            item.image, max_size=(640, 480), quality=80, suffix="card"
        )
        thumb_path = self._url_to_path(url1)
        mtime1 = os.stat(thumb_path).st_mtime_ns

        # Second call with fresh thumbnail should not rewrite the file
        url2 = ensure_webp_thumbnail(
            item.image, max_size=(640, 480), quality=80, suffix="card"
        )
        self.assertEqual(url1, url2)
        self.assertEqual(os.stat(thumb_path).st_mtime_ns, mtime1)

        # Bump source mtime into the future to force regeneration
        future = time.time() + 10
        os.utime(item.image.path, (future, future))
        ensure_webp_thumbnail(
            item.image, max_size=(640, 480), quality=80, suffix="card"
        )
        self.assertGreater(os.stat(thumb_path).st_mtime_ns, mtime1)

    def test_model_properties_and_templates_use_thumbnails_and_img_attrs(self):
        from django.core.files.base import ContentFile

        logo_data = self._create_image_bytes(
            "PNG", (300, 300), mode="RGBA", color=(100, 60, 30, 255)
        )
        self.cafe.logo.save("cafelogo.png", ContentFile(logo_data), save=True)

        img_data = self._create_image_bytes("JPEG", (900, 600), mode="RGB")
        items = []
        for i in range(5):
            items.append(
                MenuItem.objects.create(
                    category=self.category,
                    name=f"Dish {i}",
                    price="150",
                    is_available=True,
                    is_featured=True,
                    image=ContentFile(img_data, name=f"dish_{i}.jpg"),
                )
            )

        logo_url = self.cafe.logo_thumb_url
        card_url = items[0].card_image_url
        mini_url = items[0].thumb_image_url
        self.assertIn("/thumbs/", logo_url)
        self.assertIn("/thumbs/", card_url)
        self.assertIn("/thumbs/", mini_url)

        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, f'src="{logo_url}"')
        self.assertContains(home, 'width="34" height="34" decoding="async"')
        self.assertContains(home, f'src="{card_url}"')
        self.assertContains(home, 'width="304" height="210" decoding="async"')
        self.assertContains(home, 'loading="eager" fetchpriority="high"')
        self.assertContains(home, 'loading="lazy"')

        menu = self.client.get("/menu/")
        self.assertEqual(menu.status_code, 200)
        self.assertContains(menu, f'src="{logo_url}"')
        self.assertContains(menu, f'src="{card_url}"')
        self.assertContains(menu, 'width="414" height="210" decoding="async"')
        self.assertContains(menu, 'loading="eager" fetchpriority="high"')
        self.assertContains(menu, 'loading="lazy"')

        staff = User.objects.create_user(
            username="imgstaff", password="StrongPass!2026", is_staff=True
        )
        self.client.force_login(staff)
        dash_menu = self.client.get("/dashboard/menu/")
        self.assertEqual(dash_menu.status_code, 200)
        self.assertContains(dash_menu, f'src="{logo_url}"')
        self.assertContains(dash_menu, f'src="{mini_url}"')
        self.assertContains(dash_menu, 'width="48" height="48" loading="lazy" decoding="async"')

    def test_optimize_media_command_is_idempotent(self):
        from django.core.files.base import ContentFile

        logo_data = self._create_image_bytes(
            "PNG", (256, 256), mode="RGBA", color=(80, 40, 20, 255)
        )
        self.cafe.logo.save("cmd_logo.png", ContentFile(logo_data), save=True)
        img_data = self._create_image_bytes("JPEG", (1000, 800), mode="RGB")
        MenuItem.objects.create(
            category=self.category,
            name="Cmd Coffee",
            price="140",
            image=ContentFile(img_data, name="cmd_coffee.jpg"),
        )

        out1 = StringIO()
        call_command("optimize_media", stdout=out1)
        self.assertIn("Generated: 3", out1.getvalue())

        out2 = StringIO()
        call_command("optimize_media", stdout=out2)
        self.assertIn("Generated: 0", out2.getvalue())
        self.assertIn("Skipped (fresh): 3", out2.getvalue())

    def test_ensure_webp_thumbnail_sets_readable_file_permissions(self):
        from unittest.mock import patch
        from django.core.files.base import ContentFile
        from core.images import ensure_webp_thumbnail

        data = self._create_image_bytes("JPEG", (800, 600), mode="RGB")
        item = MenuItem.objects.create(
            category=self.category,
            name="Chmod Coffee",
            price="150",
            image=ContentFile(data, name="chmod_coffee.jpg"),
        )

        with override_settings(FILE_UPLOAD_PERMISSIONS=0o640):
            with patch("core.images.os.chmod") as mock_chmod:
                thumb_url = ensure_webp_thumbnail(
                    item.image, max_size=(640, 480), quality=80, suffix="card"
                )
            self.assertIn("/thumbs/", thumb_url)
            mock_chmod.assert_called_once()
            self.assertEqual(mock_chmod.call_args.args[1], 0o640)

        # Default fallback when FILE_UPLOAD_PERMISSIONS is None
        with override_settings(FILE_UPLOAD_PERMISSIONS=None):
            with patch("core.images.os.chmod") as mock_chmod:
                ensure_webp_thumbnail(
                    item.image, max_size=(96, 96), quality=78, suffix="96"
                )
            mock_chmod.assert_called_once()
            self.assertEqual(mock_chmod.call_args.args[1], 0o644)


class FrontendOptimizationTests(TestCase):
    BOOTSTRAP_SRI = (
        "sha384-YvpcrYf0tY3lHB60NNkmXc5s9fDVZLESaAA55NDzOxhy9GkcIdslK1eN7N6jIeHz"
    )

    def setUp(self):
        CafeSettings.load()
        self.staff_user = User.objects.create_user(
            username="frontendstaff", password="StrongPass!2026", is_staff=True
        )

    def test_customer_pages_preconnect_defer_and_safe_speculation_rules(self):
        import json
        import re

        for url in ("/", "/menu/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode("utf-8")

                self.assertIn(
                    '<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>',
                    html,
                )

                script_match = re.search(
                    r'<script[^>]*src="https://cdn\.jsdelivr\.net/npm/bootstrap@5\.3\.3/dist/js/bootstrap\.bundle\.min\.js"[^>]*>',
                    html,
                )
                self.assertIsNotNone(script_match, "Expected Bootstrap bundle script tag.")
                script_tag = script_match.group(0)
                self.assertRegex(script_tag, r"\bdefer\b")
                self.assertIn(f'integrity="{self.BOOTSTRAP_SRI}"', script_tag)
                self.assertIn('crossorigin="anonymous"', script_tag)

                spec_match = re.search(
                    r'<script\s+type="speculationrules"[^>]*>(.*?)</script>',
                    html,
                    re.DOTALL,
                )
                self.assertIsNotNone(spec_match, "Expected speculationrules script tag.")
                rules = json.loads(spec_match.group(1))
                self.assertIn("prefetch", rules)
                self.assertNotIn("prerender", rules)
                self.assertEqual(len(rules["prefetch"]), 1)

                rule = rules["prefetch"][0]
                self.assertEqual(rule["source"], "document")
                self.assertEqual(rule["eagerness"], "moderate")

                conditions = rule["where"]["and"]
                self.assertIn({"href_matches": "/*"}, conditions)
                for excluded in (
                    "/dashboard/*",
                    "/api/*",
                    "/admin/*",
                    "/booking-status/cancel/*",
                    "/*?submitted=*",
                ):
                    self.assertIn(
                        {"not": {"href_matches": excluded}},
                        conditions,
                    )

    def test_dashboard_pages_preconnect_defer_and_no_speculation_rules(self):
        import re

        self.client.force_login(self.staff_user)
        response = self.client.get("/dashboard/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")

        self.assertIn(
            '<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>',
            html,
        )

        script_match = re.search(
            r'<script[^>]*src="https://cdn\.jsdelivr\.net/npm/bootstrap@5\.3\.3/dist/js/bootstrap\.bundle\.min\.js"[^>]*>',
            html,
        )
        self.assertIsNotNone(script_match, "Expected Bootstrap bundle script tag.")
        script_tag = script_match.group(0)
        self.assertRegex(script_tag, r"\bdefer\b")
        self.assertIn(f'integrity="{self.BOOTSTRAP_SRI}"', script_tag)
        self.assertIn('crossorigin="anonymous"', script_tag)

        self.assertNotIn('type="speculationrules"', html)





