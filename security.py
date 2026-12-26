"""Security primitives: Bearer auth, sliding-window rate limiter, path sandboxing, ZIP guard, and SSRF-safe fetch."""

from __future__ import annotations

import heapq
import ipaddress
import io
import os
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
import zipfile
from collections import deque
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx
from PIL import Image

from config import OUTPUT_DIR, UPLOADS_DIR, get_config

# Context flag set to True for all HTTP REST and Remote MCP requests
_STRICT_REMOTE_IO: ContextVar[bool] = ContextVar("strict_remote_io", default=False)

SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
_URI_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
    "instance-data",
}

_NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")
_ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP", "TIFF", "GIF", "BMP", "MPO"}


class SecurityViolationError(PermissionError):
    """Raised when a caller violates auth, path sandboxing, or SSRF policy."""


class PayloadTooLargeError(ValueError):
    """Raised when an uploaded asset or remote download exceeds configured byte caps."""


# ---------------------------------------------------------------------------
# Authentication Helpers (Constant-Time)
# ---------------------------------------------------------------------------
def extract_bearer_token(authorization_header: str | None) -> str | None:
    """Parse an HTTP Authorization: Bearer <token> header cleanly."""
    if not authorization_header:
        return None
    parts = authorization_header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def verify_bearer_token(provided_token: str | None, expected_token: str | None) -> bool:
    """Compare Bearer tokens in constant time using secrets.compare_digest."""
    if not provided_token or not expected_token:
        return False
    return secrets.compare_digest(provided_token.encode("utf-8"), expected_token.encode("utf-8"))


# ---------------------------------------------------------------------------
# Per-Client Sliding Window Rate Limiter
# ---------------------------------------------------------------------------
class SlidingWindowRateLimiter:
    """Thread-safe 60-second sliding-window rate limiter keyed by client identifier."""

    def __init__(self, window_seconds: int = 60, max_Tracked_keys: int = 5000) -> None:
        self._window_s = float(window_seconds)
        self._max_keys = max_Tracked_keys
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def check(self, client_key: str, limit_per_window: int) -> tuple[bool, int, int]:
        """Record a request if under limit_per_window; return (allowed, remaining, retry_after_s)."""
        now = time.monotonic()
        cutoff = now - self._window_s
        with self._lock:
            if len(self._hits) > self._max_keys:
                self._evict_locked(cutoff)

            dq = self._hits.setdefault(client_key, deque())
            while dq and dq[0] < cutoff:
                dq.popleft()

            if len(dq) >= limit_per_window:
                retry_after = max(1, int(self._window_s - (now - dq[0])) + 1)
                return False, 0, retry_after

            dq.append(now)
            remaining = max(0, limit_per_window - len(dq))
            return True, remaining, 0

    def peek(self, client_key: str, limit_per_window: int) -> tuple[bool, int]:
        """Return (allowed, retry_after_s) for client_key WITHOUT recording a hit."""
        now = time.monotonic()
        cutoff = now - self._window_s
        with self._lock:
            dq = self._hits.get(client_key)
            if not dq:
                return True, 0
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= limit_per_window:
                return False, max(1, int(self._window_s - (now - dq[0])) + 1)
            return True, 0

    def _evict_locked(self, cutoff: float) -> None:
        """Drop stale buckets, then the lightest active ones, so a key flood cannot reset throttled clients."""
        stale_keys = [k for k, dq in self._hits.items() if not dq or dq[-1] < cutoff]
        for k in stale_keys:
            del self._hits[k]
        overflow = len(self._hits) - self._max_keys
        if overflow > 0:
            for k in heapq.nsmallest(overflow, self._hits, key=lambda key: len(self._hits[key])):
                del self._hits[k]

    def reset(self) -> None:
        """Clear all recorded rate-limit buckets (useful in isolated tests)."""
        with self._lock:
            self._hits.clear()


GLOBAL_RATE_LIMITER = SlidingWindowRateLimiter(window_seconds=60)
AUTH_FAILURE_LIMITER = SlidingWindowRateLimiter(window_seconds=60)


def resolve_client_ip(peer_host: str | None, forwarded_for: str | None, trusted_proxy_hops: int) -> str:
    """Resolve the real client IP without trusting client-supplied X-Forwarded-For entries.

    Each trusted proxy appends the address it received the request from, so the entry written by the
    outermost trusted proxy is the `trusted_proxy_hops`-th value counted from the RIGHT. Anything to its
    left is attacker-controlled. With 0 hops (or a missing/short header) the socket peer is used.
    """
    peer = (peer_host or "").strip() or "unknown"
    if trusted_proxy_hops <= 0 or not forwarded_for:
        return peer
    entries = [part.strip() for part in forwarded_for.split(",") if part.strip()]
    if len(entries) < trusted_proxy_hops:
        return peer
    candidate = entries[-trusted_proxy_hops]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return peer


# ---------------------------------------------------------------------------
# File System & Archive Security Helpers
# ---------------------------------------------------------------------------
def validate_safe_filename(filename: str) -> str:
    """Ensure a filename contains no separators, traversal, or control characters."""
    clean = (filename or "").strip()
    if "\x00" in clean or "/" in clean or "\\" in clean or ".." in clean:
        raise SecurityViolationError("Invalid filename: path separators or traversal are forbidden.")
    if not SAFE_FILENAME_RE.fullmatch(clean):
        raise SecurityViolationError("Invalid filename format.")
    return clean


def get_allowed_input_roots() -> list[Path]:
    """Return allowed local directories for reading image/CSV inputs based on execution context."""
    cfg = get_config()
    roots = [OUTPUT_DIR.resolve(), UPLOADS_DIR.resolve()]
    if not _STRICT_REMOTE_IO.get() and not cfg.is_production:
        # Permit temporary test files for local in-process dev/test scripts only
        roots.append(Path(tempfile.gettempdir()).resolve())
    return roots


def _assert_no_symlink_components(candidate: Path, stop_root: Path) -> None:
    """Reject symlinks at the target or any intermediate component up to stop_root."""
    cur = candidate
    stop_resolved = stop_root.resolve()
    while True:
        if cur.exists() and cur.is_symlink():
            raise SecurityViolationError(f"Symlink access is forbidden: {cur.name}")
        try:
            if cur.resolve() == stop_resolved:
                break
        except OSError:
            break
        if cur.parent == cur:
            break
        cur = cur.parent


def resolve_safe_path(
    user_path: str,
    allowed_roots: Sequence[Path],
    *,
    default_root: Path | None = None,
    allow_missing: bool = False,
) -> Path:
    """Resolve a user-supplied path strictly within allowed_roots, blocking traversal & symlinks."""
    raw = (user_path or "").strip()
    if not raw or "\x00" in raw:
        raise SecurityViolationError("Empty or null-byte path is forbidden.")

    # Block foreign URI schemes masquerading as local paths (Windows drive C:\ is length-1 prefix, allowed in dev)
    scheme_m = _URI_SCHEME_RE.match(raw)
    if scheme_m and len(scheme_m.group(1)) > 1:
        raise SecurityViolationError(f"Unsupported URI scheme '{scheme_m.group(1)}' for local file access.")

    raw_path = Path(raw)
    if ".." in raw_path.parts:
        raise SecurityViolationError("Parent directory traversal ('..') is forbidden.")

    resolved_roots = [r.resolve() for r in allowed_roots]
    if not raw_path.is_absolute():
        search_bases = [default_root.resolve()] if default_root is not None else []
        for root in resolved_roots:
            if root not in search_bases:
                search_bases.append(root)
        # Try matching an existing file across search bases first, else anchor to first search base
        candidate = search_bases[0] / raw_path
        for base in search_bases:
            probe = base / raw_path
            if probe.exists():
                candidate = probe
                break
    else:
        candidate = raw_path

    resolved = candidate.resolve()
    matching_root: Path | None = None
    for root in resolved_roots:
        if resolved.is_relative_to(root):
            matching_root = root
            break

    if matching_root is None:
        raise SecurityViolationError("Access denied: path escapes permitted workspace directory.")

    _assert_no_symlink_components(candidate, matching_root)
    if not allow_missing and not resolved.is_file():
        raise FileNotFoundError(f"File not found: {resolved.name}")
    return resolved


def safe_extract_zip(
    zip_path: Path,
    dest_dir: Path,
    *,
    max_files: int = 200,
    max_uncompressed_bytes: int = 100 * 1024 * 1024,
) -> list[Path]:
    """Extract a ZIP archive safely, blocking ZipSlip path traversal, symlinks, and zip bombs."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    total_bytes = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise SecurityViolationError(f"ZIP archive exceeds maximum allowed entry count ({max_files}).")

        for info in infos:
            # Reject Unix symlinks stored inside ZIP
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise SecurityViolationError(f"ZIP contains forbidden symlink entry: {info.filename}")

            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts or ":" in info.filename:
                raise SecurityViolationError(f"ZIP contains unsafe path traversal entry: {info.filename}")

            target = (dest_root / member_path).resolve()
            if not target.is_relative_to(dest_root):
                raise SecurityViolationError(f"ZIP entry escapes destination directory: {info.filename}")

            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_uncompressed_bytes:
                        raise PayloadTooLargeError("ZIP uncompressed contents exceed maximum safe size limit.")
                    dst.write(chunk)
            extracted.append(target)

    return extracted


# ---------------------------------------------------------------------------
# SSRF & Remote Image Fetch Hardening
# ---------------------------------------------------------------------------
def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True unless IP is a globally routable public unicast address.

    `not is_global` additionally blocks shared/CGNAT space (100.64.0.0/10, e.g. Alibaba Cloud metadata
    100.100.100.200), benchmarking (198.18.0.0/15), documentation/TEST-NET ranges and IPv6 special ranges.
    """
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            return _is_disallowed_ip(ip_obj.ipv4_mapped)
        # 6to4 (2002::/16) and NAT64 (64:ff9b::/96) embed an IPv4 target: judge the embedded address too
        if ip_obj.sixtofour is not None and _is_disallowed_ip(ip_obj.sixtofour):
            return True
        if ip_obj in _NAT64_PREFIX and _is_disallowed_ip(ipaddress.IPv4Address(int(ip_obj) & 0xFFFFFFFF)):
            return True
    return bool(
        not ip_obj.is_global
        or ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_public_http_url(raw_url: str) -> tuple[str, list[str]]:
    """Validate that an external URL is public HTTP(S), not localhost/metadata/private IP."""
    cleaned = (raw_url or "").strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise SecurityViolationError("Invalid remote image URL.")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise SecurityViolationError(f"Blocked URL scheme '{scheme or 'unknown'}': only HTTP/HTTPS allowed.")

    if parsed.username or parsed.password:
        raise SecurityViolationError("Embedded credentials in URL are forbidden.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SecurityViolationError("URL is missing a valid hostname.")

    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith((".local", ".localhost", ".internal")):
        raise SecurityViolationError(f"Blocked internal/metadata hostname: {hostname}")

    port = parsed.port or (443 if scheme == "https" else 80)

    # Check direct IP literals first (catches 127.0.0.1, 169.254.169.254, [::1], etc.)
    try:
        ip_lit = ipaddress.ip_address(hostname)
        if _is_disallowed_ip(ip_lit):
            raise SecurityViolationError(f"Blocked private/reserved IP address: {hostname}")
        return cleaned, [str(ip_lit)]
    except ValueError:
        pass

    # Resolve DNS and block any private/internal resolution (also catches integer/hex IP forms where resolved)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Failed to resolve remote hostname '{hostname}': {exc}") from exc

    if not addr_infos:
        raise ValueError(f"No IP addresses resolved for hostname '{hostname}'.")

    resolved_ips: list[str] = []
    for family, _, _, _, sockaddr in addr_infos:
        ip_str = sockaddr[0]
        # Strip IPv6 scope ID if present (e.g. fe80::1%eth0)
        ip_clean = ip_str.split("%", 1)[0]
        ip_obj = ipaddress.ip_address(ip_clean)
        if _is_disallowed_ip(ip_obj):
            raise SecurityViolationError(f"Blocked hostname resolving to disallowed/internal IP ({ip_clean}).")
        if ip_clean not in resolved_ips:
            resolved_ips.append(ip_clean)

    return cleaned, resolved_ips


def verify_image_bytes(data: bytes) -> str:
    """Confirm payload bytes decode as a safe raster image via Pillow and return uppercase format."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = (img.format or "").upper()
            img.verify()
    except Exception as exc:
        raise ValueError("Payload is not a valid raster image.") from exc

    if fmt not in _ALLOWED_IMAGE_FORMATS:
        raise SecurityViolationError(f"Unsupported or disallowed image format '{fmt}'.")
    return fmt


class _PinnedSyncBackend(httpcore.SyncBackend):
    """Socket backend pinning outbound TCP connections directly to pre-validated public IPs."""

    def __init__(self, pinned_host_ip: dict[str, str]) -> None:
        super().__init__()
        self._pinned_host_ip = pinned_host_ip

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        norm_host = host.strip().lower().rstrip(".")
        pinned_ip = self._pinned_host_ip.get(norm_host)
        if not pinned_ip:
            raise SecurityViolationError(f"Rejected unpinned outbound TCP connection for host '{norm_host}'.")
        if _is_disallowed_ip(ipaddress.ip_address(pinned_ip)):
            raise SecurityViolationError(f"Blocked outbound TCP connection to disallowed IP '{pinned_ip}'.")
        # Connect directly to the validated numeric IP (preventing OS DNS rebinding),
        # while httpcore keeps the original hostname for HTTP Host, TLS SNI & cert verification.
        return super().connect_tcp(
            pinned_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


def _create_pinned_transport(pinned_host_ip: dict[str, str]) -> httpx.HTTPTransport:
    """Create an httpx HTTPTransport bound to a pinned public IP backend."""
    transport = httpx.HTTPTransport(trust_env=False)
    transport._pool._network_backend = _PinnedSyncBackend(pinned_host_ip)  # type: ignore[attr-defined]
    return transport


def safe_fetch_image_bytes(
    url: str,
    *,
    max_bytes: int | None = None,
    timeout_s: float | None = None,
    max_redirects: int = 3,
) -> bytes:
    """Download a remote image safely using DNS-rebinding-resistant IP pinning and redirect validation."""
    cfg = get_config()
    byte_cap = max_bytes if max_bytes is not None else cfg.max_remote_image_bytes
    req_timeout = timeout_s if timeout_s is not None else cfg.remote_fetch_timeout_s

    current_url, resolved_ips = validate_public_http_url(url)
    timeout_cfg = httpx.Timeout(req_timeout, connect=min(5.0, req_timeout))

    for hop in range(max_redirects + 1):
        parsed = urlsplit(current_url)
        norm_host = (parsed.hostname or "").strip().lower().rstrip(".")
        pinned_ip = resolved_ips[0]
        if _is_disallowed_ip(ipaddress.ip_address(pinned_ip)):
            raise SecurityViolationError(f"Blocked disallowed IP address '{pinned_ip}'.")

        # Create a fresh IP-pinned client per hop so redirects never reuse stale sockets
        transport = _create_pinned_transport({norm_host: pinned_ip})
        with httpx.Client(follow_redirects=False, timeout=timeout_cfg, transport=transport) as client:
            with client.stream(
                "GET",
                current_url,
                headers={"Accept": "image/png,image/jpeg,image/webp,image/tiff,image/*;q=0.8"},
            ) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise ValueError("HTTP redirect response missing Location header.")
                    if hop >= max_redirects:
                        raise SecurityViolationError("Exceeded maximum HTTP redirect limit.")
                    next_url = urljoin(current_url, location)
                    current_url, resolved_ips = validate_public_http_url(next_url)
                    continue

                resp.raise_for_status()

                content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                if content_type:
                    if content_type == "image/svg+xml" or (
                        not content_type.startswith("image/") and content_type != "application/octet-stream"
                    ):
                        raise SecurityViolationError(f"Disallowed remote Content-Type '{content_type}'.")

                content_len = resp.headers.get("content-length")
                if content_len:
                    try:
                        if int(content_len) > byte_cap:
                            raise PayloadTooLargeError(
                                f"Remote image exceeds maximum allowed size ({byte_cap // (1024 * 1024)} MB)."
                            )
                    except ValueError:
                        pass

                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes(chunk_size=65536):
                    total += len(chunk)
                    if total > byte_cap:
                        raise PayloadTooLargeError(
                            f"Remote image exceeds maximum allowed size ({byte_cap // (1024 * 1024)} MB)."
                        )
                    chunks.append(chunk)
                data = b"".join(chunks)
                verify_image_bytes(data)
                return data

    raise SecurityViolationError("Exceeded maximum HTTP redirect limit.")


def safe_load_image_bytes(source: str, *, max_bytes: int | None = None) -> bytes:
    """Safely load raster image bytes from either an SSRF-validated URL or a sandboxed local path."""
    cleaned = (source or "").strip()
    if not cleaned:
        raise ValueError("Image source must not be empty.")

    lowered = cleaned.lower()
    if lowered.startswith(("http://", "https://")):
        return safe_fetch_image_bytes(cleaned, max_bytes=max_bytes)

    local_path = resolve_safe_path(cleaned, get_allowed_input_roots(), default_root=UPLOADS_DIR)
    cap = max_bytes if max_bytes is not None else get_config().max_remote_image_bytes
    if local_path.stat().st_size > cap:
        raise PayloadTooLargeError("Local image file exceeds maximum allowed size.")
    data = local_path.read_bytes()
    verify_image_bytes(data)
    return data
