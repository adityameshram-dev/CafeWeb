from functools import wraps

from django.core.cache import cache
from django.http import HttpResponse


def _client_ip(request) -> str:
    # Intentionally reads REMOTE_ADDR rather than X-Forwarded-For so clients
    # cannot spoof their IP header to bypass rate limits. Behind a trusted
    # reverse proxy, rewrite REMOTE_ADDR in proxy-aware middleware configured
    # to trust only known proxy hops.
    return request.META.get("REMOTE_ADDR") or "unknown"


def rate_limit_post(scope: str, limit: int, window_seconds: int = 3600):
    """Rate-limit POST requests per client IP using Django's cache."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if request.method == "POST":
                key = f"rl:{scope}:{_client_ip(request)}"
                if cache.add(key, 1, timeout=window_seconds):
                    count = 1
                else:
                    try:
                        count = cache.incr(key)
                    except ValueError:
                        # Key expired between add() and incr(); re-seed it safely.
                        if cache.add(key, 1, timeout=window_seconds):
                            count = 1
                        else:
                            try:
                                count = cache.incr(key)
                            except ValueError:
                                count = 1
                if count > limit:
                    response = HttpResponse(
                        "Too many requests. Please wait and try again.",
                        status=429,
                        content_type="text/plain",
                    )
                    response["Retry-After"] = str(window_seconds)
                    return response
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
