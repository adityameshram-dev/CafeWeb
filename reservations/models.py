import secrets

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from core.validators import normalize_phone, validate_phone


class CafeTable(models.Model):
    table_number = models.CharField(max_length=20, unique=True)
    capacity = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("table_number",)

    def __str__(self):
        return f"Table {self.table_number} ({self.capacity} seats)"


class Reservation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"

    BLOCKING_STATUSES = (Status.PENDING, Status.CONFIRMED)
    NON_BLOCKING_STATUSES = (Status.REJECTED, Status.CANCELLED, Status.COMPLETED)

    booking_reference = models.CharField(max_length=24, unique=True, editable=False)
    idempotency_key = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
    )
    customer_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30, validators=[validate_phone])
    booking_date = models.DateField(db_index=True)
    booking_time = models.TimeField(db_index=True)
    end_time = models.TimeField()
    number_of_guests = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    special_requests = models.TextField(blank=True)
    table = models.ForeignKey(
        CafeTable,
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-booking_date", "-booking_time")
        indexes = [
            models.Index(
                fields=("table", "booking_date", "booking_time", "end_time"),
                name="reservation_overlap",
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("booking_time")),
                name="reservation_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(number_of_guests__gte=1),
                name="reservation_guests_gte_1",
            ),
        ]

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "phone" in update_fields:
            self.phone = normalize_phone(self.phone)
        if not self.booking_reference:
            self.booking_reference = self.generate_reference()
        super().save(*args, **kwargs)

    @staticmethod
    def generate_reference():
        while True:
            reference = "CAF-" + secrets.token_urlsafe(8).upper().replace("_", "").replace("-", "")[:10]
            if not Reservation.objects.filter(booking_reference=reference).exists():
                return reference

    def clean(self):
        if self.phone:
            try:
                self.phone = normalize_phone(self.phone)
            except ValidationError as exc:
                raise ValidationError({"phone": exc.messages})
        today = timezone.localdate()
        if self.booking_date and self.booking_date < today:
            raise ValidationError({"booking_date": "Past-date reservations are not allowed."})
        if self.end_time and self.booking_time and self.end_time <= self.booking_time:
            raise ValidationError({"end_time": "End time must be after start time."})
        if self.table_id and self.number_of_guests and self.number_of_guests > self.table.capacity:
            raise ValidationError({"number_of_guests": "Guests cannot exceed table capacity."})
