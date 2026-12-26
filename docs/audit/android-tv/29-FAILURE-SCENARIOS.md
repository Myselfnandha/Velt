# 29 — Failure Scenarios Matrix

| Scenario | Current Behavior | Risk / Finding |
| :--- | :--- | :--- |
| Internet down / DC timeout | 12s express timeout + 5s `disconnect_from_dc` | Good; non-stream RPCs still lack timeout (`TV-STREAM-003`) |
| FloodWait on active slot | `wait_for_slot` sleeps on express lane | **P1** (`TV-STREAM-001`) |
| Dead `SenderPoolRunner` | Detected & skipped, never respawned | **P1** (`TV-STREAM-002`) |
| Broken HTTPS cert in libmpv | Silently accepted (`tls-verify=no`) | **P1** (`TV-SEC-001`) |
| Watchlist episode completed | Nested transaction rollback reverts watched flag | **P1** (`TV-DATA-001`) |
| Auth startup failure | Generic 'Connection Error' without details | **P1** (`TV-UI-001`) |
| App killed mid-upload | Staging temp file leaked in cacheDir | Low (`TV-MEM-001`) |
