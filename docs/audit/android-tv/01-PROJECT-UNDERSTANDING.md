# 01 — Project Understanding

**TPot.G** is a cross-platform Telegram media streaming client (Desktop/Web Python+React+Rust daemon, Android Phone, and Android TV). On Android TV, the app embeds its own **on-device Rust MTProto core (`libtg_core.so`)** exposing a loopback HTTP/1.1 proxy (`127.0.0.1:0`) secured by `X-Core-Token` and per-boot `streamToken`. No desktop Python backend is required for TV playback.
