from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Category, MenuItem


class MenuFilterAPITests(TestCase):
    def setUp(self):
        self.client_api = APIClient()
        self.admin = User.objects.create_superuser(
            username="menuadmin",
            email="menuadmin@example.com",
            password="StrongPass!2026",
        )
        self.coffee = Category.objects.create(name="Coffee", is_active=True)
        self.tea = Category.objects.create(name="Tea", is_active=True)

        self.espresso = MenuItem.objects.create(
            category=self.coffee,
            name="Espresso",
            price="120.00",
            is_available=True,
            is_featured=True,
        )
        self.latte = MenuItem.objects.create(
            category=self.coffee,
            name="Latte",
            price="160.00",
            is_available=True,
            is_featured=False,
        )
        self.sold_out_mocha = MenuItem.objects.create(
            category=self.coffee,
            name="Mocha",
            price="180.00",
            is_available=False,
            is_featured=True,
        )
        self.green_tea = MenuItem.objects.create(
            category=self.tea,
            name="Green Tea",
            price="110.00",
            is_available=True,
            is_featured=True,
        )

    def test_public_items_filter_by_category(self):
        resp = self.client_api.get(f"/api/menu/items/?category={self.coffee.pk}")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["count"], 2)
        names = {item["name"] for item in data["results"]}
        self.assertEqual(names, {"Espresso", "Latte"})

    def test_public_items_filter_by_is_featured(self):
        resp = self.client_api.get("/api/menu/items/?is_featured=true")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["count"], 2)
        names = {item["name"] for item in data["results"]}
        self.assertEqual(names, {"Espresso", "Green Tea"})

    def test_admin_items_filter_by_is_available(self):
        self.client_api.force_authenticate(user=self.admin)
        resp = self.client_api.get("/api/menu/admin/items/?is_available=false")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["name"], "Mocha")


class MenuCsvImportTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="owner",
            email="owner@cafe.test",
            password="StrongPass!2026",
            is_staff=True,
        )
        self.customer = User.objects.create_user(
            username="customer",
            email="customer@cafe.test",
            password="StrongPass!2026",
            is_staff=False,
        )
        self.inactive_staff = User.objects.create_user(
            username="inactive_owner",
            email="inactive@cafe.test",
            password="StrongPass!2026",
            is_staff=True,
            is_active=False,
        )
        self.coffee = Category.objects.create(name="Coffee", is_active=True)
        self.bakery = Category.objects.create(name="Bakery", is_active=True)
        self.existing_espresso = MenuItem.objects.create(
            category=self.coffee,
            name="Espresso",
            description="House shot",
            price="120.00",
            is_available=True,
            is_featured=False,
        )

    def _upload(self, content, filename="menu.csv", content_type="text/csv"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        raw = content.encode("utf-8") if isinstance(content, str) else content
        return SimpleUploadedFile(filename, raw, content_type=content_type)

    def test_permissions_block_anonymous_non_staff_and_inactive_staff(self):
        for url in ("/dashboard/menu/import/", "/dashboard/menu/import/sample/"):
            with self.subTest(url=url, user="anon"):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 302)
                self.assertIn("/dashboard/login/", resp["Location"])

            with self.subTest(url=url, user="non_staff"):
                self.client.force_login(self.customer)
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 302)
                self.assertIn("/dashboard/login/", resp["Location"])

            with self.subTest(url=url, user="inactive_staff"):
                self.client.force_login(self.inactive_staff)
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 302)
                self.assertIn("/dashboard/login/", resp["Location"])

            self.client.logout()

    def test_dashboard_menu_links_to_bulk_import_and_preserves_single_crud(self):
        self.client.force_login(self.staff)
        resp = self.client.get("/dashboard/menu/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "/dashboard/menu/import/")
        self.assertContains(resp, "Bulk Import Menu Items")

        # Single-item creation still works
        create = self.client.post(
            "/dashboard/menu/",
            {
                "category": self.coffee.pk,
                "name": "Americano",
                "description": "Long black",
                "price": "140.00",
                "is_available": "on",
            },
        )
        self.assertEqual(create.status_code, 302)
        item = MenuItem.objects.get(category=self.coffee, name="Americano")

        # Single-item edit still works
        edit = self.client.post(
            f"/dashboard/menu/{item.pk}/",
            {
                "category": self.coffee.pk,
                "name": "Iced Americano",
                "description": "Chilled long black",
                "price": "155.00",
                "is_available": "on",
                "is_featured": "on",
            },
        )
        self.assertEqual(edit.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.name, "Iced Americano")
        self.assertTrue(item.is_featured)

    def test_sample_csv_download(self):
        self.client.force_login(self.staff)
        resp = self.client.get("/dashboard/menu/import/sample/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp["Content-Type"])
        body = resp.content.decode("utf-8")
        self.assertIn("name,description,category,price,is_available,is_featured", body)

    def test_valid_csv_with_bom_preview_and_confirm_imports_all(self):
        from decimal import Decimal

        self.client.force_login(self.staff)
        csv_text = (
            "\ufeffname,description,category,price,is_available,is_featured\n"
            "Cappuccino,Silky microfoam,coffee,180.50,true,yes\n"
            "Butter Croissant,Flaky pastry,Bakery,140,,\n"
            "Cold Brew,Slow steeped,Coffee,210.00,0,1\n"
        )
        preview = self.client.post(
            "/dashboard/menu/import/",
            {"action": "preview", "csv_file": self._upload(csv_text)},
        )
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.context["preview_summary"]["ready"], 3)
        self.assertEqual(preview.context["preview_summary"]["skip"], 0)
        self.assertEqual(preview.context["preview_summary"]["error"], 0)
        # Preview MUST NOT write to DB yet
        self.assertEqual(MenuItem.objects.count(), 1)

        confirm = self.client.post("/dashboard/menu/import/", {"action": "confirm"})
        self.assertEqual(confirm.status_code, 200)
        summary = confirm.context["import_result"]
        self.assertEqual((summary["created"], summary["skipped"], summary["failed"]), (3, 0, 0))
        self.assertEqual(MenuItem.objects.count(), 4)

        capp = MenuItem.objects.get(name="Cappuccino")
        self.assertEqual(capp.category, self.coffee)
        self.assertEqual(capp.price, Decimal("180.50"))
        self.assertTrue(capp.is_available)
        self.assertTrue(capp.is_featured)

        croissant = MenuItem.objects.get(name="Butter Croissant")
        self.assertEqual(croissant.category, self.bakery)
        self.assertEqual(croissant.price, Decimal("140.00"))
        self.assertTrue(croissant.is_available)
        self.assertFalse(croissant.is_featured)

        cold_brew = MenuItem.objects.get(name="Cold Brew")
        self.assertFalse(cold_brew.is_available)
        self.assertTrue(cold_brew.is_featured)

        # Session cleared — repeating confirm does NOT re-import or duplicate
        repeat = self.client.post("/dashboard/menu/import/", {"action": "confirm"})
        self.assertEqual(repeat.status_code, 302)
        self.assertEqual(MenuItem.objects.count(), 4)

    def test_mixed_csv_reports_row_errors_unknown_categories_and_duplicates(self):
        self.client.force_login(self.staff)
        csv_text = (
            "name,description,category,price,is_available,is_featured\n"
            "Latte,Creamy coffee,Coffee,170.00,true,false\n"            # row 2: ready
            "latte,Duplicate in file,coffee,175.00,true,false\n"        # row 3: skip (in-file dup)
            "espresso,Existing item,Coffee,125.00,true,false\n"         # row 4: skip (DB dup)
            "Matcha,Unknown cat,Smoothies,220.00,true,false\n"          # row 5: error (unknown category)
            ",Missing name,Coffee,100.00,true,false\n"                  # row 6: error (required name)
            "Bagel,Bad price,Bakery,-10.00,true,false\n"                # row 7: error (negative price)
            "Muffin,Non numeric,Bakery,abc,true,false\n"                # row 8: error (invalid price)
            "Scone,Too many decimals,Bakery,99.123,true,false\n"        # row 9: error (3 decimals)
            "Tart,Bad bool,Bakery,150.00,maybe,false\n"                 # row 10: error (invalid boolean)
            f"{'X' * 151},Too long,Bakery,150.00,true,false\n"          # row 11: error (max_length)
            "Brioche,Missing cat,,150.00,true,false\n"                  # row 12: error (required category)
            "Brownie,Missing price,Bakery,,true,false\n"                # row 13: error (required price)
        )
        preview = self.client.post(
            "/dashboard/menu/import/",
            {"action": "preview", "csv_file": self._upload(csv_text)},
        )
        self.assertEqual(preview.status_code, 200)
        p_sum = preview.context["preview_summary"]
        self.assertEqual(p_sum["ready"], 1)
        self.assertEqual(p_sum["skip"], 2)
        self.assertEqual(p_sum["error"], 9)
        self.assertEqual(Category.objects.count(), 2)  # Never auto-creates unknown categories!

        by_row = {r["row_number"]: r for r in preview.context["preview_rows"]}
        self.assertEqual(by_row[2]["status"], "ready")
        self.assertEqual(by_row[3]["status"], "skip")
        self.assertEqual(by_row[4]["status"], "skip")
        self.assertIn("Unknown category", " ".join(by_row[5]["errors"]))
        self.assertIn("Name", " ".join(by_row[6]["errors"]))
        self.assertIn("negative", " ".join(by_row[7]["errors"]).lower())
        self.assertIn("valid price", " ".join(by_row[8]["errors"]).lower())
        self.assertIn("decimal", " ".join(by_row[9]["errors"]).lower())
        self.assertIn("is_available", " ".join(by_row[10]["errors"]).lower())
        self.assertIn("150", " ".join(by_row[11]["errors"]))
        self.assertIn("Category", " ".join(by_row[12]["errors"]))
        self.assertIn("Price", " ".join(by_row[13]["errors"]))

        confirm = self.client.post("/dashboard/menu/import/", {"action": "confirm"})
        self.assertEqual(confirm.status_code, 200)
        result = confirm.context["import_result"]
        self.assertEqual((result["created"], result["skipped"], result["failed"]), (1, 2, 9))
        self.assertEqual(MenuItem.objects.count(), 2)
        self.assertTrue(MenuItem.objects.filter(category=self.coffee, name="Latte").exists())
        self.assertEqual(Category.objects.count(), 2)

    def test_empty_header_only_bad_headers_non_csv_and_oversized_files_rejected(self):
        self.client.force_login(self.staff)
        cases = [
            ("empty", self._upload(""), "empty"),
            ("whitespace", self._upload("   \n\n  "), "empty"),
            ("header_only", self._upload("name,category,price\n"), "no data rows"),
            ("missing_col", self._upload("name,price\nLatte,150\n"), "missing required"),
            ("bad_ext", self._upload("name,category,price\nLatte,Coffee,150\n", filename="menu.txt", content_type="text/plain"), ".csv"),
            ("bad_utf8", self._upload(b"\xff\xfe\x00\x00invalid"), "utf-8"),
            ("oversized", self._upload("a" * (1024 * 1024 + 10)), "1 mb"),
        ]
        for label, fobj, expected in cases:
            with self.subTest(case=label):
                resp = self.client.post("/dashboard/menu/import/", {"action": "preview", "csv_file": fobj})
                self.assertEqual(resp.status_code, 200)
                self.assertIn(expected, resp.content.decode("utf-8").lower())
                self.assertEqual(MenuItem.objects.count(), 1)

    def test_row_limit_over_500_rejected(self):
        self.client.force_login(self.staff)
        rows = ["name,category,price"] + [f"Item {i},Coffee,100" for i in range(501)]
        resp = self.client.post(
            "/dashboard/menu/import/",
            {"action": "preview", "csv_file": self._upload("\n".join(rows))},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("500", resp.content.decode("utf-8"))
        self.assertEqual(MenuItem.objects.count(), 1)

    def test_cancel_clears_session_preview_without_importing(self):
        self.client.force_login(self.staff)
        csv_text = "name,category,price\nMocha,Coffee,190.00\n"
        self.client.post("/dashboard/menu/import/", {"action": "preview", "csv_file": self._upload(csv_text)})
        self.assertIn("menu_csv_import_rows", self.client.session)

        cancel = self.client.post("/dashboard/menu/import/", {"action": "cancel"})
        self.assertEqual(cancel.status_code, 302)
        self.assertNotIn("menu_csv_import_rows", self.client.session)
        self.assertEqual(MenuItem.objects.count(), 1)

    def test_confirm_revalidates_against_live_db_changes_after_preview(self):
        self.client.force_login(self.staff)
        temp_cat = Category.objects.create(name="Seasonal", is_active=True)
        csv_text = (
            "name,category,price\n"
            "Flat White,Coffee,170.00\n"
            "Pumpkin Latte,Seasonal,210.00\n"
        )
        preview = self.client.post("/dashboard/menu/import/", {"action": "preview", "csv_file": self._upload(csv_text)})
        self.assertEqual(preview.context["preview_summary"]["ready"], 2)

        # Mutate DB between preview and confirm!
        MenuItem.objects.create(category=self.coffee, name="Flat White", price="170.00")
        temp_cat.delete()

        confirm = self.client.post("/dashboard/menu/import/", {"action": "confirm"})
        self.assertEqual(confirm.status_code, 200)
        result = confirm.context["import_result"]
        self.assertEqual((result["created"], result["skipped"], result["failed"]), (0, 1, 1))
        self.assertEqual(MenuItem.objects.count(), 2)

