from django.contrib import admin

from .models import Announcement


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "publish_at", "expiry_at", "offer", "is_active")
    list_filter = ("is_active", "publish_at", "expiry_at")
    search_fields = ("title", "message")
    date_hierarchy = "publish_at"
