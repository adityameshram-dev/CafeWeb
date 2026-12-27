from urllib.parse import parse_qs, unquote, urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError


MAX_UPLOAD_SIZE = 5 * 1024 * 1024
_PHONE_FORMATTING_CHARS = str.maketrans("", "", " -().")
_PHONE_ERROR = "Enter a valid phone number (10 to 15 digits)."
ALLOWED_MAP_EMBED_HOSTS = (
    "www.google.com",
    "maps.google.com",
    "www.openstreetmap.org",
)
_MAP_EMBED_ERROR = (
    "Map embed URL must be a valid HTTPS embed link from an approved provider "
    "(Google Maps or OpenStreetMap)."
)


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


def _has_allowed_map_embed_path(host: str, path: str, query: str) -> bool:
    if host == "www.google.com":
        return path == "/maps/embed" or path.startswith("/maps/embed/")
    if host == "maps.google.com":
        if path in ("/maps", "/maps/") and parse_qs(query).get("output", []) == ["embed"]:
            return True
        return path in ("/maps/d/embed", "/maps/embed") or path.startswith(
            ("/maps/d/embed/", "/maps/embed/")
        )
    if host == "www.openstreetmap.org":
        return path == "/export/embed.html"
    return False


def _has_unsafe_path_syntax(path: str) -> bool:
    decoded_once = unquote(path)
    decoded_twice = unquote(decoded_once)
    for candidate in (path, decoded_once, decoded_twice):
        if "\\" in candidate or "//" in candidate or ".." in candidate.split("/"):
            return True
    return False


def validate_map_embed_url(url: str) -> None:
    if not url:
        return
    if not isinstance(url, str):
        raise ValidationError(_MAP_EMBED_ERROR)
    if url != url.strip():
        raise ValidationError(_MAP_EMBED_ERROR)
    if any(ord(c) <= 0x20 or ord(c) == 0x7F for c in url) or "\\" in url:
        raise ValidationError(_MAP_EMBED_ERROR)
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise ValidationError(_MAP_EMBED_ERROR) from exc

    if (parsed.scheme or "").lower() != "https":
        raise ValidationError(_MAP_EMBED_ERROR)
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValidationError(_MAP_EMBED_ERROR)
    if parsed.netloc.endswith(":"):
        raise ValidationError(_MAP_EMBED_ERROR)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValidationError(_MAP_EMBED_ERROR) from exc
    if port not in (None, 443):
        raise ValidationError(_MAP_EMBED_ERROR)

    allowed_hosts = {
        h.lower() for h in getattr(settings, "ALLOWED_MAP_EMBED_HOSTS", ALLOWED_MAP_EMBED_HOSTS)
    }
    host = (parsed.hostname or "").lower()
    if host not in allowed_hosts:
        raise ValidationError(_MAP_EMBED_ERROR)
    if _has_unsafe_path_syntax(parsed.path):
        raise ValidationError(_MAP_EMBED_ERROR)
    if not _has_allowed_map_embed_path(host, parsed.path, parsed.query):
        raise ValidationError(_MAP_EMBED_ERROR)


def is_safe_map_embed_url(url: str) -> bool:
    if not url:
        return False
    try:
        validate_map_embed_url(url)
    except ValidationError:
        return False
    return True
