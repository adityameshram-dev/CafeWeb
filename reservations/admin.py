from django.contrib import admin

from .models import CafeTable, Reservation


@admin.register(CafeTable)
class CafeTableAdmin(admin.ModelAdmin):
    list_display = ("table_number", "capacity", "is_active")
    list_filter = ("is_active",)
    search_fields = ("table_number",)


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = (
        "booking_reference",
        "customer_name",
        "phone",
        "booking_date",
        "booking_time",
        "table",
        "number_of_guests",
        "status",
    )
    list_filter = ("status", "booking_date", "table")
    search_fields = ("booking_reference", "customer_name", "phone", "email")
    readonly_fields = ("booking_reference", "created_at", "updated_at")
    date_hierarchy = "booking_date"
    fieldsets = (
        ("Booking", {"fields": ("booking_reference", "table", "booking_date", "booking_time", "end_time", "number_of_guests", "status")}),
        ("Customer", {"fields": ("customer_name", "email", "phone", "special_requests")}),
        ("Audit", {"fields": ("created_at", "updated_at")}),
    )
