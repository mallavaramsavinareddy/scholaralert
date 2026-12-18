import logging
import urllib.robotparser
from urllib.parse import urlparse

import requests

from app.core.config import get_settings
from app.core.url_security import (
    ResponseTooLargeError,
    UnsafeURLError,
    safe_http_get,
    validate_public_http_url,
)

logger = logging.getLogger(__name__)


def check_robots_txt(target_url: str) -> tuple[bool, str]:
    """
    Check whether fetching target_url is permitted by the site's robots.txt.
    Uses SSRF-safe fetching with redirect re-validation, timeout, and size limits.
    Returns (is_allowed, status_message).
    """
    settings = get_settings()
    try:
        cleaned = validate_public_http_url(target_url)
    except UnsafeURLError:
        return False, "INVALID_URL"

    parsed = urlparse(cleaned)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = urllib.robotparser.RobotFileParser()
    try:
        status_code, body_bytes, _, _ = safe_http_get(
            robots_url,
            headers={"User-Agent": settings.HTTP_USER_AGENT},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
            max_bytes=256 * 1024,  # robots.txt capped at 256 KB
            max_redirects=settings.SAFE_FETCH_MAX_REDIRECTS,
        )
        if status_code == 404:
            return True, "ALLOWED_NO_ROBOTS_TXT"
        if status_code >= 400:
            return False, f"BLOCKED_ROBOTS_HTTP_{status_code}"
        rp.parse(body_bytes.decode("utf-8", errors="replace").splitlines())
        allowed = rp.can_fetch(settings.HTTP_USER_AGENT, cleaned)
        return allowed, "ALLOWED" if allowed else "DISALLOWED_BY_ROBOTS_TXT"
    except (UnsafeURLError, ResponseTooLargeError) as exc:
        logger.warning("Blocked unsafe robots.txt fetch at %s: %s", robots_url, exc)
        return False, f"BLOCKED_UNSAFE_URL: {type(exc).__name__}"
    except requests.RequestException as exc:
        logger.warning("Could not fetch robots.txt at %s: %s", robots_url, exc)
        return False, f"ROBOTS_UNREACHABLE: {type(exc).__name__}"
