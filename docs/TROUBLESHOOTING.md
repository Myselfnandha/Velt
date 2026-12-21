# Troubleshooting

## First Launch & Telegram Connection

- **Telegram login modal doesn't appear or fails**:
  - Verify `TG_API_ID` and `TG_API_HASH` are set in `.env`.
  - Check `backend/data/tg_power_suite.log` for MTProto connection errors.

## Streaming & VLC Playback

- **Rust Core unreachable**:
  - Ensure `tg-rust-core` binary is built (`cd rust_core && cargo build --release`) or installed in PATH.
  - Verify port `8099` is free on `127.0.0.1`.
- **VLC fails to open stream on LAN**:
  - Ensure `HOST=0.0.0.0` is set in `.env` if streaming to another device on the network.
  - Regenerate the playback link if the scoped grant expired.
- **VLC playback stalls or freezes**:
  - Mark the active playback session when a freeze occurs and inspect the captured diagnostic timeline:
    ```bash
    ./scripts/vlc-diag mark
    ./scripts/vlc-diag latest
    ```

## Headless Service Control

- Manage the background server without launching a GUI or browser via `./scripts/launch_headless.sh`:
  ```bash
  ./scripts/launch_headless.sh status   # Check running PID and /api/system/health
  ./scripts/launch_headless.sh stop     # Stop running background server and tray
  ./scripts/launch_headless.sh restart  # Restart background server
  ```
  Additional subcommands: `start`, `toggle`, and `open`.

## LAN Pairing

- **6-digit pairing code rejected**:
  - Pairing codes expire after 5 minutes and are single-use. Generate a fresh code in **Settings -> LAN Device Pairing** on the host machine.
  - After 5 failed attempts, pairing is temporarily rate-limited for 60 seconds.

## macOS Gatekeeper Warning

- Unsigned `.app`/`.dmg` builds can be opened via **Right-click -> Open** or:
  ```bash
  xattr -dr com.apple.quarantine /Applications/tpot.g.app
  ```
