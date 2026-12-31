from django.core.management.base import BaseCommand

from core.images import generate_model_thumbnails
from core.models import CafeSettings
from menu.models import MenuItem


class Command(BaseCommand):
    help = "Generate sized WebP thumbnails for all existing cafe logo and menu item images."

    def handle(self, *args, **options):
        counts = {
            "generated": 0,
            "skipped": 0,
            "missing": 0,
            "error": 0,
            "unsupported": 0,
        }

        for cafe in CafeSettings.objects.all():
            for status in generate_model_thumbnails(cafe).values():
                if status in counts:
                    counts[status] += 1

        for item in MenuItem.objects.all().iterator():
            for status in generate_model_thumbnails(item).values():
                if status in counts:
                    counts[status] += 1

        self.stdout.write(
            f"Generated: {counts['generated']}, "
            f"Skipped (fresh): {counts['skipped']}, "
            f"Missing: {counts['missing']}, "
            f"Errors: {counts['error']}"
        )
