from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Announcement(models.Model):
    class LifecycleStatus(models.TextChoices):
        UNPUBLISHED = "unpublished", "Unpublished"
        SCHEDULED = "scheduled", "Scheduled"
        PUBLISHED = "published", "Published"
        EXPIRED = "expired", "Expired"

    title = models.CharField(max_length=150)
    message = models.TextField()
    publish_at = models.DateTimeField(default=timezone.now)
    expiry_at = models.DateTimeField()
    offer = models.ForeignKey(
        "offers.Offer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="announcements",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-publish_at",)
        indexes = [
            models.Index(fields=("is_active", "publish_at", "expiry_at"), name="announcement_active")
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(expiry_at__gt=F("publish_at")),
                name="announcement_expiry_after_publish",
            ),
        ]

    def clean(self):
        if self.expiry_at and self.publish_at and self.expiry_at <= self.publish_at:
            raise ValidationError({"expiry_at": "Expiry must be after publish date."})

    def get_lifecycle_status(self, at=None):
        if not self.is_active:
            return self.LifecycleStatus.UNPUBLISHED
        at = at or timezone.now()
        if at < self.publish_at:
            return self.LifecycleStatus.SCHEDULED
        if at >= self.expiry_at:
            return self.LifecycleStatus.EXPIRED
        return self.LifecycleStatus.PUBLISHED

    def is_available_at(self, at=None):
        return self.get_lifecycle_status(at) == self.LifecycleStatus.PUBLISHED

    @property
    def lifecycle_status(self):
        return self.get_lifecycle_status()

    @classmethod
    def currently_active_qs(cls, at=None):
        at = at or timezone.now()
        return cls.objects.filter(is_active=True, publish_at__lte=at, expiry_at__gt=at)

    @property
    def is_current(self):
        return self.is_available_at()

    def __str__(self):
        return self.title
