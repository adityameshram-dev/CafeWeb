from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()

_STATUS_BADGE_MAP = {
    "pending": "text-bg-warning",
    "confirmed": "text-bg-success",
    "rejected": "text-bg-danger",
    "cancelled": "text-bg-secondary",
    "completed": "text-bg-primary",
}


def _to_decimal(value):
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


@register.filter(name="format_price")
def format_price(value):
    amount = _to_decimal(value)
    if amount is None:
        return ""
    if amount == amount.to_integral_value():
        return f"₹{amount:.0f}"
    return f"₹{amount:.2f}"


@register.filter(name="format_discount")
def format_discount(offer):
    if offer is None:
        return ""
    amount = _to_decimal(getattr(offer, "discount_value", None))
    if amount is None:
        return ""
    discount_type = getattr(offer, "discount_type", "")
    if discount_type == "percentage":
        if amount == amount.to_integral_value():
            formatted = f"{amount:.0f}"
        else:
            formatted = f"{amount:.2f}".rstrip("0").rstrip(".")
        return f"{formatted}% off"
    if amount == amount.to_integral_value():
        return f"₹{amount:.0f} off"
    return f"₹{amount:.2f} off"


@register.filter(name="status_badge_class")
def status_badge_class(status):
    key = (status or "").strip().lower()
    return _STATUS_BADGE_MAP.get(key, "text-bg-secondary")
