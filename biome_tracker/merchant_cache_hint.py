"""Optional, passive merchant wake-up signal; never an arrival event."""

from contextlib import closing
import os
import sqlite3
import time
from pathlib import Path

# Public resource identifiers for the three merchant animations.
_KEYS = tuple(map(bytes.fromhex, (
    "3322c570efc137a477a1e2f04bb39fe7",
    "1fc3405b9963491cf03fd7b5f89b801b",
    "25f70ebc3654f26af69047a7d941c859",
)))


def _observe(path):
    try:
        # Read committed checkpoints only. Immutable mode ignores the WAL
        # and cannot create SQLite sidecars; discard a moving checkpoint.
        def stable():
            if path.with_name(path.name + "-journal").exists():
                return None
            st = path.stat()
            return st.st_ino, st.st_size, st.st_mtime_ns

        before = stable()
        if not before or path.is_symlink() or not path.is_file():
            return None
        deadline = time.monotonic() + .10
        with closing(sqlite3.connect(
                path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=0)) as db:
            db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 100)
            rows = db.execute(
                "SELECT id, atime FROM files WHERE id IN (?, ?, ?) AND category = 10 LIMIT 4",
                _KEYS,
            ).fetchall()
        if stable() != before or len(rows) > 3:
            return None
        return {(key, stamp) for key, stamp in rows if type(stamp) is int}
    except (OSError, sqlite3.Error, ValueError):
        return None


class MerchantCacheHint:
    def __init__(self):
        self.previous = None
        self.last_wake = float("-inf")

    def poll(self):
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        if os.name != "nt" or not local.is_absolute():
            return False
        return self.observe(local / "Roblox" / "rbx-storage.db")

    def observe(self, path):
        rows = _observe(path)
        old, self.previous = self.previous, rows
        if rows is None or old is None:
            return False
        now = time.time() * 1000
        monotonic = time.monotonic()
        if monotonic - self.last_wake < 20:
            return False
        old_stamps = dict(old)
        if any(0 <= now - stamp <= 10000 and stamp > old_stamps.get(key, 0)
               for key, stamp in rows - old):
            self.last_wake = monotonic
            return True
        return False
