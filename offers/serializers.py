from rest_framework import serializers

from .models import Offer


class OfferSerializer(serializers.ModelSerializer):
    is_current = serializers.BooleanField(read_only=True)

    class Meta:
        model = Offer
        fields = ("id", "name", "description", "discount_type", "discount_value", "start_date", "expiry_date", "is_active", "is_current")
