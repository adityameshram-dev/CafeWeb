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
