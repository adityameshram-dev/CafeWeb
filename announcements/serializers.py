from rest_framework import serializers

from .models import Announcement


class AnnouncementSerializer(serializers.ModelSerializer):
    is_current = serializers.BooleanField(read_only=True)

    class Meta:
        model = Announcement
        fields = ("id", "title", "message", "publish_at", "expiry_at", "is_active", "is_current")
