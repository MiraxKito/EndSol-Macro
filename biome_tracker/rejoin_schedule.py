"""Rejoin times belong to a macro run, not to the saved profile."""

import re
import time
from datetime import datetime
from math import ceil
from urllib.parse import parse_qsl, urlsplit


def _elapsed():
    # CLOCK_MONOTONIC stops during suspend on Linux. GetTickCount64 on Windows doesn't.
    if hasattr(time, "CLOCK_BOOTTIME"):
        try:
            return time.clock_gettime(time.CLOCK_BOOTTIME)
        except OSError:
            pass
    return time.monotonic()


def schedule_key(config):
    if config.get("scheduled_rejoin_enabled") is not True:
        return None
    mode = config.get("scheduled_rejoin_mode", "interval")
    if mode == "daily":
        value = str(config.get("scheduled_rejoin_time", "12:00"))
        if re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
            return mode, int(value[:2]) * 60 + int(value[3:])
    elif mode == "interval":
        value = str(config.get("scheduled_rejoin_minutes", 180))
        if re.fullmatch(r"[0-9]{1,3}", value) and 30 <= int(value) <= 720:
            return mode, int(value)
    return None


def valid_rejoin_destination(link):
    """Don't close a working client for an unrelated URL or an empty invitation."""
    raw = str(link or "").strip()
    if not raw or any(c.isspace() for c in raw):
        return False
    if re.fullmatch(r"roblox://placeID=15532962292&linkCode=[a-z0-9_-]+", raw, re.I):
        return True
    try:
        url = urlsplit(raw)
        query = parse_qsl(url.query, keep_blank_values=True, max_num_fields=32)
    except ValueError:
        return False
    args = {k.lower(): v for k, v in query}
    if len(args) != len(query) or url.fragment or "placeid" in args:
        return False
    path = url.path.lower().rstrip("/")
    if url.scheme == "roblox":
        if url.netloc.lower() != "navigation" or path != "/share_links" or set(args) - {"code", "type"}:
            return False
    elif url.scheme in ("https", "http"):
        if url.netloc.lower() not in ("roblox.com", "www.roblox.com"):
            return False
        if re.fullmatch(r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?games/15532962292(?:/[^/]*)?", path):
            return bool(re.fullmatch(r"[A-Za-z0-9_-]+", args.get("privateserverlinkcode", "")))
        if path != "/share":
            return False
    else:
        return False
    return (args.get("type", "server").lower() == "server"
            and bool(re.fullmatch(r"[A-Za-z0-9_-]+", args.get("code", "")))
            and not ({"privateserverlinkcode", "linkcode"} & args.keys()))


class RejoinSchedule:
    def __init__(self, elapsed=_elapsed, local_now=datetime.now):
        self._elapsed = elapsed
        self._local_now = local_now
        self._key = None
        self._next = 0

    def _last_slot(self):
        now = self._local_now()
        return now.toordinal() - int(now.hour * 60 + now.minute < self._key[1])

    def reset(self, config):
        key = schedule_key(config)
        if key != self._key:
            self._next = 0
        self._key = key
        self.claimed()

    def claimed(self):
        if not self._key:
            return
        if self._key[0] == "interval":
            self._next = self._elapsed() + self._key[1] * 60
        else:
            # One local date, even if the clocks go back and repeat the hour.
            self._next = max(self._next, self._last_slot() + 1)

    def due(self, config):
        if schedule_key(config) != self._key:
            self.reset(config)
        if not self._key:
            return False
        if self._key[0] == "interval":
            return self._elapsed() >= self._next
        # A skipped hour or a sleeping laptop can cross several slots. Only one is due.
        return self._last_slot() >= self._next

    def remaining(self, config):
        """A Status refresh must not arm a schedule or consume a due slot."""
        key, target = self._key, self._next
        if not key or not target or key != schedule_key(config):
            return None
        if key[0] == "interval":
            return max(0, ceil(target - self._elapsed()))
        hour, minute = divmod(key[1], 60)
        now = self._local_now()
        slot = datetime.fromordinal(target).replace(hour=hour, minute=minute)
        if slot <= now:
            return 0
        return max(0, ceil(slot.timestamp() - now.timestamp()))
