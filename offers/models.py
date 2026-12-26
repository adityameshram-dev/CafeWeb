from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Offer(models.Model):
    class DiscountType(models.TextChoices):
        PERCENTAGE = "percentage", "Percentage"
        FIXED = "fixed", "Fixed amount"

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    discount_type = models.CharField(max_length=10, choices=DiscountType.choices)
    discount_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    start_date = models.DateField()
    expiry_date = models.DateField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-start_date", "name")
        indexes = [
            models.Index(fields=("is_active", "start_date", "expiry_date"), name="offer_active_dates")
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(expiry_date__gte=F("start_date")),
                name="offer_expiry_gte_start",
            ),
            models.CheckConstraint(
                condition=Q(discount_value__gte=0),
                name="offer_discount_non_negative",
            ),
            models.CheckConstraint(
                condition=~Q(discount_type="percentage", discount_value__gt=100),
                name="offer_percentage_lte_100",
            ),
        ]

    def clean(self):
        if self.expiry_date and self.start_date and self.expiry_date < self.start_date:
            raise ValidationError({"expiry_date": "Expiry date cannot be before start date."})
        if self.discount_type == self.DiscountType.PERCENTAGE and self.discount_value > 100:
            raise ValidationError({"discount_value": "Percentage discount cannot exceed 100."})

    @property
    def is_current(self):
        today = timezone.localdate()
        return self.is_active and self.start_date <= today <= self.expiry_date

    def __str__(self):
        return self.name
