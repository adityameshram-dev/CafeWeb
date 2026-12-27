from datetime import timedelta

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Announcement


class AnnouncementValidationTests(TestCase):
    def setUp(self):
        self.client_api = APIClient()
        self.admin = User.objects.create_superuser(
            username="annadmin",
            email="annadmin@example.com",
            password="StrongPass!2026",
        )
        self.client_api.force_authenticate(user=self.admin)
        self.now = timezone.now()

    def test_api_creates_valid_announcement(self):
        resp = self.client_api.post(
            "/api/announcements/admin/announcements/",
            {
                "title": "Holiday Hours",
                "message": "Open late on Friday.",
                "publish_at": self.now.isoformat(),
                "expiry_at": (self.now + timedelta(days=3)).isoformat(),
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Announcement.objects.count(), 1)

    def test_api_rejects_expiry_at_or_before_publish(self):
        for offset_seconds in (0, -60):
            with self.subTest(offset_seconds=offset_seconds):
                resp = self.client_api.post(
                    "/api/announcements/admin/announcements/",
                    {
                        "title": "Bad Timing",
                        "message": "Expires too early",
                        "publish_at": self.now.isoformat(),
                        "expiry_at": (self.now + timedelta(seconds=offset_seconds)).isoformat(),
                        "is_active": True,
                    },
                    format="json",
                )
                self.assertEqual(resp.status_code, 400)
                self.assertIn("expiry_at", resp.json())

    def test_api_partial_patch_rejects_expiry_at_or_before_publish(self):
        ann = Announcement.objects.create(
            title="Valid Notice",
            message="Some news",
            publish_at=self.now,
            expiry_at=self.now + timedelta(days=2),
            is_active=True,
        )
        url = f"/api/announcements/admin/announcements/{ann.pk}/"

        bad_expiry = self.client_api.patch(
            url,
            {"expiry_at": self.now.isoformat()},
            format="json",
        )
        self.assertEqual(bad_expiry.status_code, 400)
        self.assertIn("expiry_at", bad_expiry.json())

        bad_publish = self.client_api.patch(
            url,
            {"publish_at": (self.now + timedelta(days=3)).isoformat()},
            format="json",
        )
        self.assertEqual(bad_publish.status_code, 400)
        self.assertIn("expiry_at", bad_publish.json())

    def test_db_check_constraint_raises_integrity_error(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Announcement.objects.create(
                    title="Equal Times",
                    message="Should fail",
                    publish_at=self.now,
                    expiry_at=self.now,
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Announcement.objects.create(
                    title="Backwards Times",
                    message="Should fail",
                    publish_at=self.now,
                    expiry_at=self.now - timedelta(hours=1),
                )


class AnnouncementLifecycleTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.api = APIClient()

    def test_scheduled_published_expired_and_inactive_statuses(self):
        scheduled = Announcement.objects.create(
            title="Scheduled",
            message="Scheduled announcement",
            publish_at=self.now + timedelta(hours=1),
            expiry_at=self.now + timedelta(hours=2),
            is_active=True,
        )
        published = Announcement.objects.create(
            title="Published",
            message="Published announcement",
            publish_at=self.now,
            expiry_at=self.now + timedelta(hours=1),
            is_active=True,
        )
        expired = Announcement.objects.create(
            title="Expired",
            message="Expired announcement",
            publish_at=self.now - timedelta(hours=2),
            expiry_at=self.now - timedelta(hours=1),
            is_active=True,
        )
        inactive = Announcement.objects.create(
            title="Inactive",
            message="Inactive announcement",
            publish_at=self.now - timedelta(hours=1),
            expiry_at=self.now + timedelta(hours=1),
            is_active=False,
        )

        self.assertEqual(scheduled.get_lifecycle_status(self.now), Announcement.LifecycleStatus.SCHEDULED)
        self.assertEqual(published.get_lifecycle_status(self.now), Announcement.LifecycleStatus.PUBLISHED)
        self.assertEqual(expired.get_lifecycle_status(self.now), Announcement.LifecycleStatus.EXPIRED)
        self.assertEqual(inactive.get_lifecycle_status(self.now), Announcement.LifecycleStatus.UNPUBLISHED)

    def test_public_api_excludes_scheduled_expired_and_inactive_announcements(self):
        scheduled = Announcement.objects.create(
            title="Future News",
            message="Not public yet",
            publish_at=self.now + timedelta(minutes=1),
            expiry_at=self.now + timedelta(hours=1),
        )
        Announcement.objects.create(
            title="Live News",
            message="Public now",
            publish_at=self.now - timedelta(minutes=1),
            expiry_at=self.now + timedelta(hours=1),
        )
        Announcement.objects.create(
            title="Past News",
            message="No longer public",
            publish_at=self.now - timedelta(hours=2),
            expiry_at=self.now - timedelta(minutes=1),
        )

        response = self.api.get("/api/announcements/")
        self.assertEqual(response.status_code, 200)
        names = [item["title"] for item in response.data["results"]]
        self.assertIn("Live News", names)
        self.assertNotIn(scheduled.title, names)
        self.assertNotIn("Past News", names)
