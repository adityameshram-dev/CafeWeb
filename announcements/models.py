from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Announcement(models.Model):
    title = models.CharField(max_length=150)
    message = models.TextField()
    publish_at = models.DateTimeField(default=timezone.now)
    expiry_at = models.DateTimeField()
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

    @property
    def is_current(self):
        now = timezone.now()
        return self.is_active and self.publish_at <= now < self.expiry_at

    def __str__(self):
        return self.title
