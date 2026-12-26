from rest_framework import serializers

from .models import CafeSettings
from .validators import validate_map_embed_url


class CafeSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = CafeSettings
        fields = (
            "name",
            "description",
            "address",
            "phone",
            "email",
            "opening_time",
            "closing_time",
            "is_open",
            "reservation_duration_minutes",
            "cancellation_cutoff_hours",
            "logo",
            "map_embed_url",
            "updated_at",
        )
        read_only_fields = ("updated_at",)

    def validate_map_embed_url(self, value):
        validate_map_embed_url(value)
        return value

    def validate(self, attrs):
        opening_time = attrs.get("opening_time", getattr(self.instance, "opening_time", None))
        closing_time = attrs.get("closing_time", getattr(self.instance, "closing_time", None))
        duration = attrs.get(
            "reservation_duration_minutes",
            getattr(self.instance, "reservation_duration_minutes", None),
        )
        cutoff = attrs.get(
            "cancellation_cutoff_hours",
            getattr(self.instance, "cancellation_cutoff_hours", None),
        )

        if opening_time is not None and closing_time is not None and closing_time <= opening_time:
            raise serializers.ValidationError(
                {"closing_time": "Closing time must be after opening time."}
            )
        if duration is not None and not (15 <= duration <= 480):
            raise serializers.ValidationError(
                {"reservation_duration_minutes": "Duration must be between 15 and 480 minutes."}
            )
        if cutoff is not None and not (0 <= cutoff <= 72):
            raise serializers.ValidationError(
                {"cancellation_cutoff_hours": "Cancellation cutoff must be between 0 and 72 hours."}
            )
        return attrs
