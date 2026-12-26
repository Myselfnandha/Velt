# 26 — Dependency Audit

Structured inventory saved to [DEPENDENCY-INVENTORY.json](DEPENDENCY-INVENTORY.json).

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-DEP-001` | **P1** | libmpv bundled without license/copyleft documentation | `android/app/build.gradle.kts:173 (docs/THIRD_PARTY_NOTICES.md)` | S |
| `TV-DEP-002` | **P2** | Uses deprecated alpha androidx.security:security-crypto:1.1.0-alpha06 | `android/app/build.gradle.kts:156 (CredentialStore.kt:5-6)` | M |
