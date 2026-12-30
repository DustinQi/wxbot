from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

APPLE_EVENTS_SERVICE = "kTCCServiceAppleEvents"
SYSTEM_EVENTS_BUNDLE_ID = "com.apple.systemevents"
AUTH_ALLOWED = 2


def _default_tcc_db() -> Path:
    return (
        Path.home()
        / "Library"
        / "Application Support"
        / "com.apple.TCC"
        / "TCC.db"
    )


def system_events_authorized(
    db_path: str | Path | None = None,
    *,
    executable: str | None = None,
) -> bool | None:
    """Check whether this Python may control System Events without a prompt.

    Reads the user's TCC database read-only; never triggers a permission
    dialog.  Returns None when the database cannot be read (unknown).
    """
    db = Path(db_path) if db_path is not None else _default_tcc_db()
    exe = executable or sys.executable
    candidates = sorted({exe, os.path.realpath(exe)})
    placeholders = ",".join("?" for _ in candidates)
    try:
        connection = sqlite3.connect(
            f"file:{db}?mode=ro", uri=True, timeout=2
        )
        try:
            rows = connection.execute(
                "SELECT auth_value FROM access "
                "WHERE service = ? AND indirect_object_identifier = ? "
                f"AND client IN ({placeholders})",
                (APPLE_EVENTS_SERVICE, SYSTEM_EVENTS_BUNDLE_ID, *candidates),
            ).fetchall()
        finally:
            connection.close()
    except Exception:
        return None
    if not rows:
        return False
    return any(int(row[0]) == AUTH_ALLOWED for row in rows)
