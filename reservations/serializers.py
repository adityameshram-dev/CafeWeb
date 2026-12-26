from rest_framework import serializers

from .models import CafeTable, Reservation


class CafeTableSerializer(serializers.ModelSerializer):
    class Meta:
        model = CafeTable
        fields = ("id", "table_number", "capacity", "is_active")


class ReservationCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reservation
        fields = (
            "customer_name", "email", "phone", "booking_date",
            "booking_time", "number_of_guests", "special_requests",
        )


class ReservationSerializer(serializers.ModelSerializer):
    table_number = serializers.CharField(source="table.table_number", read_only=True)

    class Meta:
        model = Reservation
        fields = (
            "id", "booking_reference", "customer_name", "email", "phone",
            "booking_date", "booking_time", "end_time", "number_of_guests",
            "special_requests", "table", "table_number", "status",
            "created_at", "updated_at",
        )
        read_only_fields = ("booking_reference", "end_time", "table", "created_at", "updated_at")
