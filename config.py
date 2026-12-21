"""Environment-aware configuration and secret-redacting structured logging for Printy Plugin."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
FONTS_DIR = BASE_DIR / "fonts"
ASSETS_DIR = BASE_DIR / "assets"
PATRIKA_ASSETS_DIR = ASSETS_DIR / "patrika"
OUTPUT_DIR = BASE_DIR / "output"
UPLOADS_DIR = OUTPUT_DIR / "uploads"

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int, minimum: int = 1) -> int:
    if not value:
        return default
    try:
        return max(minimum, int(value.strip()))
    except ValueError:
        return default


def _parse_float(value: str | None, default: float, minimum: float = 0.0) -> float:
    if not value:
        return default
    try:
        return max(minimum, float(value.strip()))
    except ValueError:
        return default


def _parse_origins(raw: str | None, environment: str, public_base_url: str) -> list[str]:
    if raw is not None and raw.strip():
        return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]
    if environment == "production":
        return [public_base_url] if public_base_url else []
    return ["*"]


@dataclass(frozen=True)
class AppConfig:
    """Immutable runtime settings loaded dynamically from environment variables."""

    environment: str
    is_production: bool
    public_base_url: str
    api_auth_token: str
    mcp_auth_token: str
    allow_unauthenticated: bool
    config_error: str | None
    cors_allowed_origins: list[str]
    rate_limit_rpm: int
    auth_failure_limit_rpm: int
    trusted_proxy_hops: int
    max_json_body_bytes: int
    max_upload_bytes: int
    max_remote_image_bytes: int
    remote_fetch_timeout_s: float
    output_retention_hours: float
    max_campaign_sizes: int
    max_vdp_records: int
    log_level: str


def get_config() -> AppConfig:
    """Load current runtime settings from environment variables (supports live test overrides)."""
    raw_env = os.getenv("ENVIRONMENT", os.getenv("APP_ENV", "development")).strip().lower()
    environment = "production" if raw_env in {"prod", "production"} else "development"
    public_base_url = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    api_token = os.getenv("API_AUTH_TOKEN", "").strip()
    raw_mcp_token = os.getenv("MCP_AUTH_TOKEN", "").strip()
    mcp_token = raw_mcp_token if environment == "production" else (raw_mcp_token or api_token)

    raw_allow_unauth = _parse_bool(os.getenv("ALLOW_UNAUTHENTICATED"), default=False)
    config_error: str | None = None
    if environment == "production":
        allow_unauth = False
        if raw_allow_unauth:
            config_error = "ALLOW_UNAUTHENTICATED=true is rejected when ENVIRONMENT=production."
        elif not api_token and not mcp_token:
            config_error = "API_AUTH_TOKEN and MCP_AUTH_TOKEN are required when ENVIRONMENT=production."
        elif not api_token:
            config_error = "API_AUTH_TOKEN is required when ENVIRONMENT=production."
        elif not mcp_token:
            config_error = "MCP_AUTH_TOKEN is required when ENVIRONMENT=production."
    else:
        allow_unauth = _parse_bool(os.getenv("ALLOW_UNAUTHENTICATED"), default=True)

    cors_origins = _parse_origins(os.getenv("CORS_ALLOWED_ORIGINS"), environment, public_base_url)

    return AppConfig(
        environment=environment,
        is_production=(environment == "production"),
        public_base_url=public_base_url,
        api_auth_token=api_token,
        mcp_auth_token=mcp_token,
        allow_unauthenticated=allow_unauth,
        config_error=config_error,
        cors_allowed_origins=cors_origins,
        rate_limit_rpm=_parse_int(os.getenv("RATE_LIMIT_RPM"), default=60, minimum=1),
        auth_failure_limit_rpm=_parse_int(os.getenv("AUTH_FAILURE_LIMIT_RPM"), default=10, minimum=1),
        # Number of trusted reverse proxies that append to X-Forwarded-For (Render = 1). 0 = ignore the header.
        trusted_proxy_hops=_parse_int(
            os.getenv("TRUSTED_PROXY_HOPS"), default=(1 if environment == "production" else 0), minimum=0
        ),
        max_json_body_bytes=_parse_int(os.getenv("MAX_JSON_BODY_BYTES"), default=2 * 1024 * 1024, minimum=1024),
        max_upload_bytes=_parse_int(os.getenv("MAX_UPLOAD_BYTES"), default=15 * 1024 * 1024, minimum=4096),
        max_remote_image_bytes=_parse_int(
            os.getenv("MAX_REMOTE_IMAGE_BYTES"), default=20 * 1024 * 1024, minimum=10240
        ),
        remote_fetch_timeout_s=_parse_float(os.getenv("REMOTE_FETCH_TIMEOUT_S"), default=20.0, minimum=1.0),
        output_retention_hours=_parse_float(os.getenv("OUTPUT_RETENTION_HOURS"), default=24.0, minimum=0.0),
        max_campaign_sizes=_parse_int(os.getenv("MAX_CAMPAIGN_SIZES"), default=12, minimum=1),
        max_vdp_records=_parse_int(os.getenv("MAX_VDP_RECORDS"), default=100, minimum=1),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


def validate_runtime_security(cfg: AppConfig | None = None) -> AppConfig:
    """Validate mandatory production authentication config and raise RuntimeError on unsafe settings."""
    resolved = cfg if cfg is not None else get_config()
    if resolved.is_production and resolved.config_error:
        raise RuntimeError(f"Production security configuration error: {resolved.config_error}")
    return resolved


class SecretRedactingFilter(logging.Filter):
    """Scrub Bearer tokens and configured API secrets before logs are emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        scrubbed = _BEARER_RE.sub(r"\1[REDACTED]", msg)
        for env_key in ("API_AUTH_TOKEN", "MCP_AUTH_TOKEN", "GEMINI_API_KEY"):
            secret = os.getenv(env_key, "").strip()
            if secret and len(secret) >= 6 and secret in scrubbed:
                scrubbed = scrubbed.replace(secret, "[REDACTED]")
        record.msg = scrubbed
        record.args = ()
        return True


class JsonLogFormatter(logging.Formatter):
    """Emit structured single-line JSON logs safe for cloud log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    """Configure root logger once with secret redaction and structured formatting."""
    cfg = get_config()
    root = logging.getLogger()
    root.setLevel(getattr(logging, cfg.log_level, logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        handler.addFilter(SecretRedactingFilter())
        root.addHandler(handler)
    else:
        for handler in root.handlers:
            if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
                handler.addFilter(SecretRedactingFilter())
