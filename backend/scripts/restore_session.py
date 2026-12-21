#!/usr/bin/env python3
"""
Restore old SQLite Telethon sessions into StringSession format.
Run once: python3 backend/scripts/restore_session.py
This extracts the auth_key from your old .session files and prints
TG_SESSION_STRING / TG_SESSION_STRING_2 values to add to your .env.
"""
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from telethon.sessions import SQLiteSession, StringSession

SESSIONS_DIR = BACKEND_DIR / "sessions"


def extract(name: str):
    f = SESSIONS_DIR / f"{name}.session"
    if not f.exists():
        print(f"❌ {name}: no session file found at {f}")
        return None
    try:
        sess = SQLiteSession(str(f))
        key = getattr(sess, "auth_key", None)
        print(f"{name}: size={f.stat().st_size}B, auth_key={bool(key)}, dc_id={sess.dc_id}")
        if key:
            s = StringSession.save(sess)
            print(f"  StringSession: {s}")
            print(f"  → export TG_SESSION_STRING={s}   (if primary)")
            print(f"  → export TG_SESSION_STRING_2={s}   (if secondary)")
            return s
        else:
            print("  ⚠️  No auth_key — session is not logged in")
            return None
    except Exception as e:
        print(f"{name}: ERROR {e}")
        return None


if __name__ == "__main__":
    print("=== Restoring Primary Session ===")
    extract("tg_suite_user_session")
    print()
    print("=== Restoring Secondary Session ===")
    extract("tg_suite_secondary_session")
    print()
    print("Done. Add the exported values to your .env file and restart.")
