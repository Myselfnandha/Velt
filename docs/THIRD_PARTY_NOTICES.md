# Third-Party Notices

TPot.G incorporates open-source software components from the following ecosystems. Each component remains subject to its respective license terms.

## Rust (`rust_core` & `android/tg_core_rust`)
- **tokio** (MIT)
- **axum** / **hyper** / **tower** (MIT)
- **grammers-client**, **grammers-mtsender**, **grammers-session**, **grammers-tl-types** (MIT / Apache-2.0)
- **serde**, **serde_json**, **bytes**, **futures**, **base64**, **tracing** (MIT / Apache-2.0)
- **aes-gcm** (`0.10`, MIT / Apache-2.0) — AES-256-GCM session encryption at rest in `android/tg_core_rust`
- **subtle** (`2.5`, BSD-3-Clause) — constant-time token comparison
- **jni** (`0.21`, MIT / Apache-2.0) — Android JNI bindings
- **getrandom** (`0.4`, MIT / Apache-2.0) — OS CSPRNG for session nonces and tokens
- **percent-encoding** (`2.3`, MIT / Apache-2.0) — URL path encoding for stream URLs
- **md5** (`0.8`, Apache-2.0 / MIT) — digest helpers in `android/tg_core_rust`

## Python (`backend`)
- **FastAPI**, **Starlette**, **Pydantic**, **httpx** (MIT / BSD-3-Clause)
- **Uvicorn** (BSD-3-Clause)
- **Telethon** (MIT)
- **SQLAlchemy**, **Alembic**, **aiosqlite** (MIT)
- **python-socketio**, **python-engineio** (MIT)

## Frontend (`frontend`)
- **React**, **React DOM** (MIT)
- **Vite**, **TypeScript**, **Tailwind CSS** (MIT / Apache-2.0)
- **Lucide Icons**, **Radix UI**, **ReUI** components (MIT / ISC)

## Android (`android`)
- **AndroidX**, **Material Components**, **Kotlin Coroutines** (Apache-2.0)
- **Jetpack Compose** (`androidx.compose:compose-bom:2025.02.00`, `activity-compose:1.10.1`, Material 3, Material Icons Extended) (Apache-2.0)
- **androidx.media3** (`1.5.1`: `media3-exoplayer`, `media3-ui`, `media3-session`, `media3-datasource-okhttp`) (Apache-2.0)
- **com.google.zxing:core** (`3.5.3`) (Apache-2.0)
- **dev.jdtech.mpv:libmpv** (`0.5.1`) — packaged native libmpv/FFmpeg video playback library. Note: verify LGPL/GPL compliance requirements for the exact shipped `libmpv` binary build before redistributing.

## External Optional Runtime Tools
- **VLC Media Player** (GPL-2.0-or-later) — invoked externally by user-configured desktop playback.
- **FFmpeg** (LGPL-2.1-or-later / GPL) — invoked externally as an optional system binary for media probing and thumbnail/subtitle helpers.
