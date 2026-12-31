from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.core.validators import FileExtensionValidator
from core.validators import validate_image_size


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
        from core.images import (
            MENU_CARD_QUALITY,
            MENU_CARD_SIZE,
            MENU_CARD_SUFFIX,
            ensure_webp_thumbnail,
        )

        return ensure_webp_thumbnail(
            self.image,
            max_size=MENU_CARD_SIZE,
            quality=MENU_CARD_QUALITY,
            suffix=MENU_CARD_SUFFIX,
        )

    @property
    def thumb_image_url(self) -> str:
        from core.images import (
            MENU_THUMB_QUALITY,
            MENU_THUMB_SIZE,
            MENU_THUMB_SUFFIX,
            ensure_webp_thumbnail,
        )

        return ensure_webp_thumbnail(
            self.image,
            max_size=MENU_THUMB_SIZE,
            quality=MENU_THUMB_QUALITY,
            suffix=MENU_THUMB_SUFFIX,
        )

    def __str__(self):
        return self.name
