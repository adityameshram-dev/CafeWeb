from django import forms

from .models import CafeSettings, ContactInquiry
from .validators import normalize_phone, validate_map_embed_url
from menu.models import Category, MenuItem
from offers.models import Offer
from announcements.models import Announcement
from reservations.models import CafeTable, Reservation


class CafeSettingsForm(forms.ModelForm):
    class Meta:
        model = CafeSettings
        fields = (
            "name", "description", "address", "phone", "email",
            "opening_time", "closing_time", "is_open",
            "reservation_duration_minutes", "cancellation_cutoff_hours",
            "logo", "map_embed_url",
        )

    def clean_map_embed_url(self):
        url = (self.cleaned_data.get("map_embed_url") or "").strip()
        validate_map_embed_url(url)
        return url


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ("name", "description", "display_order", "is_active")


class MenuItemForm(forms.ModelForm):
    class Meta:
        model = MenuItem
        fields = ("category", "name", "description", "price", "image", "is_available", "is_featured")


class OfferForm(forms.ModelForm):
    class Meta:
        model = Offer
        fields = ("name", "description", "discount_type", "discount_value", "start_date", "expiry_date", "is_active")
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}), "expiry_date": forms.DateInput(attrs={"type": "date"})}


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ("title", "message", "publish_at", "expiry_at", "is_active")
        widgets = {
            "publish_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "expiry_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }


class CafeTableForm(forms.ModelForm):
    class Meta:
        model = CafeTable
        fields = ("table_number", "capacity", "is_active")


class ReservationCreateForm(forms.ModelForm):
    idempotency_key = forms.CharField(
        max_length=64,
        required=False,
        widget=forms.HiddenInput,
    )

    class Meta:
        model = Reservation
        fields = ("customer_name", "email", "phone", "booking_date", "booking_time", "number_of_guests", "special_requests")
        widgets = {
            "booking_date": forms.DateInput(attrs={"type": "date"}),
            "booking_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])


class ContactInquiryForm(forms.ModelForm):
    class Meta:
        model = ContactInquiry
        fields = ("name", "email", "phone", "subject", "message")
        widgets = {
            "message": forms.Textarea(attrs={"rows": 5}),
        }

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if not phone:
            return ""
        return normalize_phone(phone)
