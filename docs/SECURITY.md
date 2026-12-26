# Security Policy

## Local-First Security Architecture

TPot.G is designed as a single-user, local-first desktop and LAN media application:

1. **Loopback Binding by Default**:
   - The Python backend binds to `127.0.0.1:8088` and the Rust streaming core binds to `127.0.0.1:8099` by default.
   - Remote or proxied requests (including requests with `X-Forwarded-For`, `CF-Connecting-IP`, or `Forwarded` headers) are never treated as loopback.
   - **`ALLOWED_HOSTS`**: Empty by default (permits only `127.0.0.1`, `localhost`, `::1`). Set comma-separated LAN IPs or Tailscale hostnames (e.g. `ALLOWED_HOSTS=192.0.2.10,tpotg.tailnet.ts.net`) only when accessing behind a trusted proxy or LAN.

2. **Zero-Configuration Installation-Scoped Secrets**:
   - On first startup, TPot.G generates 256-bit random installation-scoped secrets in `backend/data/.app_auth_token` and `backend/data/.rust_core_token` with `0600` permissions.
   - Direct loopback browser requests automatically receive an `HttpOnly; SameSite=Lax` cookie (`tg_api_token`).
   - Python-to-Rust requests require `Authorization: Bearer <TG_RUST_CORE_AUTH_TOKEN>`.

3. **CSRF & Origin Protection**:
   - All state-mutating HTTP requests (`POST`, `PUT`, `DELETE`, `PATCH`) enforce `Sec-Fetch-Site` and `Origin` validation.

4. **Scoped, Expiring & Revocable Playback Grants**:
   - External players (such as VLC or mobile players via QR) receive short-lived capability tokens (`?grant=...`) scoped to a specific chat/message media item rather than the installation master token.
   - Revoked grants are persisted durably across restarts.

5. **Opt-In LAN Pairing**:
   - When `HOST=0.0.0.0` is explicitly configured for LAN usage, remote LAN devices cannot access the API or media anonymously.
   - LAN browsers must pair using a short-lived, one-time 6-digit pairing code generated from the local host UI (rate-limited against brute force).

6. **Session Safety, Indexing Scope & Test Isolation**:
   - **Single-instance session lock (`flock`)**: `backend/run.py` acquires an exclusive non-blocking `fcntl.flock` lock before importing or opening Telethon sessions to prevent concurrent clients from causing `database is locked` or `AUTH_KEY_DUPLICATED` revocations.
   - **Privacy-by-default media indexing**: Bots and private DMs (other than Saved Messages) are marked `excluded=1` by default so private conversations are not indexed or exposed in library listings unless explicitly enabled.
   - **Test-isolation fail-fast guards**: `backend/tests/conftest.py` aborts pytest immediately if `DATABASE_URL`, `SESSION_DIR`, `DATA_DIR`, `TG_DATA_DIR`, `RUST_CORE_DATA_DIR`, `TG_RUST_CORE_PORT`, `RUST_CORE_PORT`, `TG_RUST_CORE_URL`, or `TG_RUST_CORE_AUTH_TOKEN` target live `backend/data`, `backend/sessions`, or port `8099`.

7. **Android Core Encryption & Loopback Auth (`android/tg_core_rust`)**:
   - **API authentication (`X-Core-Token`)**: Every `/v1/*` request to the embedded loopback HTTP server (`127.0.0.1:0`) requires the per-boot `X-Core-Token` header verified in constant time via `subtle::ConstantTimeEq`.
   - **Loopback `streamToken` capability URLs**: External players (e.g., VLC, MX Player) cannot attach custom headers, so `/stream/{streamToken}/{chatId}/{messageId}/{filename}` validates a per-boot 48-hex-char `streamToken` embedded in the path using constant-time comparison (`403 Forbidden` on mismatch).
   - **Encrypted session snapshots (`TGS1`)**: MTProto sessions in `<filesDir>/sessions/slot_{0..3}.json` (`0600` permissions, atomic write + rename) are encrypted at rest with AES-256-GCM using a 256-bit key stored in Android Keystore-backed `EncryptedSharedPreferences`. Each envelope uses a `4`-byte `"TGS1"` magic header + `12`-byte random nonce (`getrandom`) + ciphertext and `16`-byte authentication tag (AAD: `"tg-core-session-v1"`). Corrupted, truncated, or wrong-key `TGS1` files fail closed instead of falling back to an empty session.

## Reporting a Vulnerability

If you discover a security issue, please report it privately via GitHub Security Advisories or contact the repository maintainer before public disclosure. Do not include Telegram session files, `.env` files, or personal chat IDs in public issues.
