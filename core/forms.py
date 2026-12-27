from django import forms

from .models import CafeSettings, ContactInquiry
from .validators import normalize_phone, validate_map_embed_url
from menu.models import Category, MenuItem
from offers.models import Offer
from announcements.models import Announcement
from reservations.models import CafeTable, Reservation


class BootstrapFormMixin:
    def _apply_bootstrap_classes(self):
        for name, field in self.fields.items():
            widget = field.widget
            if isinstance(widget, forms.HiddenInput):
                continue
            existing = widget.attrs.get("class", "").split()
            if isinstance(widget, forms.CheckboxInput):
                base_class = "form-check-input"
            elif isinstance(widget, (forms.Select, forms.NullBooleanSelect)):
                base_class = "form-select"
            else:
                base_class = "form-control"
            if base_class not in existing:
                existing.append(base_class)
            if self._errors is not None and name in self._errors and "is-invalid" not in existing:
                existing.append("is-invalid")
            widget.attrs["class"] = " ".join(existing)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap_classes()

    def full_clean(self):
        super().full_clean()
        self._apply_bootstrap_classes()


class CafeSettingsForm(BootstrapFormMixin, forms.ModelForm):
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


class CategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ("name", "description", "display_order", "is_active")


class MenuItemForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = MenuItem
        fields = ("category", "name", "description", "price", "image", "is_available", "is_featured")


class OfferForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Offer
        fields = (
            "name", "description", "discount_type", "discount_value",
            "start_date", "start_time", "expiry_date", "expiry_time", "is_active",
        )
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "expiry_date": forms.DateInput(attrs={"type": "date"}),
            "expiry_time": forms.TimeInput(attrs={"type": "time"}),
        }


class AnnouncementForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ("title", "message", "publish_at", "expiry_at", "is_active", "offer")
        widgets = {
            "publish_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "expiry_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }


class CafeTableForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = CafeTable
        fields = ("table_number", "capacity", "is_active")


class ReservationCreateForm(BootstrapFormMixin, forms.ModelForm):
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


class ContactInquiryForm(BootstrapFormMixin, forms.ModelForm):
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


class MenuItemCsvImportForm(BootstrapFormMixin, forms.Form):
    csv_file = forms.FileField(
        label="CSV File",
        help_text="Upload a UTF-8 .csv file (max 1 MB, up to 500 menu items).",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
    )

    def clean_csv_file(self):
        upload = self.cleaned_data["csv_file"]
        name = (getattr(upload, "name", "") or "").lower()
        if not name.endswith(".csv"):
            raise forms.ValidationError("Please upload a .csv file.")
        if upload.size > 1 * 1024 * 1024:
            raise forms.ValidationError("CSV file must be 1 MB or smaller.")
        return upload

