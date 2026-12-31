import csv
import io
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from core.cache import invalidate_menu_cache

from .models import Category, MenuItem

MAX_CSV_SIZE = 1 * 1024 * 1024  # 1 MB
MAX_CSV_ROWS = 500
REQUIRED_COLUMNS = ("name", "category", "price")
OPTIONAL_COLUMNS = ("description", "is_available", "is_featured")
SAMPLE_COLUMNS = ("name", "description", "category", "price", "is_available", "is_featured")

_TRUTHY = {"true", "1", "yes", "y"}
_FALSY = {"false", "0", "no", "n"}


class CsvUploadError(Exception):
    """Raised for file-level CSV validation or parsing problems."""


def _parse_bool(raw_value: str, field_name: str, default: bool) -> tuple[bool | None, str | None]:
    text = (raw_value or "").strip().lower()
    if text == "":
        return default, None
    if text in _TRUTHY:
        return True, None
    if text in _FALSY:
        return False, None
    return None, (
        f"Invalid {field_name} value '{raw_value.strip()}'. "
        "Use true/false, yes/no, or 1/0 (or leave blank)."
    )


def _parse_price(raw_value: str) -> tuple[Decimal | None, str | None]:
    text = (raw_value or "").strip()
    if not text:
        return None, "Price is required."
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None, f"Enter a valid price (got '{text}')."
    if not amount.is_finite():
        return None, f"Enter a valid price (got '{text}')."
    if amount < 0:
        return None, "Price cannot be negative."
    exponent = amount.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        return None, "Price cannot have more than 2 decimal places."
    quantized = amount.quantize(Decimal("0.01"))
    if quantized >= Decimal("100000000"):
        return None, "Price exceeds the maximum allowed value (99999999.99)."
    return quantized, None


def parse_menu_csv(uploaded_file) -> list[dict]:
    """Validate and parse an uploaded CSV file into raw row dictionaries."""
    filename = (getattr(uploaded_file, "name", "") or "").lower()
    if not filename.endswith(".csv"):
        raise CsvUploadError("Please upload a .csv file.")

    size = getattr(uploaded_file, "size", None)
    if size is not None and size > MAX_CSV_SIZE:
        raise CsvUploadError("CSV file must be 1 MB or smaller.")

    raw_bytes = uploaded_file.read(MAX_CSV_SIZE + 1)
    if len(raw_bytes) > MAX_CSV_SIZE:
        raise CsvUploadError("CSV file must be 1 MB or smaller.")
    if not raw_bytes:
        raise CsvUploadError("The uploaded CSV file is empty.")

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvUploadError("CSV file must be UTF-8 encoded.") from exc

    if not text.strip():
        raise CsvUploadError("The uploaded CSV file is empty.")

    try:
        reader = csv.reader(io.StringIO(text, newline=""))
        raw_header = next(reader, None)
    except csv.Error as exc:
        raise CsvUploadError(f"Could not parse CSV file: {exc}") from exc

    if not raw_header or not any((col or "").strip() for col in raw_header):
        raise CsvUploadError("The uploaded CSV file is empty.")

    headers = [(col or "").strip().lower() for col in raw_header]
    missing = [col for col in REQUIRED_COLUMNS if col not in headers]
    if missing:
        raise CsvUploadError(
            "Missing required column(s): " + ", ".join(missing) + "."
        )

    rows: list[dict] = []
    try:
        for row_number, values in enumerate(reader, start=2):
            if not any((cell or "").strip() for cell in values):
                continue
            if len(rows) >= MAX_CSV_ROWS:
                raise CsvUploadError(
                    f"CSV file exceeds the maximum limit of {MAX_CSV_ROWS} data rows."
                )
            mapped = {}
            for idx, header in enumerate(headers):
                if not header or header in mapped:
                    continue
                mapped[header] = (values[idx] if idx < len(values) else "").strip()
            rows.append(
                {
                    "row_number": row_number,
                    "name": mapped.get("name", ""),
                    "description": mapped.get("description", ""),
                    "category": mapped.get("category", ""),
                    "price": mapped.get("price", ""),
                    "is_available": mapped.get("is_available", ""),
                    "is_featured": mapped.get("is_featured", ""),
                }
            )
    except csv.Error as exc:
        raise CsvUploadError(f"Could not parse CSV file: {exc}") from exc

    if not rows:
        raise CsvUploadError("The CSV file contains headers but no data rows.")

    return rows


def validate_preview_rows(raw_rows: list[dict]) -> tuple[list[dict], dict]:
    """Validate parsed rows against current DB categories and existing items.

    Uses exactly 2 queries: one for all Category rows, one for existing MenuItem keys.
    Returns (preview_rows, summary_counts).
    """
    categories_by_name = {
        cat.name.strip().lower(): cat for cat in Category.objects.all()
    }
    existing_keys = {
        (item.category_id, item.name.strip().lower())
        for item in MenuItem.objects.only("category_id", "name")
    }
    seen_in_file: set[tuple[int, str]] = set()

    preview_rows: list[dict] = []
    summary = {"total": len(raw_rows), "ready": 0, "skip": 0, "error": 0}

    for raw in raw_rows:
        errors: list[str] = []
        name = (raw.get("name") or "").strip()
        description = (raw.get("description") or "").strip()
        category_name = (raw.get("category") or "").strip()
        raw_price = raw.get("price", "")
        raw_available = raw.get("is_available", "")
        raw_featured = raw.get("is_featured", "")

        if not name:
            errors.append("Name is required.")
        elif len(name) > 150:
            errors.append("Name cannot exceed 150 characters.")

        matched_category = None
        if not category_name:
            errors.append("Category is required.")
        else:
            matched_category = categories_by_name.get(category_name.lower())
            if matched_category is None:
                errors.append(
                    f"Unknown category '{category_name}'. Create it first in Categories."
                )

        price, price_err = _parse_price(raw_price)
        if price_err:
            errors.append(price_err)

        is_available, avail_err = _parse_bool(raw_available, "is_available", default=True)
        if avail_err:
            errors.append(avail_err)

        is_featured, feat_err = _parse_bool(raw_featured, "is_featured", default=False)
        if feat_err:
            errors.append(feat_err)

        status = "ready"
        reason = ""
        if errors:
            status = "error"
            summary["error"] += 1
        else:
            key = (matched_category.pk, name.lower())
            if key in existing_keys:
                status = "skip"
                reason = f"Duplicate: '{name}' already exists in '{matched_category.name}'."
                summary["skip"] += 1
            elif key in seen_in_file:
                status = "skip"
                reason = f"Duplicate in CSV: '{name}' appears earlier in '{matched_category.name}'."
                summary["skip"] += 1
            else:
                seen_in_file.add(key)
                summary["ready"] += 1

        preview_rows.append(
            {
                "row_number": raw.get("row_number"),
                "name": name,
                "description": description,
                "category_name": matched_category.name if matched_category else category_name,
                "category_obj": matched_category,
                "price": price,
                "raw_price": raw_price,
                "is_available": is_available if is_available is not None else True,
                "is_featured": is_featured if is_featured is not None else False,
                "status": status,
                "reason": reason,
                "errors": errors,
            }
        )

    return preview_rows, summary


def execute_menu_import(raw_rows: list[dict]) -> dict:
    """Re-validate rows against the live DB and import valid items transactionally."""
    with transaction.atomic():
        preview_rows, _ = validate_preview_rows(raw_rows)
        created = 0
        skipped = 0
        failed = 0
        results: list[dict] = []

        for row in preview_rows:
            if row["status"] == "error":
                failed += 1
                results.append(
                    {
                        "row_number": row["row_number"],
                        "name": row["name"] or "(blank)",
                        "category_name": row["category_name"],
                        "outcome": "failed",
                        "detail": "; ".join(row["errors"]),
                    }
                )
                continue

            if row["status"] == "skip":
                skipped += 1
                results.append(
                    {
                        "row_number": row["row_number"],
                        "name": row["name"],
                        "category_name": row["category_name"],
                        "outcome": "skipped",
                        "detail": row["reason"],
                    }
                )
                continue

            item = MenuItem(
                category=row["category_obj"],
                name=row["name"],
                description=row["description"],
                price=row["price"],
                is_available=row["is_available"],
                is_featured=row["is_featured"],
            )
            try:
                with transaction.atomic():
                    item.full_clean()
                    item.save()
            except IntegrityError:
                skipped += 1
                results.append(
                    {
                        "row_number": row["row_number"],
                        "name": row["name"],
                        "category_name": row["category_name"],
                        "outcome": "skipped",
                        "detail": "Duplicate item already exists.",
                    }
                )
            except ValidationError as exc:
                failed += 1
                flat_errors = []
                if hasattr(exc, "message_dict"):
                    for msgs in exc.message_dict.values():
                        flat_errors.extend(msgs)
                else:
                    flat_errors.extend(exc.messages)
                results.append(
                    {
                        "row_number": row["row_number"],
                        "name": row["name"],
                        "category_name": row["category_name"],
                        "outcome": "failed",
                        "detail": "; ".join(flat_errors),
                    }
                )
            else:
                created += 1
                results.append(
                    {
                        "row_number": row["row_number"],
                        "name": row["name"],
                        "category_name": row["category_name"],
                        "outcome": "created",
                        "detail": "Imported successfully.",
                    }
                )

        if created > 0:
            transaction.on_commit(invalidate_menu_cache)

    return {
        "total": len(preview_rows),
        "created": created,
        "skipped": skipped,
        "failed": failed,
        "results": results,
    }
