import math
import uuid

from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_delete, post_save

CACHE_KEYS = {
    "cafe_settings": "cafeweb:cafe_settings",
    "active_categories": "cafeweb:menu:active_categories",
    "featured_menu_items": "cafeweb:menu:featured_items",
    "home_offers": "cafeweb:offers:active",
    "home_announcements": "cafeweb:announcements:active",
    "menu_items_version": "cafeweb:menu:version",
}

CAFE_SETTINGS_TTL = 300
ACTIVE_CATEGORIES_TTL = 300
FEATURED_MENU_TTL = 180
MENU_PAGE_TTL = 180
OFFERS_TTL = 60
ANNOUNCEMENTS_TTL = 60


def _get_menu_version() -> str:
    key = CACHE_KEYS["menu_items_version"]
    version = cache.get(key)
    if version is None:
        version = uuid.uuid4().hex
        cache.set(key, version, timeout=None)
    return version


def _normalize_page(page) -> int:
    try:
        page_num = int(page)
    except (TypeError, ValueError):
        return 1
    return page_num if page_num >= 1 else 1


def _build_page_payload(items: list, total_count: int, page_num: int, per_page: int) -> dict:
    num_pages = max(1, math.ceil(total_count / per_page))
    return {
        "items": items,
        "total_count": total_count,
        "num_pages": num_pages,
        "page": page_num,
        "per_page": per_page,
        "has_previous": page_num > 1,
        "has_next": page_num < num_pages,
        "previous_page_number": page_num - 1 if page_num > 1 else None,
        "next_page_number": page_num + 1 if page_num < num_pages else None,
        "has_other_pages": num_pages > 1,
    }


def get_cafe_settings():
    from .models import CafeSettings

    key = CACHE_KEYS["cafe_settings"]
    cafe = cache.get(key)
    if cafe is None:
        cafe, created = CafeSettings.objects.get_or_create(pk=1)
        if created:
            # Reload so TimeField defaults ("09:00") are coerced to datetime.time
            # before caching.
            cafe.refresh_from_db()
        cache.set(key, cafe, CAFE_SETTINGS_TTL)
    return cafe


def get_active_categories() -> list:
    from menu.models import Category

    key = CACHE_KEYS["active_categories"]
    categories = cache.get(key)
    if categories is None:
        categories = list(Category.objects.filter(is_active=True))
        cache.set(key, categories, ACTIVE_CATEGORIES_TTL)
    return categories


def get_featured_menu_items(limit: int = 8) -> list:
    from menu.models import MenuItem

    if limit <= 0:
        return []
    base_key = CACHE_KEYS["featured_menu_items"]
    if limit == 8:
        items = cache.get(base_key)
        if items is None:
            items = list(
                MenuItem.objects.select_related("category")
                .filter(is_available=True, is_featured=True, category__is_active=True)[:8]
            )
            cache.set(base_key, items, FEATURED_MENU_TTL)
        return items

    version = _get_menu_version()
    key = f"{base_key}:{version}:{limit}"
    items = cache.get(key)
    if items is None:
        items = list(
            MenuItem.objects.select_related("category")
            .filter(is_available=True, is_featured=True, category__is_active=True)[:limit]
        )
        cache.set(key, items, FEATURED_MENU_TTL)
    return items


def get_active_offers(limit: int | None = None) -> list:
    from offers.models import Offer

    key = CACHE_KEYS["home_offers"]
    offers = cache.get(key)
    if offers is None:
        offers = list(Offer.currently_active_qs())
        cache.set(key, offers, OFFERS_TTL)
    if limit is not None:
        return offers[:limit]
    return offers


def get_active_announcements(limit: int | None = None) -> list:
    from announcements.models import Announcement

    key = CACHE_KEYS["home_announcements"]
    announcements = cache.get(key)
    if announcements is None:
        announcements = list(Announcement.currently_active_qs())
        cache.set(key, announcements, ANNOUNCEMENTS_TTL)
    if limit is not None:
        return announcements[:limit]
    return announcements


def get_menu_page_cached(category_id: int | None, page, per_page: int = 12) -> dict:
    """Return a cached evaluated menu page dict for non-search browse views.

    Never accepts free-text search queries so arbitrary `q` values cannot flood
    the cache. Out-of-range page numbers are clamped to ``num_pages`` before
    writing a cache key.
    """
    from menu.models import MenuItem

    per_page = max(1, int(per_page))
    requested_page = _normalize_page(page)

    if category_id is not None:
        active_ids = {cat.pk for cat in get_active_categories()}
        if category_id not in active_ids:
            return _build_page_payload([], 0, 1, per_page)

    version = _get_menu_version()
    cat_key = str(category_id) if category_id is not None else "all"
    count_key = f"cafeweb:menu:count:{version}:{cat_key}"
    total_count = cache.get(count_key)

    def _base_qs():
        qs = MenuItem.objects.select_related("category").filter(
            is_available=True,
            category__is_active=True,
        )
        if category_id is not None:
            qs = qs.filter(category_id=category_id)
        return qs

    if total_count is not None:
        num_pages = max(1, math.ceil(total_count / per_page))
        page_num = min(requested_page, num_pages)
        page_key = f"cafeweb:menu:page:{version}:{cat_key}:{page_num}:{per_page}"
        cached_page = cache.get(page_key)
        if cached_page is not None:
            return cached_page
        if total_count == 0:
            items = []
        else:
            offset = (page_num - 1) * per_page
            items = list(_base_qs()[offset:offset + per_page])
        payload = _build_page_payload(items, total_count, page_num, per_page)
        cache.set(page_key, payload, MENU_PAGE_TTL)
        return payload

    qs = _base_qs()
    if requested_page == 1:
        items = list(qs[:per_page])
        if len(items) < per_page:
            total_count = len(items)
        else:
            total_count = qs.count()
        cache.set(count_key, total_count, MENU_PAGE_TTL)
        page_key = f"cafeweb:menu:page:{version}:{cat_key}:1:{per_page}"
        payload = _build_page_payload(items, total_count, 1, per_page)
        cache.set(page_key, payload, MENU_PAGE_TTL)
        return payload

    total_count = qs.count()
    cache.set(count_key, total_count, MENU_PAGE_TTL)
    num_pages = max(1, math.ceil(total_count / per_page))
    page_num = min(requested_page, num_pages)
    page_key = f"cafeweb:menu:page:{version}:{cat_key}:{page_num}:{per_page}"
    cached_page = cache.get(page_key)
    if cached_page is not None:
        return cached_page
    if total_count == 0:
        items = []
    else:
        offset = (page_num - 1) * per_page
        items = list(qs[offset:offset + per_page])
    payload = _build_page_payload(items, total_count, page_num, per_page)
    cache.set(page_key, payload, MENU_PAGE_TTL)
    return payload


def invalidate_cafe_settings() -> None:
    cache.delete(CACHE_KEYS["cafe_settings"])


def invalidate_menu_cache() -> None:
    cache.delete_many([
        CACHE_KEYS["active_categories"],
        CACHE_KEYS["featured_menu_items"],
    ])
    cache.set(CACHE_KEYS["menu_items_version"], uuid.uuid4().hex, timeout=None)


def invalidate_offers_cache() -> None:
    cache.delete(CACHE_KEYS["home_offers"])


def invalidate_announcements_cache() -> None:
    cache.delete(CACHE_KEYS["home_announcements"])


def _invalidate_with_on_commit(invalidator) -> None:
    invalidator()
    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(invalidator)


def _on_cafe_settings_change(sender, **kwargs) -> None:
    _invalidate_with_on_commit(invalidate_cafe_settings)


def _on_menu_change(sender, **kwargs) -> None:
    _invalidate_with_on_commit(invalidate_menu_cache)


def _on_offer_change(sender, **kwargs) -> None:
    _invalidate_with_on_commit(invalidate_offers_cache)


def _on_announcement_change(sender, **kwargs) -> None:
    _invalidate_with_on_commit(invalidate_announcements_cache)


def register_cache_invalidation_signals() -> None:
    from announcements.models import Announcement
    from menu.models import Category, MenuItem
    from offers.models import Offer

    from .models import CafeSettings

    for model, handler, uid_prefix in (
        (CafeSettings, _on_cafe_settings_change, "cache_inv_cafe_settings"),
        (Category, _on_menu_change, "cache_inv_category"),
        (MenuItem, _on_menu_change, "cache_inv_menu_item"),
        (Offer, _on_offer_change, "cache_inv_offer"),
        (Announcement, _on_announcement_change, "cache_inv_announcement"),
    ):
        post_save.connect(handler, sender=model, dispatch_uid=f"{uid_prefix}_save")
        post_delete.connect(handler, sender=model, dispatch_uid=f"{uid_prefix}_delete")
