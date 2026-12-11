"""Bounded local history for confirmed account events. Never store raw Player log lines."""

from contextlib import closing
from pathlib import Path
import sqlite3
import time

from .account_profiles import AccountProfiles, WATCH_KEYS

_KINDS = {"biome", "aura", "disconnect"}
_SYSTEM = {"started", "windows", "stopped"}


class ActivityStore:
    def __init__(self, base):
        self.base = Path(base)
        self.file = self.base / "account_profiles" / "activity.sqlite3"

    def record(self, account, kind, value=""):
        if (account == "main" and kind not in _SYSTEM) or (account != "main" and (
                kind not in _KINDS or not isinstance(account, str) or not account.isascii()
                or not account.isdigit() or not 1 <= len(account) <= 20)):
            raise ValueError("Invalid activity source")
        # Store game labels or a window count, never command lines, tickets or chat.
        value = str(value).strip()
        if len(value) > 80 or any(not c.isprintable() for c in value) or "://" in value:
            value = ""
        if self.file.is_symlink() or self.file.parent.is_symlink():
            raise ValueError("Invalid activity storage location")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with closing(sqlite3.connect(self.file, timeout=1)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS totals (owner TEXT, kind TEXT, n INTEGER NOT NULL, PRIMARY KEY(owner,kind))")
                db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, owner TEXT, kind TEXT, value TEXT, at INTEGER)")
                db.execute("CREATE INDEX IF NOT EXISTS events_owner ON events(owner,id)")
                db.execute("INSERT INTO totals VALUES(?,?,1) ON CONFLICT(owner,kind) DO UPDATE SET n=n+1", (account, kind))
                db.execute("INSERT INTO events(owner,kind,value,at) VALUES (?,?,?,?)", (account, kind, value, int(time.time())))
                db.execute("DELETE FROM events WHERE owner=? AND id<(SELECT id FROM events WHERE owner=? ORDER BY id DESC LIMIT 1 OFFSET 39)", (account, account))
        except sqlite3.Error as exc:
            raise RuntimeError("Account activity could not be saved") from exc

    def view(self, account):
        if self.file.is_symlink() or self.file.parent.is_symlink():
            raise ValueError("Invalid activity storage location")
        if not self.file.exists():
            return {"counts": {}, "events": []}
        try:
            with closing(sqlite3.connect(self.file.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                counts = dict(db.execute("SELECT kind,n FROM totals WHERE owner=?", (account,)))
                events = [{"kind": k, "value": v, "at": at} for k, v, at in db.execute(
                    "SELECT kind,value,at FROM events WHERE owner=? ORDER BY id DESC LIMIT 40", (account,))]
            return {"counts": counts, "events": events}
        except sqlite3.Error as exc:
            raise RuntimeError("Account activity could not be read") from exc


def profile_view(base, user_id, changes, public_accounts):
    uid = str(user_id)
    matches = [a for a in public_accounts if str(a.get("userid")) == uid]
    if len(matches) != 1:
        raise ValueError("Choose a currently linked Roblox account")
    name = matches[0]["username"]
    store = AccountProfiles(base)
    if changes is not None:
        settings = store.patch_watch(name, uid, changes)
    else:
        saved = store.load(name, uid) or {}
        settings = {k: saved.get(k, False) for k in WATCH_KEYS}
    return {"success": True, "username": name, "userid": uid, "settings": settings,
            **ActivityStore(base).view(uid)}


def record_account(base, identity, kind, value=""):
    if not identity or kind not in _KINDS:
        return
    name, uid = identity
    settings = AccountProfiles(base).load(name, uid)
    if settings and settings.get("profile_watch_" + kind) is True:
        ActivityStore(base).record(str(uid), kind, value)
