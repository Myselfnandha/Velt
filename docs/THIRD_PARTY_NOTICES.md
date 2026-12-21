# Third-Party Notices

TPot.G incorporates open-source software components from the following ecosystems. Each component remains subject to its respective license terms.

## Rust (`rust_core` & `android/tg_core_rust`)
- **tokio** (MIT)
- **axum** / **hyper** / **tower** (MIT)
- **grammers-client**, **grammers-mtsender**, **grammers-session**, **grammers-tl-types** (MIT / Apache-2.0)
- **serde**, **serde_json**, **bytes**, **futures**, **base64**, **tracing** (MIT / Apache-2.0)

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

## External Optional Runtime Tools
- **VLC Media Player** (GPL-2.0-or-later) — invoked externally by user-configured desktop playback.
- **FFmpeg** (LGPL-2.1-or-later / GPL) — invoked externally as an optional system binary for media probing and thumbnail/subtitle helpers.
