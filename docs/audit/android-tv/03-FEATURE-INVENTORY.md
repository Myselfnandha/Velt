# 03 — Feature Inventory

Complete structured matrix saved to [FEATURE-MATRIX.csv](FEATURE-MATRIX.csv).

- **Working:** Auth (QR/Phone/OTP/2FA), Cinema 30/70 dock+grid, Forum topic selector, Search/Sort, Hero overlay, libmpv & ExoPlayer playback, OTA update check/verify/install.
- **Partial/Broken:** `GateState.Error.message` hidden (`TV-UI-001`), stubbed Settings rows (`TV-UI-002`), TV external player hardcoded to VLC (`TV-XPLAT-002`), inconsistent completion thresholds (`TV-PLAY-002`).
- **Unreachable (TV 2-tab nav):** `TvDashboardScreen` (Sniffer) and `TvChatsScreen` (Messaging).
