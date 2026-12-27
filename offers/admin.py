from django.contrib import admin

from .models import Offer


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ("name", "discount_type", "discount_value", "start_date", "start_time", "expiry_date", "expiry_time", "is_active")
    list_filter = ("discount_type", "is_active", "start_date", "expiry_date")
    search_fields = ("name", "description")
    date_hierarchy = "start_date"
