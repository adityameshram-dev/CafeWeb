import logging
import os
import posixpath
import tempfile
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

LOGO_THUMB_SIZE = (96, 96)
LOGO_THUMB_QUALITY = 82
LOGO_THUMB_SUFFIX = "96"

MENU_CARD_SIZE = (640, 480)
MENU_CARD_QUALITY = 80
MENU_CARD_SUFFIX = "card"

MENU_THUMB_SIZE = (96, 96)
MENU_THUMB_QUALITY = 78
MENU_THUMB_SUFFIX = "96"


def _thumbnail_rel_path(field_name: str, suffix: str) -> str:
    normalized = field_name.replace("\\", "/").lstrip("/")
    stem, _ = posixpath.splitext(normalized)
    safe_parts = [part for part in stem.split("/") if part and part not in (".", "..")]
    if not safe_parts:
        raise ValueError(f"Invalid image field path: {field_name!r}")
    safe_parts[-1] = f"{safe_parts[-1]}_{suffix}.webp"
    return posixpath.join("thumbs", *safe_parts)


def _normalize_image_mode(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "RGB", "L"):
        return img
    if img.mode in ("LA", "PA", "P"):
        return img.convert("RGBA")
    return img.convert("RGB")


def _fallback_url(field_file) -> str:
    try:
        return field_file.url
    except Exception:
        return ""


def _ensure_webp_thumbnail_with_status(
    field_file,
    *,
    max_size: tuple[int, int],
    quality: int = 80,
    suffix: str,
) -> tuple[str, str]:
    if not field_file or not getattr(field_file, "name", ""):
        return "", "empty"

    try:
        src_path = Path(field_file.path)
    except NotImplementedError:
        return _fallback_url(field_file), "unsupported"
    except Exception:
        logger.warning("Could not resolve local path for image %r", field_file.name)
        return _fallback_url(field_file), "error"

    if not src_path.is_file():
        return _fallback_url(field_file), "missing"

    try:
        thumb_rel = _thumbnail_rel_path(field_file.name, suffix)
        thumb_path = Path(settings.MEDIA_ROOT).joinpath(*thumb_rel.split("/"))
        src_mtime_ns = src_path.stat().st_mtime_ns

        if thumb_path.is_file() and thumb_path.stat().st_mtime_ns >= src_mtime_ns:
            return field_file.storage.url(thumb_rel), "skipped"

        with Image.open(src_path) as opened:
            img = ImageOps.exif_transpose(opened)
            img = _normalize_image_mode(img)
            img.thumbnail(max_size, Image.Resampling.LANCZOS)

            thumb_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix=".thumb_",
                suffix=".webp",
                dir=str(thumb_path.parent),
            )
            try:
                with os.fdopen(fd, "wb") as tmp_file:
                    img.save(tmp_file, "WEBP", quality=quality, method=6)
                os.chmod(tmp_name, settings.FILE_UPLOAD_PERMISSIONS or 0o644)
                os.replace(tmp_name, thumb_path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise

        return field_file.storage.url(thumb_rel), "generated"
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        logger.warning(
            "Failed to generate WebP thumbnail for %r (suffix=%s); falling back to original.",
            field_file.name,
            suffix,
            exc_info=True,
        )
        return _fallback_url(field_file), "error"


def ensure_webp_thumbnail(
    field_file,
    *,
    max_size: tuple[int, int],
    quality: int = 80,
    suffix: str,
) -> str:
    url, _ = _ensure_webp_thumbnail_with_status(
        field_file,
        max_size=max_size,
        quality=quality,
        suffix=suffix,
    )
    return url


def generate_model_thumbnails(instance) -> dict[str, str]:
    results: dict[str, str] = {}
    if hasattr(instance, "logo") and getattr(instance, "logo", None):
        _, status = _ensure_webp_thumbnail_with_status(
            instance.logo,
            max_size=LOGO_THUMB_SIZE,
            quality=LOGO_THUMB_QUALITY,
            suffix=LOGO_THUMB_SUFFIX,
        )
        results["logo_96"] = status
    if hasattr(instance, "image") and getattr(instance, "image", None):
        _, card_status = _ensure_webp_thumbnail_with_status(
            instance.image,
            max_size=MENU_CARD_SIZE,
            quality=MENU_CARD_QUALITY,
            suffix=MENU_CARD_SUFFIX,
        )
        _, mini_status = _ensure_webp_thumbnail_with_status(
            instance.image,
            max_size=MENU_THUMB_SIZE,
            quality=MENU_THUMB_QUALITY,
            suffix=MENU_THUMB_SUFFIX,
        )
        results["image_card"] = card_status
        results["image_96"] = mini_status
    return results
