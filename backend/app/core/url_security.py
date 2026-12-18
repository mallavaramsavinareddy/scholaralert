
"""
URL validation and SSRF-safe outbound HTTP fetching utilities.
"""

import ipaddress
import socket
from typing import Optional
from urllib.parse import urljoin, urlparse

import requests

ALLOWED_SCHEMES = {"http", "https"}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.aws.internal",
    "metadata",
}

CLOUD_METADATA_NETWORKS = (
    ipaddress.ip_network("169.254.169.254/32"),
    ipaddress.ip_network("169.254.170.2/32"),
    ipaddress.ip_network("100.64.0.0/10"),
)


class UnsafeURLError(ValueError):
    """Raised when a URL fails security checks."""


class ResponseTooLargeError(ValueError):
    """Raised when an HTTP response exceeds the allowed byte limit."""


def validate_public_http_url(url: str, *, allow_credentials: bool = False) -> str:
    """
    Validate that the URL uses HTTP or HTTPS with a valid hostname.
    Rejects dangerous schemes, credentials and malformed URLs.
    """
    if not isinstance(url, str):
        raise UnsafeURLError("URL must be a string.")

    cleaned = url.strip()

    if not cleaned:
        raise UnsafeURLError("URL cannot be empty.")

    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise UnsafeURLError("URL contains invalid control characters.")

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()

    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError(
            f"URL scheme '{scheme or 'missing'}' is not allowed. "
            "Only HTTP and HTTPS URLs are permitted."
        )

    if not parsed.hostname:
        raise UnsafeURLError("URL must include a valid hostname.")

    if not allow_credentials and (
        parsed.username is not None or parsed.password is not None
    ):
        raise UnsafeURLError("URLs with embedded credentials are not allowed.")

    return cleaned


def is_safe_public_ip(ip_str: str) -> bool:
    """Return True only if the IP is globally routable and non-metadata."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False

    for net in CLOUD_METADATA_NETWORKS:
        if ip.version == net.version and ip in net:
            return False

    return True


def assert_safe_fetch_target(url: str) -> str:
    """
    Validate URL scheme and DNS resolution.
    Rejects private, loopback, link-local and metadata IP addresses.
    """
    cleaned = validate_public_http_url(url)
    parsed = urlparse(cleaned)

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")

    if (
        not hostname
        or hostname in BLOCKED_HOSTNAMES
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
    ):
        raise UnsafeURLError(
            f"Hostname '{hostname}' is blocked for outbound fetching."
        )

    try:
        direct_ip = ipaddress.ip_address(hostname)
    except ValueError:
        direct_ip = None

    if direct_ip is not None:
        if not is_safe_public_ip(str(direct_ip)):
            raise UnsafeURLError(
                f"IP address '{hostname}' is not allowed for outbound fetching."
            )
        return cleaned

    port = parsed.port or (
        443 if parsed.scheme.lower() == "https" else 80
    )

    try:
        infos = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM
        )
    except socket.gaierror as exc:
        raise UnsafeURLError(
            f"Could not resolve hostname '{hostname}': {exc}"
        ) from exc

    resolved_ips = {
        info[4][0]
        for info in infos
        if info and info[4]
    }

    if not resolved_ips:
        raise UnsafeURLError(
            f"Hostname '{hostname}' did not resolve to any IP address."
        )

    for ip_str in resolved_ips:
        if not is_safe_public_ip(ip_str):
            raise UnsafeURLError(
                f"Hostname '{hostname}' resolved to disallowed IP address '{ip_str}'."
            )

    return cleaned


def _check_connected_peer_ip(resp: requests.Response) -> None:
    """
    Best-effort secondary check against DNS rebinding.
    Checks the actual connected peer IP before reading the response body.
    """
    try:
        raw = getattr(resp, "raw", None)
        conn = getattr(raw, "_connection", None)
        sock = getattr(conn, "sock", None)

        if sock is None:
            return

        peer = sock.getpeername()

        if (
            peer
            and isinstance(peer[0], str)
            and not is_safe_public_ip(peer[0])
        ):
            raise UnsafeURLError(
                f"Connected peer IP '{peer[0]}' is disallowed "
                "(possible DNS rebinding)."
            )

    except UnsafeURLError:
        raise

    except Exception:
        # Mocked responses or non-socket adapters may not expose a socket.
        return


def safe_http_get(
    url: str,
    *,
    headers: Optional[dict[str, str]] = None,
    params: Optional[dict] = None,
    timeout: int = 15,
    max_bytes: int = 5 * 1024 * 1024,
    max_redirects: int = 3,
) -> tuple[int, bytes, dict[str, str], str]:
    """
    Perform an SSRF-safe HTTP GET request.

    - Validates initial URL and every redirect.
    - Disables automatic redirects.
    - Checks connected peer IP.
    - Enforces timeout and maximum response size.
    - Streams response content to avoid unrestricted downloads.

    Returns:
        (status_code, body_bytes, response_headers, final_url)
    """

    current_url = assert_safe_fetch_target(url)
    current_params = params

    for hop in range(max_redirects + 1):

        with requests.get(
            current_url,
            headers=headers,
            params=current_params,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        ) as resp:

            # Query parameters are only used on the initial request.
            current_params = None

            _check_connected_peer_ip(resp)

            # Handle redirects manually.
            if resp.status_code in REDIRECT_STATUSES:

                if hop >= max_redirects:
                    raise UnsafeURLError(
                        f"Exceeded maximum redirect limit ({max_redirects})."
                    )

                location = resp.headers.get("Location")

                if not location:
                    raise UnsafeURLError(
                        "Redirect response missing Location header."
                    )

                next_url = urljoin(current_url, location.strip())

                current_url = assert_safe_fetch_target(next_url)

                continue

            # Check declared response size.
            content_length = resp.headers.get("Content-Length")

            if content_length:
                try:
                    declared_size = int(content_length)
                except (TypeError, ValueError):
                    declared_size = None

                if declared_size is not None and declared_size > max_bytes:
                    raise ResponseTooLargeError(
                        f"Response Content-Length ({declared_size} bytes) "
                        f"exceeds limit ({max_bytes} bytes)."
                    )

            # Check actual downloaded response size.
            chunks: list[bytes] = []
            total = 0

            for chunk in resp.iter_content(chunk_size=16384):

                if not chunk:
                    continue

                total += len(chunk)

                if total > max_bytes:
                    raise ResponseTooLargeError(
                        f"Response exceeded maximum allowed size "
                        f"({max_bytes} bytes)."
                    )

                chunks.append(chunk)

            return (
                resp.status_code,
                b"".join(chunks),
                dict(resp.headers),
                current_url,
            )

    raise UnsafeURLError(
        f"Exceeded maximum redirect limit ({max_redirects})."
    )
