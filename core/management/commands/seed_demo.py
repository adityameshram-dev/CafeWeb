from datetime import time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from announcements.models import Announcement
from core.models import CafeSettings
from menu.models import Category, MenuItem
from offers.models import Offer
from reservations.models import CafeTable

DEMO_CAFE_SETTINGS = {
    "name": "Bean & Brew Cafe",
    "description": (
        "A cozy neighborhood specialty cafe serving freshly roasted espresso, "
        "slow-steeped cold brews, artisanal bakes, and warm hospitality."
    ),
    "address": "42 MG Road, Indiranagar, Bengaluru 560038",
    "phone": "+91 80 4123 5678",
    "email": "hello@beanandbrew.example",
    "opening_time": time(9, 0),
    "closing_time": time(22, 0),
    "is_open": True,
    "reservation_duration_minutes": 90,
}

DEMO_CATEGORIES = [
    ("Espresso & Coffee", "Rich single-origin espresso shots and milk-based classics.", 1),
    ("Tea & Cold Brews", "Slow-steeped cold brews, spiced teas, and refreshing coolers.", 2),
    ("Bakery & Bites", "Freshly baked croissants and savory cafe plates.", 3),
    ("Desserts", "House-made sweet treats to pair with your favorite brew.", 4),
]

DEMO_MENU_ITEMS = [
    ("Espresso & Coffee", "Classic Espresso", "Double shot of our house-roasted Arabica blend.", Decimal("120.00"), False),
    ("Espresso & Coffee", "Cappuccino", "Velvety steamed milk over rich espresso with fine microfoam.", Decimal("180.00"), True),
    ("Espresso & Coffee", "Hazelnut Latte", "Smooth espresso latte infused with roasted hazelnut syrup.", Decimal("220.00"), True),
    ("Tea & Cold Brews", "Masala Chai", "Assam black tea simmered with ginger, cardamom, and whole spices.", Decimal("130.00"), False),
    ("Tea & Cold Brews", "Iced Cold Brew", "18-hour slow-steeped cold brew served chilled over clear ice.", Decimal("210.00"), True),
    ("Tea & Cold Brews", "Peach Iced Tea", "Crisp brewed black tea shaken with ripe peach notes.", Decimal("160.00"), False),
    ("Bakery & Bites", "Butter Croissant", "Flaky, golden laminated pastry baked fresh every morning.", Decimal("150.00"), False),
    ("Bakery & Bites", "Avocado Sourdough Toast", "Smashed avocado, chili flakes, and herbs on toasted sourdough.", Decimal("260.00"), True),
    ("Desserts", "Tiramisu Slice", "Espresso-soaked sponge layered with whipped mascarpone cream.", Decimal("280.00"), True),
    ("Desserts", "Dark Chocolate Brownie", "Fudgy single-origin cocoa brownie served slightly warm.", Decimal("190.00"), False),
]

DEMO_TABLES = [
    ("T1", 2),
    ("T2", 2),
    ("T3", 4),
    ("T4", 4),
    ("T5", 6),
    ("T6", 8),
]


class Command(BaseCommand):
    help = "Seed idempotent demo data for local development (settings, menu, offers, announcements, tables)."

    @transaction.atomic
    def handle(self, *args, **options):
        cafe = CafeSettings.load()
        updated_fields = []
        is_default_name = cafe.name == "Cafe"

        if is_default_name or not cafe.name.strip():
            cafe.name = DEMO_CAFE_SETTINGS["name"]
            updated_fields.append("name")

        for field in ("description", "address", "phone", "email"):
            if not getattr(cafe, field).strip():
                setattr(cafe, field, DEMO_CAFE_SETTINGS[field])
                updated_fields.append(field)

        if is_default_name:
            for field in ("opening_time", "closing_time", "is_open", "reservation_duration_minutes"):
                setattr(cafe, field, DEMO_CAFE_SETTINGS[field])
                updated_fields.append(field)

        if updated_fields:
            cafe.save()
            self.stdout.write(f"Updated CafeSettings ({', '.join(updated_fields)}).")
        else:
            self.stdout.write("Kept existing customized CafeSettings.")

        categories = {}
        categories_created = 0
        for name, description, display_order in DEMO_CATEGORIES:
            category, created = Category.objects.get_or_create(
                name=name,
                defaults={
                    "description": description,
                    "display_order": display_order,
                    "is_active": True,
                },
            )
            categories[name] = category
            categories_created += int(created)

        items_created = 0
        for category_name, name, description, price, is_featured in DEMO_MENU_ITEMS:
            _, created = MenuItem.objects.get_or_create(
                category=categories[category_name],
                name=name,
                defaults={
                    "description": description,
                    "price": price,
                    "is_available": True,
                    "is_featured": is_featured,
                },
            )
            items_created += int(created)

        today = timezone.localdate()
        offers_data = [
            {
                "name": "Morning Brew 15% Off",
                "description": "Enjoy 15% off all espresso and coffee drinks before noon.",
                "discount_type": Offer.DiscountType.PERCENTAGE,
                "discount_value": Decimal("15.00"),
                "start_date": today,
                "expiry_date": today + timedelta(days=30),
                "is_active": True,
            },
            {
                "name": "Flat ₹50 Off Weekend Combo",
                "description": "Save ₹50 when you pair any bakery bite with a cold brew.",
                "discount_type": Offer.DiscountType.FIXED,
                "discount_value": Decimal("50.00"),
                "start_date": today,
                "expiry_date": today + timedelta(days=30),
                "is_active": True,
            },
        ]
        offers_created = 0
        for offer_data in offers_data:
            name = offer_data.pop("name")
            if not Offer.objects.filter(name=name).exists():
                Offer.objects.create(name=name, **offer_data)
                offers_created += 1

        now = timezone.now()
        announcements_data = [
            {
                "title": "Seasonal Single-Origin Pour Over",
                "message": "Now pouring a washed Chikmagalur single-origin roast with notes of caramel and citrus.",
                "publish_at": now - timedelta(hours=1),
                "expiry_at": now + timedelta(days=30),
                "is_active": True,
            },
            {
                "title": "Live Acoustic Evening This Friday",
                "message": "Join us from 7:00 PM for unplugged acoustic music, fresh bakes, and evening brews.",
                "publish_at": now - timedelta(hours=1),
                "expiry_at": now + timedelta(days=14),
                "is_active": True,
            },
        ]
        announcements_created = 0
        for ann_data in announcements_data:
            title = ann_data.pop("title")
            if not Announcement.objects.filter(title=title).exists():
                Announcement.objects.create(title=title, **ann_data)
                announcements_created += 1

        tables_created = 0
        for table_number, capacity in DEMO_TABLES:
            _, created = CafeTable.objects.get_or_create(
                table_number=table_number,
                defaults={
                    "capacity": capacity,
                    "is_active": True,
                },
            )
            tables_created += int(created)

        self.stdout.write(
            self.style.SUCCESS(
                "Demo seed complete: "
                f"{categories_created} categories created, "
                f"{items_created} menu items created, "
                f"{offers_created} offers created, "
                f"{announcements_created} announcements created, "
                f"{tables_created} tables created."
            )
        )
        self.stdout.write(
            "Reminder: run `python manage.py createsuperuser` to access /admin/ and /dashboard/."
        )
