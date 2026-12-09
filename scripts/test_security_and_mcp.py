"""Comprehensive Security, SSRF, Path-Safety, Print Size, and MCP Protocol Test Suite (Phase 8)."""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpcore
import httpx
from fastapi.testclient import TestClient
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import OUTPUT_DIR, validate_runtime_security
from main import app
from security import (
    AUTH_FAILURE_LIMITER,
    GLOBAL_RATE_LIMITER,
    SlidingWindowRateLimiter,
    resolve_client_ip,
    PayloadTooLargeError,
    SecurityViolationError,
    _PinnedSyncBackend,
    safe_extract_zip,
    safe_fetch_image_bytes,
    validate_public_http_url,
    verify_bearer_token,
)


@contextmanager
def _temp_env(**overrides: str):
    prev = {k: os.environ.get(k) for k in overrides}
    try:
        for k, v in overrides.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, old in prev.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old


def _make_png_bytes(color: tuple[int, int, int] = (20, 90, 180)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), color).save(buf, format="PNG")
    return buf.getvalue()


def _parse_mcp_sse_json(text: str) -> dict:
    for line in text.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    return json.loads(text)


def test_bearer_token_and_auth() -> None:
    assert verify_bearer_token("abc", "abc") is True
    assert verify_bearer_token("abc", "abd") is False
    assert verify_bearer_token("", "abc") is False
    assert verify_bearer_token(None, "abc") is False

    GLOBAL_RATE_LIMITER.reset()
    AUTH_FAILURE_LIMITER.reset()
    with TestClient(app) as client:
        # 1. Production fail-closed for all unsafe auth configurations
        unsafe_prod_configs = [
            {"ENVIRONMENT": "production", "API_AUTH_TOKEN": "", "MCP_AUTH_TOKEN": "", "ALLOW_UNAUTHENTICATED": "false"},
            {"ENVIRONMENT": "production", "API_AUTH_TOKEN": "only_rest", "MCP_AUTH_TOKEN": "", "ALLOW_UNAUTHENTICATED": "false"},
            {"ENVIRONMENT": "production", "API_AUTH_TOKEN": "", "MCP_AUTH_TOKEN": "only_mcp", "ALLOW_UNAUTHENTICATED": "false"},
            {"ENVIRONMENT": "production", "API_AUTH_TOKEN": "", "MCP_AUTH_TOKEN": "", "ALLOW_UNAUTHENTICATED": "true"},
            {"ENVIRONMENT": "production", "API_AUTH_TOKEN": "rest_ok", "MCP_AUTH_TOKEN": "mcp_ok", "ALLOW_UNAUTHENTICATED": "true"},
        ]
        for cfg_env in unsafe_prod_configs:
            with _temp_env(**cfg_env):
                try:
                    validate_runtime_security()
                    raise AssertionError(f"Expected RuntimeError for unsafe prod config: {cfg_env}")
                except RuntimeError:
                    pass
                # Public health endpoints stay accessible (200)
                assert client.get("/health").status_code == 200
                assert client.head("/").status_code == 200
                # Protected REST & /mcp fail closed (503) even when ALLOW_UNAUTHENTICATED=true
                assert client.post("/generate-design", json={"headline": "Test"}).status_code == 503
                assert (
                    client.post(
                        "/mcp",
                        headers={"Accept": "application/json, text/event-stream"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    ).status_code
                    == 503
                )

        # 2. Enforced Bearer Auth for REST & separate MCP token
        with _temp_env(
            ENVIRONMENT="production",
            API_AUTH_TOKEN="rest_secret_tok_123",
            MCP_AUTH_TOKEN="mcp_secret_tok_456",
            ALLOW_UNAUTHENTICATED="false",
        ):
            validate_runtime_security()  # Must succeed without error
            # Health & templates remain public
            assert client.get("/health").status_code == 200
            assert client.head("/health").status_code == 200
            assert client.head("/").status_code == 200
            assert client.get("/templates").status_code == 200

            # Unauthenticated / wrong token rejected with 401 + Security headers
            r_no_auth = client.post("/generate-design", json={"headline": "Unauth"})
            assert r_no_auth.status_code == 401
            assert r_no_auth.headers.get("x-content-type-options") == "nosniff"
            assert r_no_auth.headers.get("x-frame-options") == "DENY"

            r_bad_auth = client.post(
                "/generate-design",
                headers={"Authorization": "Bearer wrong_token"},
                json={"headline": "BadAuth"},
            )
            assert r_bad_auth.status_code == 401

            r_dl_noauth = client.get("/download/nonexistent.pdf")
            assert r_dl_noauth.status_code == 401

            # MCP rejects missing or REST token
            r_mcp_wrong = client.post(
                "/mcp",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Authorization": "Bearer rest_secret_tok_123",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            assert r_mcp_wrong.status_code == 401
            assert "Bearer" in r_mcp_wrong.headers.get("www-authenticate", "")

            # Valid REST auth succeeds
            r_ok = client.post(
                "/generate-design",
                headers={"Authorization": "Bearer rest_secret_tok_123"},
                json={"template_name": "modern_offer_flyer", "size": "A5", "headline": "AUTH TEST"},
            )
            assert r_ok.status_code == 200, r_ok.text
            pdf_name = r_ok.json()["pdf_filename"]

            r_dl_ok = client.get(
                f"/download/{pdf_name}",
                headers={"Authorization": "Bearer rest_secret_tok_123"},
            )
            assert r_dl_ok.status_code == 200 and r_dl_ok.headers["content-type"] == "application/pdf"
    print("[PASS] Authentication (production fail-closed, 401 challenge, REST/MCP token isolation, security headers)")


def test_rate_limit_and_payload_caps() -> None:
    GLOBAL_RATE_LIMITER.reset()
    with TestClient(app) as client:
        with _temp_env(
            ENVIRONMENT="development",
            API_AUTH_TOKEN="",
            RATE_LIMIT_RPM="10",
            MAX_JSON_BODY_BYTES="4096",
            MAX_UPLOAD_BYTES="8192",
        ):
            # 1. Content-Length oversized JSON payload check (> 4096 bytes -> 413)
            huge_body = {"template_name": "modern_offer_flyer", "size": "A5", "headline": "A", "body_text": "X" * 5000}
            r_big = client.post("/generate-design", json=huge_body)
            assert r_big.status_code == 413, r_big.text

            # 2. Streaming chunked POST WITHOUT Content-Length exceeding limit (REST + MCP -> 413)
            def _oversized_chunks():
                yield b'{"template_name":"modern_offer_flyer","headline":"'
                for _ in range(10):
                    yield b"A" * 600
                yield b'"}'

            r_chunked_rest = client.post(
                "/generate-design",
                headers={"Content-Type": "application/json"},
                content=_oversized_chunks(),
            )
            assert r_chunked_rest.status_code == 413, r_chunked_rest.text

            r_chunked_mcp = client.post(
                "/mcp",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                content=_oversized_chunks(),
            )
            assert r_chunked_mcp.status_code == 413, r_chunked_mcp.text

            # Streaming chunked POST WITHOUT Content-Length under limit succeeds (200)
            def _small_chunks():
                yield b'{"subject_count":'
                yield b"1}"

            r_chunked_ok = client.post(
                "/assess-face-drift",
                headers={"Content-Type": "application/json"},
                content=_small_chunks(),
            )
            assert r_chunked_ok.status_code == 200, r_chunked_ok.text

            # Invalid Pydantic validation (-> 422)
            r_bad = client.post("/generate-design", json={"template_name": "unknown_tpl", "headline": "Test"})
            assert r_bad.status_code == 422

        # 3. Sliding-window Rate Limit (3 allowed, 4th -> 429)
        with _temp_env(ENVIRONMENT="development", API_AUTH_TOKEN="", RATE_LIMIT_RPM="3"):
            GLOBAL_RATE_LIMITER.reset()
            for _ in range(3):
                r_rl = client.post("/assess-face-drift", json={"subject_count": 1})
                assert r_rl.status_code == 200
            r_429 = client.post("/assess-face-drift", json={"subject_count": 1})
            assert r_429.status_code == 429
            assert "retry-after" in r_429.headers
    GLOBAL_RATE_LIMITER.reset()
    print("[PASS] Rate limiting (429 + Retry-After), Content-Length + chunked streaming body caps (413), and validation (422)")

def test_rate_limit_keying_and_auth_throttle() -> None:
    # X-Forwarded-For: only the entry written by the trusted proxy (counted from the right) is used
    assert resolve_client_ip("10.0.0.1", "1.1.1.1, 8.8.8.8", 1) == "8.8.8.8"
    assert resolve_client_ip("10.0.0.1", "spoof, 1.1.1.1, 8.8.8.8", 2) == "1.1.1.1"
    assert resolve_client_ip("10.0.0.1", "1.1.1.1", 0) == "10.0.0.1"
    assert resolve_client_ip("10.0.0.1", "not-an-ip", 1) == "10.0.0.1"
    assert resolve_client_ip("10.0.0.1", "", 1) == "10.0.0.1"
    assert resolve_client_ip(None, None, 1) == "unknown"

    # Eviction under key flood drops lightest buckets, never a throttled heavy client
    lim = SlidingWindowRateLimiter(window_seconds=60, max_Tracked_keys=5)
    for _ in range(3):
        lim.check("heavy", 3)
    for i in range(20):
        lim.check(f"flood-{i}", 3)
    assert lim.check("heavy", 3)[0] is False, "Key flood evicted a throttled client's bucket"
    assert lim.peek("heavy", 3)[0] is False and lim.peek("never-seen", 3) == (True, 0)

    GLOBAL_RATE_LIMITER.reset()
    AUTH_FAILURE_LIMITER.reset()
    with TestClient(app) as client:
        # Rotating spoofed X-Forwarded-For or random Bearer tokens must not mint fresh buckets
        with _temp_env(ENVIRONMENT="development", API_AUTH_TOKEN="", TRUSTED_PROXY_HOPS="0", RATE_LIMIT_RPM="3"):
            GLOBAL_RATE_LIMITER.reset()
            codes = [
                client.get(
                    "/templates",
                    headers={"X-Forwarded-For": f"203.0.113.{i}", "Authorization": f"Bearer random-{i}"},
                ).status_code
                for i in range(5)
            ]
            assert codes == [200, 200, 200, 429, 429], codes

        # Failed auth attempts are throttled per IP (10/min -> 429), even when the 11th token is correct
        with _temp_env(
            ENVIRONMENT="production",
            API_AUTH_TOKEN="rest_secret_tok_123",
            MCP_AUTH_TOKEN="mcp_secret_tok_456",
            AUTH_FAILURE_LIMIT_RPM="10",
            RATE_LIMIT_RPM="120",
        ):
            AUTH_FAILURE_LIMITER.reset()
            GLOBAL_RATE_LIMITER.reset()
            for i in range(10):
                r = client.post("/assess-face-drift", json={"subject_count": 1}, headers={"Authorization": f"Bearer bad-{i}"})
                assert r.status_code == 401, r.status_code
            r_locked = client.post(
                "/assess-face-drift", json={"subject_count": 1}, headers={"Authorization": "Bearer rest_secret_tok_123"}
            )
            assert r_locked.status_code == 429 and "retry-after" in r_locked.headers

            # Shared valid token is bucketed per client IP (Render-style single proxy hop)
            AUTH_FAILURE_LIMITER.reset()
            GLOBAL_RATE_LIMITER.reset()
            with _temp_env(RATE_LIMIT_RPM="2", TRUSTED_PROXY_HOPS="1"):
                auth = {"Authorization": "Bearer rest_secret_tok_123"}
                for _ in range(2):
                    assert client.post(
                        "/assess-face-drift", json={"subject_count": 1}, headers={**auth, "X-Forwarded-For": "8.8.8.8"}
                    ).status_code == 200
                assert client.post(
                    "/assess-face-drift", json={"subject_count": 1}, headers={**auth, "X-Forwarded-For": "8.8.8.8"}
                ).status_code == 429
                # A different real client on the same shared token keeps its own quota
                assert client.post(
                    "/assess-face-drift", json={"subject_count": 1}, headers={**auth, "X-Forwarded-For": "1.1.1.1"}
                ).status_code == 200

            # 503 for broken prod config must not reveal which secret is missing
            with _temp_env(MCP_AUTH_TOKEN=""):
                r_503 = client.post("/assess-face-drift", json={"subject_count": 1})
                assert r_503.status_code == 503 and "MCP_AUTH_TOKEN" not in r_503.text
    GLOBAL_RATE_LIMITER.reset()
    AUTH_FAILURE_LIMITER.reset()
    print("[PASS] Rate-limit keying (XFF spoofing, random tokens, shared-token per-IP buckets), auth-failure throttle, eviction")


def test_filesystem_security_and_uploads() -> None:
    GLOBAL_RATE_LIMITER.reset()
    with TestClient(app) as client:
        with _temp_env(ENVIRONMENT="development", API_AUTH_TOKEN="", RATE_LIMIT_RPM="120"):
            # Path traversal & unsafe extension tests on REST endpoints
            for bad_dl in ("..%2Fmain.py", "engine.py", ".env"):
                assert client.get(f"/download/{bad_dl}").status_code in (400, 403, 404)

            assert client.post("/validate-prepress", json={"filename": "../main.py"}).status_code in (400, 403)
            assert client.post("/validate-prepress", json={"filename": "C:\\Windows\\win.ini"}).status_code in (400, 403)
            assert client.post("/export-cdr-bridge", json={"blueprint_path": "../../templates.py", "dry_run": True}).status_code in (400, 403)
            assert client.post("/export-cdr-bridge", json={"blueprint_path": "../main.py", "dry_run": True}).status_code in (400, 403)
            assert client.post("/export-cdr-bridge", json={"blueprint_path": "main.py", "dry_run": True}).status_code in (400, 403, 404)

            # Arbitrary local path read blocked in REST /generate-design and /generate-vdp-batch
            r_local_bg = client.post(
                "/generate-design",
                json={"headline": "LOCAL ESCAPE", "bg_image_url": str(ROOT_DIR / "main.py")},
            )
            assert r_local_bg.status_code == 403

            r_local_csv = client.post(
                "/generate-vdp-batch",
                json={"base_request": {"headline": "{{name}}"}, "csv_path": str(ROOT_DIR / "requirements.txt")},
            )
            assert r_local_csv.status_code == 403

            # Safe Upload Asset (reject invalid image, accept valid PNG + UTF-8 CSV)
            r_bad_up = client.post(
                "/upload-asset",
                files={"file": ("bad.png", b"not-actually-a-png", "image/png")},
            )
            assert r_bad_up.status_code == 400

            r_ok_img = client.post(
                "/upload-asset",
                files={"file": ("bg.png", _make_png_bytes(), "image/png")},
            )
            assert r_ok_img.status_code == 200, r_ok_img.text
            img_ref = r_ok_img.json()["asset_ref"]
            assert img_ref.startswith("uploads/img_")

            # Use uploaded image cleanly inside /generate-design & inspect blueprint has no host path leak
            r_use = client.post(
                "/generate-design",
                json={
                    "template_name": "modern_offer_flyer",
                    "size": "A5",
                    "headline": "UPLOADED BG TEST",
                    "bg_image_url": img_ref,
                },
            )
            assert r_use.status_code == 200, r_use.text
            bp_name = r_use.json()["blueprint_filename"]
            bp_text = (OUTPUT_DIR / bp_name).read_text(encoding="utf-8")
            assert str(ROOT_DIR) not in bp_text, "Blueprint JSON leaked host repository path!"

            # Safe CSV Upload + VDP batch
            csv_bytes = "name,city\nAarav,Pune\nMeera,Satara\n".encode("utf-8")
            r_csv = client.post(
                "/upload-asset",
                files={"file": ("dealers.csv", csv_bytes, "text/csv")},
            )
            assert r_csv.status_code == 200, r_csv.text
            r_vdp = client.post(
                "/generate-vdp-batch",
                json={
                    "base_request": {
                        "template_name": "business_promo",
                        "size": "A5",
                        "headline": "{{name}}",
                        "subheadline": "{{city}}",
                    },
                    "csv_path": r_csv.json()["asset_ref"],
                },
            )
            assert r_vdp.status_code == 200 and r_vdp.json()["record_count"] == 2

    # ZipSlip test for safe_extract_zip
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        evil_zip = tmp_p / "evil.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zf.writestr("../../escaped.txt", "pwned")
        try:
            safe_extract_zip(evil_zip, tmp_p / "out")
            raise AssertionError("ZipSlip traversal was not blocked!")
        except SecurityViolationError:
            pass
    print("[PASS] Path traversal, arbitrary CSV/path blocking, blueprint leak scrub, safe uploads & ZipSlip guard")


def test_ssrf_protection() -> None:
    blocked_urls = [
        "file:///etc/passwd",
        "ftp://example.com/test.png",
        "http://127.0.0.1/admin.png",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal.png",
        "http://192.168.1.10/router.png",
        "http://[::1]/loopback.png",
        "http://[::ffff:127.0.0.1]/mapped.png",
        "http://100.100.100.200/latest/meta-data/",  # CGNAT shared space (Alibaba Cloud metadata)
        "http://100.64.0.1/cgnat.png",
        "http://198.18.0.1/benchmark.png",
        "http://192.0.2.10/test-net.png",
        "http://[64:ff9b::7f00:1]/nat64-loopback.png",
        "http://[2002:a00:1::]/6to4-private.png",
        "http://[fc00::1]/unique-local.png",
        "http://localhost:8000/secret.png",
        "http://metadata.google.internal/computeMetadata/v1/",
        "https://user:pass@example.com/a.png",
    ]
    for url in blocked_urls:
        try:
            validate_public_http_url(url)
            raise AssertionError(f"SSRF URL was NOT blocked: {url}")
        except SecurityViolationError:
            pass

    # Mock DNS resolution to private IP
    with patch("security.socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.16.0.9", 80))]):
        try:
            validate_public_http_url("https://rebind-test.example.com/a.png")
            raise AssertionError("Private DNS resolution was NOT blocked!")
        except SecurityViolationError:
            pass

    # Mock public DNS + malicious redirect to 169.254.169.254
    public_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    png_data = _make_png_bytes()

    def _redirect_handler(request: httpx.Request) -> httpx.Response:
        if "redirector.example.com" in str(request.url):
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, content=png_data, headers={"Content-Type": "image/png"})

    orig_client = httpx.Client
    with (
        patch("security.socket.getaddrinfo", return_value=public_dns),
        patch(
            "security.httpx.Client",
            side_effect=lambda **kw: orig_client(transport=httpx.MockTransport(_redirect_handler), **{k: v for k, v in kw.items() if k != "transport"}),
        ),
    ):
        try:
            safe_fetch_image_bytes("https://redirector.example.com/pic.png")
            raise AssertionError("Redirect to cloud metadata IP was NOT blocked!")
        except SecurityViolationError:
            pass

    # Mock public DNS + HTML non-image MIME rejection + oversized rejection + valid PNG fetch
    def _mime_and_ok_handler(request: httpx.Request) -> httpx.Response:
        if "html.example.com" in str(request.url):
            return httpx.Response(200, content=b"<html>not an image</html>", headers={"Content-Type": "text/html"})
        if "huge.example.com" in str(request.url):
            return httpx.Response(200, content=b"X" * 50000, headers={"Content-Type": "image/png"})
        return httpx.Response(200, content=png_data, headers={"Content-Type": "image/png"})

    with (
        patch("security.socket.getaddrinfo", return_value=public_dns),
        patch(
            "security.httpx.Client",
            side_effect=lambda **kw: orig_client(transport=httpx.MockTransport(_mime_and_ok_handler), **{k: v for k, v in kw.items() if k != "transport"}),
        ),
    ):
        try:
            safe_fetch_image_bytes("https://html.example.com/bad.png")
            raise AssertionError("HTML payload was NOT blocked!")
        except SecurityViolationError:
            pass

        try:
            safe_fetch_image_bytes("https://huge.example.com/huge.png", max_bytes=10000)
            raise AssertionError("Oversized payload was NOT blocked!")
        except PayloadTooLargeError:
            pass

        ok_bytes = safe_fetch_image_bytes("https://cdn.example.com/good.png")
        assert ok_bytes == png_data

    # DNS Rebinding & IP-Pinning + TLS SNI verification through real HTTPTransport -> _PinnedSyncBackend
    observed_connects: list[tuple[str, int]] = []
    observed_sni: list[str | None] = []
    observed_hosts: list[str] = []

    class _FakeStream(httpcore.NetworkStream):
        def __init__(self, body_payload: bytes) -> None:
            self._buf = body_payload
            self._pos = 0

        def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
            if self._pos >= len(self._buf):
                return b""
            chunk = self._buf[self._pos : self._pos + max_bytes]
            self._pos += len(chunk)
            return chunk

        def write(self, buffer: bytes, timeout: float | None = None) -> None:
            for line in buffer.splitlines():
                if line.lower().startswith(b"host:"):
                    observed_hosts.append(line.split(b":", 1)[1].strip().decode("ascii"))

        def close(self) -> None:
            return None

        def start_tls(self, ssl_context, server_hostname: str | None = None, timeout: float | None = None):
            observed_sni.append(server_hostname)
            return self

        def get_extra_info(self, info: str):
            return None

    def _make_raw_http_image(status_line: str, extra_headers: str, body: bytes) -> bytes:
        hdr = f"HTTP/1.1 {status_line}\r\n{extra_headers}Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        return hdr.encode("ascii") + body

    # Simulate DNS changing to 127.0.0.1 immediately AFTER initial validation!
    def _rebinding_getaddrinfo(host, port, *args, **kwargs):
        if host == "cdn1.example.com":
            # First lookup (validation) returns public IP; if anything queried DNS again later, return 127.0.0.1!
            if not observed_connects:
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
        if host == "cdn2.example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.35", port))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    def _pinned_super_connect_tcp(self, host: str, port: int, timeout=None, local_address=None, socket_options=None):
        observed_connects.append((host, port))
        if len(observed_connects) == 1:
            payload = _make_raw_http_image(
                "302 Found",
                "Location: https://cdn2.example.com/final.png\r\n",
                b"",
            )
        else:
            payload = _make_raw_http_image("200 OK", "Content-Type: image/png\r\n", png_data)
        return _FakeStream(payload)

    with (
        patch("security.socket.getaddrinfo", side_effect=_rebinding_getaddrinfo),
        patch("security.httpcore.SyncBackend.connect_tcp", _pinned_super_connect_tcp),
    ):
        pinned_res = safe_fetch_image_bytes("https://cdn1.example.com/start.png")
        assert pinned_res == png_data
        # Must have connected strictly to the pre-validated public IPs (never hostnames, never 127.0.0.1)
        assert observed_connects == [("93.184.216.34", 443), ("93.184.216.35", 443)], observed_connects
        # TLS SNI and HTTP Host headers must preserve original hostnames across both hops
        assert observed_sni == ["cdn1.example.com", "cdn2.example.com"], observed_sni
        assert observed_hosts == ["cdn1.example.com", "cdn2.example.com"], observed_hosts

    # Direct _PinnedSyncBackend rejection if ever invoked with unpinned host or private IP
    bad_backend = _PinnedSyncBackend({"evil.example.com": "127.0.0.1"})
    for bad_host in ("unpinned.example.com", "evil.example.com"):
        try:
            bad_backend.connect_tcp(bad_host, 443)
            raise AssertionError(f"_PinnedSyncBackend failed to block {bad_host}")
        except SecurityViolationError:
            pass

    print("[PASS] SSRF protection (metadata/private/IPv6/redirect/DNS-pinning + TLS SNI/MIME/size caps)")


def test_mcp_protocol_and_standard_sizes() -> None:
    GLOBAL_RATE_LIMITER.reset()
    with TestClient(app) as client:
        with _temp_env(
            ENVIRONMENT="production",
            API_AUTH_TOKEN="rest_tok_prod",
            MCP_AUTH_TOKEN="mcp_tok_prod",
            RATE_LIMIT_RPM="120",
        ):
            mcp_headers = {
                "Accept": "application/json, text/event-stream",
                "Authorization": "Bearer mcp_tok_prod",
            }
            # 1. initialize
            r_init = client.post(
                "/mcp",
                headers=mcp_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "security-test", "version": "1.0"},
                    },
                },
            )
            assert r_init.status_code == 200
            init_payload = _parse_mcp_sse_json(r_init.text)
            assert init_payload["result"]["serverInfo"]["name"] == "ai-print-ready-design-plugin"

            # 2. notifications/initialized
            r_notif = client.post(
                "/mcp",
                headers=mcp_headers,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )
            assert r_notif.status_code in (200, 202, 204)

            # 3. tools/list
            r_list = client.post(
                "/mcp",
                headers=mcp_headers,
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            assert r_list.status_code == 200
            tools = _parse_mcp_sse_json(r_list.text)["result"]["tools"]
            tool_names = {t["name"] for t in tools}
            expected_tools = {
                "list_print_templates",
                "generate_print_design",
                "validate_prepress",
                "assess_face_drift_risk",
                "generate_multi_size_campaign",
                "generate_vdp_batch",
                "export_to_coreldraw",
            }
            assert expected_tools.issubset(tool_names)

            # 4. tools/call -> generate_print_design + no local path exposure
            r_gen = client.post(
                "/mcp",
                headers=mcp_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "generate_print_design",
                        "arguments": {
                            "template_name": "modern_offer_flyer",
                            "size": "A5",
                            "headline": "MCP PROTOCOL TEST",
                            "contact_info": "+91 98765 00000",
                        },
                    },
                },
            )
            assert r_gen.status_code == 200
            gen_rpc = _parse_mcp_sse_json(r_gen.text)
            assert not gen_rpc["result"].get("isError"), gen_rpc
            gen_out = gen_rpc["result"].get("structuredContent") or json.loads(gen_rpc["result"]["content"][0]["text"])
            assert "pdf_local_path" not in gen_out and "zip_local_path" not in gen_out
            assert str(ROOT_DIR) not in json.dumps(gen_out)

            # 5. tools/call -> validate_prepress (valid + blocked traversal)
            r_qa = client.post(
                "/mcp",
                headers=mcp_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "validate_prepress",
                        "arguments": {"filename": gen_out["pdf_filename"], "expected_width_mm": 148.0, "expected_height_mm": 210.0},
                    },
                },
            )
            qa_rpc = _parse_mcp_sse_json(r_qa.text)
            qa_out = qa_rpc["result"].get("structuredContent") or json.loads(qa_rpc["result"]["content"][0]["text"])
            assert qa_out["passed"] is True

            r_qa_bad = client.post(
                "/mcp",
                headers=mcp_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "validate_prepress", "arguments": {"filename": "../../etc/passwd"}},
                },
            )
            assert _parse_mcp_sse_json(r_qa_bad.text)["result"].get("isError") is True

            # 6. tools/call -> export_to_coreldraw dry_run (no path leak)
            r_cdr = client.post(
                "/mcp",
                headers=mcp_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "export_to_coreldraw",
                        "arguments": {"blueprint_path": gen_out["blueprint_filename"], "dry_run": True},
                    },
                },
            )
            cdr_rpc = _parse_mcp_sse_json(r_cdr.text)
            cdr_out = cdr_rpc["result"].get("structuredContent") or json.loads(cdr_rpc["result"]["content"][0]["text"])
            assert cdr_out["status"] == "dry_run_ok"
            assert "blueprint_path" not in cdr_out and "dryrun_log_path" not in cdr_out

            # 7. Standard sizes matrix via REST API
            rest_hdr = {"Authorization": "Bearer rest_tok_prod"}
            size_matrix = [
                ("modern_offer_flyer", "A4", 210.0, 297.0, 3.0),
                ("modern_offer_flyer", "A5", 148.0, 210.0, 3.0),
                ("bilingual_back_grid", "Visiting Card", 92.0, 54.0, 3.0),
                ("wedding_patrika", "Lagna Patrika 5x7", 127.0, 177.8, 3.0),
                ("wedding_patrika", "Lagna Patrika 6x8", 152.4, 203.2, 3.0),
                ("tshirt_print_11x14", "11x14", 279.4, 355.6, 0.0),
                ("flex_banner", "8x4ft", 2438.4, 1219.2, 25.4),
            ]
            for tpl, sz, ew, eh, bld in size_matrix:
                rg = client.post(
                    "/generate-design",
                    headers=rest_hdr,
                    json={
                        "template_name": tpl,
                        "size": sz,
                        "bleed_mm": bld,
                        "headline": "PRINT MATRIX CHECK",
                        "contact_info": "+91 98220 11223",
                        "enable_vision_qa": False,
                    },
                )
                assert rg.status_code == 200, f"Size {sz} failed: {rg.text}"
                rv = client.post(
                    "/validate-prepress",
                    headers=rest_hdr,
                    json={
                        "filename": rg.json()["pdf_filename"],
                        "expected_bleed_mm": bld,
                        "expected_width_mm": ew,
                        "expected_height_mm": eh,
                    },
                )
                assert rv.status_code == 200 and rv.json()["passed"] is True, f"Prepress {sz} failed: {rv.text}"
    print("[PASS] Full MCP handshake + 7 tools + standard size matrix (A4/A5/Card/Patrika/11x14/Flex)")


if __name__ == "__main__":
    test_bearer_token_and_auth()
    test_rate_limit_and_payload_caps()
    test_rate_limit_keying_and_auth_throttle()
    test_filesystem_security_and_uploads()
    test_ssrf_protection()
    test_mcp_protocol_and_standard_sizes()
    print("=== ALL SECURITY & MCP VERIFICATION TESTS PASSED ===")
