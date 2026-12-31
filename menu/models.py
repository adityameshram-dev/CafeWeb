from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.core.validators import FileExtensionValidator
from core.validators import validate_image_size
from django.conf import settings


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("display_order", "name")
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name


class MenuItem(models.Model):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="items")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    image = models.ImageField(
        upload_to="menu/",
        blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), validate_image_size],
    )
    is_available = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("category__display_order", "name")
        constraints = [
            models.UniqueConstraint(fields=("category", "name"), name="unique_item_name_per_category")
        ]
        indexes = [models.Index(fields=("is_available", "is_featured"), name="menu_avail_featured")]

    def clean(self):
        if self.price is not None and self.price < 0:
            raise ValidationError({"price": "Price cannot be negative."})

    @property
    def card_image_url(self) -> str:
        return self.image_public_url

    @property
    def thumb_image_url(self) -> str:
        return self.image_public_url

    @property
    def image_public_url(self) -> str:
        if not self.image:
            return ""

        from urllib.parse import quote

        base_url = getattr(settings, "SUPABASE_STORAGE_BASE_URL", "").rstrip("/")
        if not base_url:
            return self.image.url

        image_path = quote(self.image.name.lstrip("/"), safe="/")
        return f"{base_url}/{image_path}"

    def __str__(self):
        return self.name
