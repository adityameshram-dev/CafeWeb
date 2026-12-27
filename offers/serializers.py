from rest_framework import serializers

from .models import Offer


class OfferSerializer(serializers.ModelSerializer):
    is_current = serializers.BooleanField(read_only=True)
    lifecycle_status = serializers.SerializerMethodField()
    start_datetime = serializers.DateTimeField(read_only=True)
    expiry_datetime = serializers.DateTimeField(read_only=True)

    class Meta:
        model = Offer
        fields = (
            "id", "name", "description", "discount_type", "discount_value",
            "start_date", "start_time", "expiry_date", "expiry_time",
            "is_active", "is_current", "lifecycle_status",
            "start_datetime", "expiry_datetime",
        )

    def get_lifecycle_status(self, obj):
        return obj.get_lifecycle_status()

    def validate(self, attrs):
        start_date = attrs.get("start_date", getattr(self.instance, "start_date", None))
        start_time = attrs.get("start_time", getattr(self.instance, "start_time", None))
        expiry_date = attrs.get("expiry_date", getattr(self.instance, "expiry_date", None))
        expiry_time = attrs.get("expiry_time", getattr(self.instance, "expiry_time", None))
        discount_type = attrs.get("discount_type", getattr(self.instance, "discount_type", None))
        discount_value = attrs.get("discount_value", getattr(self.instance, "discount_value", None))

        if start_date and start_time is None:
            start_time = Offer._meta.get_field("start_time").get_default()
        if expiry_date and expiry_time is None:
            expiry_time = Offer._meta.get_field("expiry_time").get_default()

        if start_date and expiry_date:
            from datetime import datetime
            start_datetime = datetime.combine(start_date, start_time)
            expiry_datetime = datetime.combine(expiry_date, expiry_time)
            if expiry_datetime <= start_datetime:
                raise serializers.ValidationError(
                    {"expiry_date": "Expiry datetime must be later than start datetime."}
                )
        if start_date and expiry_date and expiry_date < start_date:
            raise serializers.ValidationError(
                {"expiry_date": "Expiry date cannot be before start date."}
            )
        if (
            discount_type == Offer.DiscountType.PERCENTAGE
            and discount_value is not None
            and discount_value > 100
        ):
            raise serializers.ValidationError(
                {"discount_value": "Percentage discount cannot exceed 100."}
            )
        return attrs
