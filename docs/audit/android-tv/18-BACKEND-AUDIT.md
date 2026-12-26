# 18 — Backend Audit

Android TV operates **standalone on-device** via `libtg_core.so` (24 `/v1/*` routes + `/stream/{streamToken}/...`). Desktop `backend/` (`187` Python files) is only used for optional LAN sync; desktop streaming fixes were applied separately in commit `363490f`.
