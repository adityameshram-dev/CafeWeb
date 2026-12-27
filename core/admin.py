from django.contrib import admin

from .models import CafeSettings, ContactInquiry


@admin.register(CafeSettings)
class CafeSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Cafe identity", {"fields": ("name", "description", "logo")}),
        ("Contact", {"fields": ("address", "phone", "email", "map_embed_url")}),
        ("Hours", {"fields": ("opening_time", "closing_time", "is_open")}),
        ("Reservations", {"fields": ("reservation_duration_minutes", "cancellation_cutoff_hours")}),
    )
    readonly_fields = ("updated_at",)


@admin.register(ContactInquiry)
class ContactInquiryAdmin(admin.ModelAdmin):
    list_display = ("subject", "name", "email", "phone", "is_resolved", "created_at")
    list_filter = ("is_resolved", "created_at")
    search_fields = ("name", "email", "phone", "subject", "message")
    readonly_fields = ("created_at", "updated_at")
