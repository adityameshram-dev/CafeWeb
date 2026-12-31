from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.core.validators import FileExtensionValidator
from .validators import is_safe_map_embed_url, validate_image_size, validate_map_embed_url


class CafeSettings(models.Model):
    name = models.CharField(max_length=150, default="Cafe")
    description = models.TextField(blank=True)
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    opening_time = models.TimeField(default="09:00")
    closing_time = models.TimeField(default="22:00")
    is_open = models.BooleanField(default=True)
    reservation_duration_minutes = models.PositiveSmallIntegerField(default=90)
    cancellation_cutoff_hours = models.PositiveSmallIntegerField(default=2)
    logo = models.ImageField(
        upload_to="cafe/",
        blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), validate_image_size],
    )
    map_embed_url = models.URLField(blank=True, validators=[validate_map_embed_url])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Cafe settings"
        verbose_name_plural = "Cafe settings"
        constraints = [
            models.CheckConstraint(
                condition=Q(closing_time__gt=F("opening_time")),
                name="cafe_closing_after_opening",
            ),
            models.CheckConstraint(
                condition=Q(
                    reservation_duration_minutes__gte=15,
                    reservation_duration_minutes__lte=480,
                ),
                name="cafe_duration_range",
            ),
            models.CheckConstraint(
                condition=Q(cancellation_cutoff_hours__lte=72),
                name="cafe_cutoff_range",
            ),
        ]

    def clean(self):
        if self.closing_time <= self.opening_time:
            raise ValidationError({"closing_time": "Closing time must be after opening time."})
        if not 15 <= self.reservation_duration_minutes <= 480:
            raise ValidationError({
                "reservation_duration_minutes": "Duration must be between 15 and 480 minutes."
            })
        if not 0 <= self.cancellation_cutoff_hours <= 72:
            raise ValidationError({
                "cancellation_cutoff_hours": "Cancellation cutoff must be between 0 and 72 hours."
            })

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @property
    def safe_map_embed_url(self) -> str:
        return self.map_embed_url if is_safe_map_embed_url(self.map_embed_url) else ""

    @property
    def logo_thumb_url(self) -> str:
        if not self.logo or not self.logo.name:
            return ""

        from django.conf import settings
        from urllib.parse import quote

        base_url = getattr(settings, "SUPABASE_STORAGE_BASE_URL", "").rstrip("/")
        if not base_url:
            return self.logo.url

        image_path = quote(self.logo.name.lstrip("/"), safe="/")
        return f"{base_url}/{image_path}"

    @classmethod
    def load(cls):
        from .cache import get_cafe_settings

        return get_cafe_settings()

    def __str__(self):
        return self.name


class ContactInquiry(models.Model):
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    subject = models.CharField(max_length=200)
    message = models.TextField()
    is_resolved = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("is_resolved", "-created_at")
        verbose_name_plural = "Contact inquiries"

    def __str__(self):
        return f"{self.subject} ({self.name})"
