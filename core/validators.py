from django.core.exceptions import ValidationError


MAX_UPLOAD_SIZE = 5 * 1024 * 1024
_PHONE_FORMATTING_CHARS = str.maketrans("", "", " -().")
_PHONE_ERROR = "Enter a valid phone number (10 to 15 digits)."


def validate_image_size(file):
    if file.size > MAX_UPLOAD_SIZE:
        raise ValidationError("Image files must be 5 MB or smaller.")


def normalize_phone(raw: str) -> str:
    """Normalize a phone number to E.164-style ``+<country><digits>``.

    Strips leading/trailing whitespace and formatting punctuation (spaces,
    ``-``, ``(``, ``)``, ``.``). Defaults local Indian numbers to ``+91``.
    """
    if not isinstance(raw, str):
        raise ValidationError(_PHONE_ERROR)

    cleaned = raw.strip().translate(_PHONE_FORMATTING_CHARS)
    if not cleaned:
        raise ValidationError(_PHONE_ERROR)

    if cleaned.count("+") > 1 or ("+" in cleaned and not cleaned.startswith("+")):
        raise ValidationError(_PHONE_ERROR)

    has_plus = cleaned.startswith("+")
    digits = cleaned[1:] if has_plus else cleaned
    if not digits or not digits.isascii() or not digits.isdigit():
        raise ValidationError(_PHONE_ERROR)

    if has_plus:
        if 10 <= len(digits) <= 15:
            return f"+{digits}"
        raise ValidationError(_PHONE_ERROR)

    if len(digits) == 14 and digits.startswith("0091"):
        return f"+91{digits[-10:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+91{digits[-10:]}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[-10:]}"
    if len(digits) == 10:
        return f"+91{digits}"

    raise ValidationError(_PHONE_ERROR)


def validate_phone(value: str) -> None:
    normalize_phone(value)
