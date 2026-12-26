from django.contrib import admin

from .models import CafeSettings


@admin.register(CafeSettings)
class CafeSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Cafe identity", {"fields": ("name", "description", "logo")}),
        ("Contact", {"fields": ("address", "phone", "email", "map_embed_url")}),
        ("Hours", {"fields": ("opening_time", "closing_time", "is_open")}),
        ("Reservations", {"fields": ("reservation_duration_minutes",)}),
    )
    readonly_fields = ("updated_at",)
