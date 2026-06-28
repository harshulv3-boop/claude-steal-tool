"""Lightweight security utilities: input validation + in-memory rate limiting.

NOTE (scale): the rate limiter is process-local. With multiple backend replicas
it limits per-replica, not globally. Move to Redis (or enforce at the API
gateway / ingress) before horizontal scaling.
"""
import base64
import binascii
import ipaddress
import socket
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from fastapi import HTTPException, Request

ALLOWED_IMAGE_MIME = {"image/png", "image/jpeg", "image/webp"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB decoded
MAX_HTML_CHARS = 200_000
MAX_PROMPT_CHARS = 4_000

_BUCKETS = defaultdict(lambda: defaultdict(deque))  # name -> ip -> deque[timestamps]


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request, name: str, limit: int, window: float = 60.0) -> None:
    ip = _client_ip(request)
    now = time.time()
    dq = _BUCKETS[name][ip]
    while dq and now - dq[0] > window:
        dq.popleft()
    if len(dq) >= limit:
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Please slow down.")
    dq.append(now)


def validate_image_payload(image: str) -> None:
    if not image or not isinstance(image, str):
        raise HTTPException(status_code=400, detail="Image is required.")
    b64 = image
    if image.startswith("data:"):
        try:
            header, b64 = image.split(",", 1)
        except ValueError:
            raise HTTPException(status_code=400, detail="Malformed image data URL.")
        mime = header.split(";")[0].replace("data:", "").strip().lower()
        if mime not in ALLOWED_IMAGE_MIME:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported image type '{mime}'. Use PNG, JPEG or WEBP.",
            )
    approx_bytes = (len(b64) * 3) // 4
    if approx_bytes > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image too large (max 8MB).")
    try:
        base64.b64decode(b64[: 4096] + "===", validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="Invalid base64 image data.")


def validate_text(value: str, max_chars: int, field: str) -> None:
    if value is None or not str(value).strip():
        raise HTTPException(status_code=400, detail=f"{field} is required.")
    if len(value) > max_chars:
        raise HTTPException(status_code=400, detail=f"{field} too long (max {max_chars} chars).")


def validate_public_url(url: str) -> str:
    """SSRF guard: only http(s) to public IPs. Returns normalized url."""
    if not url or not isinstance(url, str):
        raise HTTPException(status_code=400, detail="URL is required.")
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        u = urlparse(url)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid URL.")
    if u.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="URL must be http or https.")
    host = u.hostname
    if not host:
        raise HTTPException(status_code=400, detail="Invalid URL host.")
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        raise HTTPException(status_code=400, detail="Could not resolve host.")
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise HTTPException(status_code=400, detail="URL resolves to a non-public address.")
    return url
