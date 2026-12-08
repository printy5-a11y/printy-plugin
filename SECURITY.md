# Security Policy & Architecture (`SECURITY.md`)

## Implemented Security Controls

1. **Authentication (`config.py`, `security.py`, `main.py`)**
   - Protected REST endpoints (`/generate-design`, `/upload-asset`, `/download/{filename}`, `/validate-prepress`, `/assess-face-drift`, `/generate-multi-size`, `/generate-vdp-batch`, `/export-cdr-bridge`) validate `Authorization: Bearer <API_AUTH_TOKEN>` using constant-time `secrets.compare_digest`.
   - Remote Streamable HTTP MCP (`/mcp`) validates `Authorization: Bearer <MCP_AUTH_TOKEN>` (falling back to `API_AUTH_TOKEN` when `MCP_AUTH_TOKEN` is unset) and returns compliant HTTP `401 Unauthorized` + `WWW-Authenticate: Bearer` headers.
   - **Fail-Closed Production Default:** When `ENVIRONMENT=production` and tokens are unset (unless `ALLOW_UNAUTHENTICATED=true`), operational endpoints refuse access (`503`).
   - Health and discovery metadata routes (`/`, `/health`, `/templates`, `/openapi.json`, `/docs`) remain readable for platform health probes and schema discovery.

2. **Rate Limiting, Payload Caps & Headers**
   - Per-client sliding-window rate limiter (`RATE_LIMIT_RPM`, default `60` RPM) keyed by token digest or client IP.
   - Payload size enforcement on JSON (`MAX_JSON_BODY_BYTES`, default `2 MB`), uploads (`MAX_UPLOAD_BYTES`, default `15 MB`), and batch bounds (`MAX_CAMPAIGN_SIZES=12`, `MAX_VDP_RECORDS=100`).
   - HTTP security response headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store`).
   - Structured JSON logging (`JsonLogFormatter`) with `SecretRedactingFilter` scrubbing Bearer headers and secret environment variables.

3. **File System & Archive Isolation**
   - All REST and MCP file read/download operations validate filenames against `^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$` and resolve strictly within `output/` and `output/uploads/` (`Path.is_relative_to`), rejecting `..` traversal, foreign URI schemes (`file://`, `ftp://`, `data:`), and symlinks.
   - User-uploaded raster images (`.png`, `.jpg`, `.jpeg`, `.webp`, `.tiff`) and UTF-8 VDP `.csv` files are ingested via `POST /upload-asset`, validated before storage, and assigned UUID filenames.
   - Host filesystem paths are scrubbed from REST, MCP, and downloadable `*_blueprint.json` responses.

4. **SSRF Protection on Remote Images**
   - `safe_fetch_image_bytes()` permits strictly `http://` and `https://` URLs with no embedded credentials.
   - Resolves DNS before connecting and blocks loopback, private (`RFC 1918` / `fc00::/7`), link-local (`169.254.0.0/16` / `fe80::/10`), multicast, reserved, and cloud metadata endpoints (`169.254.169.254`, `metadata.google.internal`).
   - Disables automatic redirects and re-validates every redirect `Location` hop (`<= 3` hops).
   - Enforces streaming byte limits (`MAX_REMOTE_IMAGE_BYTES`, default `20 MB`), `Content-Type` allowlist (blocking SVG/HTML/text), and Pillow raster verification (`Image.verify()`).

## Reporting a Vulnerability
Do **not** open a public GitHub issue with exploit details. Contact the repository maintainer privately with steps to reproduce and affected endpoint details.
