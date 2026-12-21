# TPot.G Android Core API (`tg_core`)

Lightweight standalone Rust MTProto shared library (`libtg_core.so`) using `grammers` 0.11 (`grammers-client`, `grammers-session` with pure-Rust `FileSession`, `grammers-mtsender`, `grammers-tl-types`), `axum` 0.8, and `jni` 0.21.

---

## 1. JNI Interface (`com.tgpowersuite.app.core.RustCoreBridge`)

All JNI functions are exported from `libtg_core.so` (`arm64-v8a` / `aarch64-linux-android`):

| Kotlin External Method | JNI Symbol | Return | Description |
| --- | --- | --- | --- |
| `nativeStartServer(filesDir: String, cacheDir: String, cacheMaxMb: Int, authToken: String, sessionKeyHex: String)` | `Java_com_tgpowersuite_app_core_RustCoreBridge_nativeStartServer` | `Int` (`jint`) | Starts Tokio runtime + local HTTP server on `127.0.0.1:0`. Validates 64-char hex 256-bit `sessionKeyHex`, returns bound port (`> 0`), or `-1` on error. |
| `nativeStopServer()` | `Java_com_tgpowersuite_app_core_RustCoreBridge_nativeStopServer` | `Unit` (`void`) | Stops HTTP server, disconnects all MTProto sender pools, shuts down runtime. |
| `nativeSetCacheMaxMb(cacheMaxMb: Int)` | `Java_com_tgpowersuite_app_core_RustCoreBridge_nativeSetCacheMaxMb` | `Unit` (`void`) | Updates disk cache LRU cap (MB) and immediately evicts over-budget entries. |
| `nativeClearCache()` | `Java_com_tgpowersuite_app_core_RustCoreBridge_nativeClearCache` | `Long` (`jlong`) | Clears RAM ring cache and disk LRU cache (`chunks/` + `thumbs/`). Returns freed bytes. |
| `nativeGetLastError()` | `Java_com_tgpowersuite_app_core_RustCoreBridge_nativeGetLastError` | `String` (`jstring`) | Returns last JNI startup/runtime error message (empty string if none). |

---

## 2. Authentication & Security

- **API Endpoints (`/v1/*`)**: Every `/v1/*` route requires header `X-Core-Token: <authToken>`, verified in constant time via `subtle::ConstantTimeEq`. Missing/invalid token returns `401 Unauthorized`.
- **Stream Endpoints (`/stream/{streamToken}/...`)**: External players (`VLC`, `MX Player`) cannot send custom headers, so `/stream/...` validates the per-boot 48-hex-char `streamToken` embedded in the path using constant-time compare (`403 Forbidden` on mismatch).
- **Zero Hardcoded Telegram Credentials**: No `api_id` or `api_hash` is compiled into Rust. Kotlin must send `POST /v1/config/api` on startup before `restore` or `auth/*`.
- **Session Persistence (Encrypted at Rest)**: Pure-Rust AES-256-GCM encrypted snapshots in `<filesDir>/sessions/slot_{0..3}.json` (`0600` permissions on Unix, atomic `.tmp.<seq>` + `rename` writes).
  - **Key**: 256-bit (`32`-byte) key generated and persisted in Android Keystore-backed `EncryptedSharedPreferences`, passed as 64 hex chars via `nativeStartServer(..., sessionKeyHex)` and zeroized from native memory on drop.
  - **Envelope Format**: `4`-byte magic `"TGS1"` + `12`-byte random nonce (`getrandom::fill`) + AES-256-GCM ciphertext and `16`-byte authentication tag (AAD = `"tg-core-session-v1"`).
  - **Legacy Migration & Fail-Closed**: Existing unencrypted JSON files starting with `{` are parsed and atomically re-encrypted to `TGS1` on open. Corrupted, truncated, or wrong-key `TGS1` files fail closed (`FileSessionError::Io` / `500 SESSION_READ_ERROR` on restore) instead of falling back to an empty session.

### Standard Error Response (`/v1/*`)

```json
{
  "error": "ERROR_CODE",
  "message": "Human-readable details"
}
```

---

## 3. HTTP Endpoints (`http://127.0.0.1:<port>`)

### `GET /v1/health`

Response `200 OK`:
```json
{
  "status": "ok",
  "port": 43210,
  "active_accounts": 1,
  "ram_cache_bytes": 4194304,
  "disk_cache_bytes": 12582912,
  "disk_cache_max_mb": 512,
  "throughput_mbs": 14.25,
  "api_configured": true
}
```

### `POST /v1/config/api`

Request:
```json
{
  "api_id": 123456,
  "api_hash": "0123456789abcdef0123456789abcdef"
}
```
Response `200 OK`:
```json
{
  "success": true,
  "api_id": 123456
}
```

### `GET /v1/accounts`

Returns all 4 slots (`0` = Primary, `1..3` = Turbo Secondary):
```json
{
  "accounts": [
    {
      "slot": 0,
      "connected": true,
      "authorized": true,
      "user_id": 123456789,
      "name": "Alice Doe",
      "username": "alicedoe",
      "phone": "15550101234",
      "is_premium": true,
      "has_saved_session": true
    },
    {
      "slot": 1,
      "connected": false,
      "authorized": false,
      "user_id": null,
      "name": null,
      "username": null,
      "phone": null,
      "is_premium": false,
      "has_saved_session": false
    }
  ]
}
```

### `POST /v1/accounts/restore`

Reconnects a previously saved session (`<filesDir>/sessions/slot_<slot>.json`).

Request:
```json
{
  "slot": 0
}
```
Response `200 OK`:
```json
{
  "success": true,
  "slot": 0,
  "authorized": true,
  "user_id": 123456789,
  "name": "Alice Doe",
  "username": "alicedoe",
  "phone": "15550101234",
  "is_premium": true
}
```
Errors: `404 NO_SAVED_SESSION`, `401 SESSION_UNAUTHORIZED`, `401 SESSION_EMPTY`, `400 API_NOT_CONFIGURED`, `500 SESSION_READ_ERROR`.

### `POST /v1/auth/send-code`

Request:
```json
{
  "slot": 0,
  "phone": "+15550101234"
}
```
Response `200 OK`:
```json
{
  "login_token_id": "a1b2c3d4e5f6..."
}
```

### `POST /v1/auth/sign-in`

Request:
```json
{
  "slot": 0,
  "phone": "+15550101234",
  "code": "12345",
  "login_token_id": "a1b2c3d4e5f6..."
}
```
Response `200 OK` (authorized):
```json
{
  "status": "authorized",
  "user_id": 123456789,
  "name": "Alice Doe",
  "username": "alicedoe",
  "phone": "15550101234",
  "is_premium": true
}
```
Response `200 OK` (2FA required):
```json
{
  "status": "password_required",
  "hint": "My password hint"
}
```
(`hint` may be `null`). Errors: `400 INVALID_CODE`, `400 SIGN_UP_REQUIRED`.

### `POST /v1/auth/2fa`

Request:
```json
{
  "slot": 0,
  "password": "my-2fa-password",
  "login_token_id": "a1b2c3d4e5f6..."
}
```
Response `200 OK`:
```json
{
  "status": "authorized",
  "user_id": 123456789,
  "name": "Alice Doe",
  "username": "alicedoe",
  "phone": "15550101234",
  "is_premium": true
}
```
Errors: `400 INVALID_PASSWORD`.

### `POST /v1/auth/logout`

Request:
```json
{
  "slot": 0
}
```
Response `200 OK`:
```json
{
  "success": true
}
```

### `GET /v1/dialogs?limit=100&query=...`

Query parameters:
- `limit` (optional, default `100`, clamped `1..500`)
- `query` (optional, case-insensitive substring match against title or username)

Response `200 OK`:
```json
{
  "dialogs": [
    {
      "chat_id": -1001234567890,
      "title": "Movie Releases",
      "username": "moviereleases",
      "kind": "channel",
      "unread_count": 3
    }
  ]
}
```
`kind` is one of `"user"`, `"group"`, `"channel"`.

### `GET /v1/chats/{chatId}/messages?limit=40&offset_id=0&filter=all|video|media&q=...`

Query parameters:
- `limit` (optional, default `40`, clamped `1..100`)
- `offset_id` (optional, default `0`)
- `filter` (optional: `all` | `video` | `media`, default `all`)
- `q` (optional search string)

Response `200 OK`:
```json
{
  "messages": [
    {
      "message_id": 4521,
      "chat_id": -1001234567890,
      "date": 1733200000,
      "sender_name": "Movie Releases",
      "text": "Sample Movie 1080p",
      "links": ["https://example.com"],
      "media": {
        "kind": "video",
        "filename": "Sample.Movie.1080p.mkv",
        "mime_type": "video/x-matroska",
        "size_bytes": 2147483648,
        "duration_secs": 5420.5,
        "width": 1920,
        "height": 1080,
        "dc_id": 5,
        "doc_id": 5490123456789,
        "access_hash": 9876543210123,
        "file_ref_b64": "AQAA...",
        "has_thumb": true
      }
    }
  ]
}
```
(`media` is omitted when the message has no media; `filename`, `duration_secs`, `width`, `height` inside `media` are nullable).

### `POST /v1/chats/{chatId}/send`

Request:
```json
{
  "text": "Hello from Android",
  "reply_to": 4521
}
```
(`reply_to` is optional).

Response `200 OK`:
```json
{
  "success": true,
  "message_id": 4522
}
```

### `GET /v1/thumb/{chatId}/{messageId}`

Response `200 OK`: `Content-Type: image/jpeg`, raw JPEG bytes (cached in `<cacheDir>/thumbs/`).
Response `404 Not Found` if message or thumbnail is missing.

### `POST /v1/stream/url`

Request:
```json
{
  "chat_id": -1001234567890,
  "message_id": 4521,
  "filename": "Sample.Movie.1080p.mkv"
}
```
(`filename` is optional; falls back to Telegram document filename).

Response `200 OK`:
```json
{
  "url": "http://127.0.0.1:43210/stream/<streamToken>/-1001234567890/4521/Sample.Movie.1080p.mkv",
  "size_bytes": 2147483648,
  "mime_type": "video/x-matroska"
}
```

### `GET` & `HEAD /stream/{streamToken}/{chatId}/{messageId}/{filename}`

HTTP/1.1 RFC 9110 Byte-Range media proxy backed by:
- Multi-Account Turbo Pool (`slots 0..3`, round-robin + automatic primary fallback if secondary lacks access)
- `AntiBanPacer` (AIMD rate pacing + `FLOOD_WAIT` cooldowns)
- 32 MB RAM LRU Ring Cache + configurable LRU Disk Cache (`512 MB` default)
- Automatic `FILE_REFERENCE_EXPIRED` refresh
- Headers: `Accept-Ranges: bytes`, `Content-Type`, `Content-Length`, and `Content-Range: bytes <start>-<end>/<total>` on `206 Partial Content` (or `bytes */<total>` on `416 Range Not Satisfiable`).

### `POST /v1/upload/start`

Request:
```json
{
  "chat_id": -1001234567890,
  "file_path": "/data/user/0/com.tgpowersuite.app/cache/upload_tmp.mp4",
  "filename": "clip.mp4",
  "mime_type": "video/mp4",
  "caption": "Uploaded via TPot.G"
}
```
(`filename`, `mime_type`, `caption` are optional).

Response `200 OK`:
```json
{
  "task_id": "9f8e7d6c5b4a..."
}
```

### `GET /v1/tasks` & `GET /v1/tasks/{taskId}`

`GET /v1/tasks` response:
```json
{
  "tasks": [
    {
      "task_id": "9f8e7d6c5b4a...",
      "kind": "upload",
      "status": "running",
      "progress_bytes": 15728640,
      "total_bytes": 52428800,
      "speed_bps": 6291456
    }
  ]
}
```
`status` values: `"queued"`, `"running"`, `"completed"`, `"failed"` (with optional `"error"` string when failed).
`GET /v1/tasks/{taskId}` returns a single task object (or `404`).

### `POST /v1/cache/config`

Request:
```json
{
  "max_mb": 512
}
```
Response `200 OK`:
```json
{
  "success": true,
  "disk_cache_max_mb": 512,
  "disk_cache_bytes": 12582912
}
```

### `POST /v1/cache/clear`

Response `200 OK`:
```json
{
  "freed_bytes": 16777216
}
```
