from datetime import datetime, time

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Offer(models.Model):
    class DiscountType(models.TextChoices):
        PERCENTAGE = "percentage", "Percentage"
        FIXED = "fixed", "Fixed amount"

    class LifecycleStatus(models.TextChoices):
        INACTIVE = "inactive", "Inactive"
        UPCOMING = "upcoming", "Upcoming"
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    discount_type = models.CharField(max_length=10, choices=DiscountType.choices)
    discount_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    start_date = models.DateField()
    start_time = models.TimeField(default=time(0, 0), blank=True)
    expiry_date = models.DateField()
    expiry_time = models.TimeField(default=time(23, 59), blank=True)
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
                condition=(
                    Q(expiry_date__gt=F("start_date"))
                    | Q(expiry_date=F("start_date"), expiry_time__gt=F("start_time"))
                ),
                name="offer_start_before_expiry",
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
        if self.start_datetime and self.expiry_datetime and self.expiry_datetime <= self.start_datetime:
            raise ValidationError({"expiry": "Expiry datetime must be later than start datetime."})
        if self.discount_type == self.DiscountType.PERCENTAGE and self.discount_value > 100:
            raise ValidationError({"discount_value": "Percentage discount cannot exceed 100."})

    def _aware_datetime(self, date_value, time_value):
        combined = datetime.combine(date_value, time_value or time(0, 0))
        if timezone.is_aware(combined):
            return combined
        return timezone.make_aware(combined, timezone.get_current_timezone())

    @property
    def start_datetime(self):
        return self._aware_datetime(self.start_date, self.start_time) if self.start_date else None

    @property
    def expiry_datetime(self):
        return self._aware_datetime(self.expiry_date, self.expiry_time) if self.expiry_date else None

    def get_lifecycle_status(self, at=None):
        if not self.is_active:
            return self.LifecycleStatus.INACTIVE
        at = at or timezone.now()
        if timezone.is_naive(at):
            at = timezone.make_aware(at, timezone.get_current_timezone())
        if at < self.start_datetime:
            return self.LifecycleStatus.UPCOMING
        if at >= self.expiry_datetime:
            return self.LifecycleStatus.EXPIRED
        return self.LifecycleStatus.ACTIVE

    def is_available_at(self, at=None):
        return self.get_lifecycle_status(at) == self.LifecycleStatus.ACTIVE

    @property
    def lifecycle_status(self):
        return self.get_lifecycle_status()

    @classmethod
    def currently_active_qs(cls, at=None):
        at = at or timezone.now()
        tz = timezone.get_current_timezone()
        if timezone.is_naive(at):
            local_at = timezone.make_aware(at, tz)
        else:
            local_at = timezone.localtime(at, tz)
        local_date = local_at.date()
        local_time = local_at.time()
        return cls.objects.filter(
            Q(start_date__lt=local_date)
            | Q(start_date=local_date, start_time__lte=local_time),
            Q(expiry_date__gt=local_date)
            | Q(expiry_date=local_date, expiry_time__gt=local_time),
            is_active=True,
        )

    @property
    def is_current(self):
        return self.is_available_at()

    def __str__(self):
        return self.name
