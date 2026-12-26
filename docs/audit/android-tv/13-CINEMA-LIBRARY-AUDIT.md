# 13 — Cinema Library Audit

- 30/70 split dock (`Chats (N)`, search, category dropdown, supergroup topic selector) + 5-col date-grouped grid + hero detail overlay.
- Issues: duplicates `getDialogs(500)` outside `MainSessionViewModel` (`TV-ARCH-001`), decorative `···` card indicator (`TV-UI-006`/see `TV-UI-004`), hardcoded hero colors & external label (`TV-UI-003`).
- Note: Local search/sort works cleanly; server-side search and Tamil/multilingual fuzzy search are future opportunities.
