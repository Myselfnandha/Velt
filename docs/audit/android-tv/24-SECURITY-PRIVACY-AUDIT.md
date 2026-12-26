# 24 — Security & Privacy Audit

Strong foundations: `TGS1` AES-256-GCM sessions, `EncryptedSharedPreferences`, SHA-256 + signing-cert verified OTA updates, zero sensitive logging in Rust, loopback-only bind.

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-SEC-001` | **P1** | libmpv disables TLS certificate verification globally | `android/app/src/main/java/com/tgpowersuite/app/tv/player/LibMpvEngine.kt:112` | S |
| `TV-SEC-002` | **P1** | Prefix-based loopback check can leak X-Core-Token to lookalike hosts | `android/app/src/main/java/com/tgpowersuite/app/tv/player/MpvPlayerModels.kt:95-105` | S |
| `TV-SEC-003` | **P1** | network_security_config globally permits cleartext HTTP | `android/app/src/main/res/xml/network_security_config.xml:9 (vs AndroidManifest.xml:44)` | S |
| `TV-SEC-004` | **P2** | ExternalPlayerLauncher passes X-Core-Token in ACTION_VIEW chooser extras | `android/app/src/main/java/com/tgpowersuite/app/service/ExternalPlayerLauncher.kt:148-153, 201` | S |
| `TV-SEC-005` | **P2** | Scheme-less LAN backend URLs default to cleartext http:// | `android/app/src/main/java/com/tgpowersuite/app/data/CredentialStore.kt:384 (CoreApiClient.kt:726)` | S |
| `TV-SEC-006` | **P2** | ExoPlayer allows cross-protocol HTTPS->HTTP redirects | `android/app/src/main/java/com/tgpowersuite/app/tv/player/ExoPlayerEngine.kt:106 (TvPlayerScreen.kt:271)` | XS |
| `TV-SEC-007` | **P2** | random_hex_id falls back to predictable SystemTime on RNG failure | `android/tg_core_rust/src/upload.rs:514-527 (server.rs:154)` | XS |
| `TV-SEC-008` | **P3** | Unbounded plaintext mpv_nova_resume_prefs + arbitrary regex in worker | `android/app/src/main/java/com/tgpowersuite/app/tv/player/MpvNovaPlayerActivity.kt:MpvNova:94,692-724; Worker:213` | S |
