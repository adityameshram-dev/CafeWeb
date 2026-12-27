from rest_framework import serializers

from .models import Announcement


class AnnouncementSerializer(serializers.ModelSerializer):
    is_current = serializers.BooleanField(read_only=True)
    lifecycle_status = serializers.SerializerMethodField()

    class Meta:
        model = Announcement
        fields = (
            "id", "title", "message", "publish_at", "expiry_at",
            "is_active", "is_current", "lifecycle_status", "offer",
        )

    def get_lifecycle_status(self, obj):
        return obj.get_lifecycle_status()

    def validate(self, attrs):
        publish_at = attrs.get("publish_at", getattr(self.instance, "publish_at", None))
        expiry_at = attrs.get("expiry_at", getattr(self.instance, "expiry_at", None))

        if publish_at and expiry_at and expiry_at <= publish_at:
            raise serializers.ValidationError(
                {"expiry_at": "Expiry must be after publish date."}
            )
        return attrs
