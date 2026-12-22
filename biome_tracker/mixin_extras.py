"""
Optional extras for EndSol Macro (v1.1.1).

All extra toggles default to OFF and live in the config:
  - daily_stats_webhook      -> one Discord summary per completed day
                                (00:00 UTC window), stored in a local JSON

Always-available (no config): feature schedule view, config profiles,
clear-logs. See main.py Api for the UI entry points.
"""

import json
import os
import subprocess
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone


from .base_support import biome_display_name, current_ver, discord_timestamp, safe_post
from .config import APPDATA_BASE

_DAILY_KEYS = ("auras", "biomes", "merchants", "mm_pairs", "fish")
_DETECTIONS = {"biomes": "biome_times", "merchants": "merchant_times"}
_DAILY_LOCK = threading.RLock()
_DAILY_KEEP_DAYS = 14  # prune old day buckets so the JSON store stays small
_RARE_AURA_THRESHOLD = 100_000  # Legendary and above


def _runtime_intervals(value):
    if not isinstance(value, list):
        return
    for interval in value:
        if (isinstance(interval, list) and len(interval) == 2
                and all(type(x) is int for x in interval) and 0 <= interval[0] < interval[1]):
            yield interval


def detection_rows(entries, key, *, now=None):
    """One UTC day for /stats and daily reports, or a rolling day at stop."""
    counts = Counter()
    for entry in entries:
        groups = entry.get(_DETECTIONS[key]) if isinstance(entry, dict) else None
        if not isinstance(groups, dict):
            continue
        for name, times in groups.items():
            if not name or not isinstance(times, list):
                continue
            hits = sum(
                1 for stamp in times if type(stamp) in (int, float)
                and (now is None or now - 86400 < stamp <= now)
            )
            if hits:
                label = biome_display_name(name) if key == "biomes" else name
                counts[label] += hits
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    return [f"{label} × {count}" for label, count in ranked], sum(counts.values())


def _detection_fields(entries, *, now=None):
    fields = []
    for key in _DETECTIONS:
        rows, total = detection_rows(entries, key, now=now)
        label = key.title()
        if now is not None:
            label += " · last 24h"
        else:
            missing = int(entries[0].get(key, 0) or 0) - total
            if missing > 0:
                rows.append(f"Before name tracking × {missing}")
                total += missing
        # Keep each Discord field below 1,024 characters without splitting names.
        text = ""
        for i, row in enumerate(rows):
            if len(text) + len(row) > 995:
                text += f"\n+ {len(rows) - i} more"
                break
            text += ("\n" if text else "") + row
        fields.append({"name": f"{label} ({total})", "value": text or "None recorded", "inline": True})
    return fields


class ExtrasMixin:
    # ── persistent daily stats ──────────────────────────────────────────
    # Daily stats are stored OUTSIDE the config, in
    # %LOCALAPPDATA%/EndSolMacro/daily_stats.json, so the totals survive
    # restarts instead of describing only the current session. The stats
    # day follows the game's daily reset at 00:00 UTC. Keep detection times
    # for today and yesterday so stopping at any hour covers a full 24 hours.

    def _daily_stats_path(self):
        return APPDATA_BASE / "daily_stats.json"

    def _daily_day_key(self, dt=None):
        dt = dt or datetime.now(timezone.utc)
        return dt.strftime("%Y-%m-%d")

    def _daily_load(self):
        try:
            with _DAILY_LOCK:
                payload = json.loads(self._daily_stats_path().read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("days"), dict):
                return payload
        except Exception:
            pass
        return {"version": 1, "days": {}}

    def _daily_save(self, payload):
        try:
            path = self._daily_stats_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            payload["version"] = 1
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
            os.replace(str(tmp), str(path))
        except Exception:
            pass

    def _daily_entry(self, payload, day_key):
        days = payload.setdefault("days", {})
        entry = days.get(day_key)
        if not isinstance(entry, dict):
            entry = {}
            days[day_key] = entry
        for key in _DAILY_KEYS:
            if not isinstance(entry.get(key), (int, float)):
                entry[key] = 0
        if not isinstance(entry.get("playtime_seconds"), (int, float)):
            entry["playtime_seconds"] = 0
        return entry

    def daily_activity_history(self, now=None):
        today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
        days = self._daily_load().get("days", {})
        history = []
        for i in range(_DAILY_KEEP_DAYS):
            date = (today - timedelta(days=i)).isoformat()
            entry = days.get(date)
            if not isinstance(entry, dict):
                continue
            counts = {key: value for key in (*_DAILY_KEYS, "playtime_seconds")
                      if type(value := entry.get(key)) is int and value >= 0}
            history.append({"date": date, **counts})
        return history

    def _daily_prune(self, payload):
        days = payload.get("days")
        if not isinstance(days, dict):
            return
        for old in sorted(days)[:-_DAILY_KEEP_DAYS]:
            days.pop(old, None)
        yesterday = self._daily_day_key(datetime.now(timezone.utc) - timedelta(days=1))
        for day, entry in days.items():
            if day < yesterday and isinstance(entry, dict):
                for field in _DETECTIONS.values():
                    entry.pop(field, None)

    def _recent_detection_fields(self):
        now = datetime.now(timezone.utc)
        days = self._daily_load()["days"]
        entries = [days.get(self._daily_day_key(now - timedelta(days=i))) for i in (0, 1)]
        return _detection_fields(entries, now=now.timestamp())

    def _daily_add(self, key, n=1, *, name=None, at=None):
        try:
            n = int(n)
            if key not in _DAILY_KEYS or n <= 0:
                return
            when = (at or datetime.now(timezone.utc)).astimezone(timezone.utc)
            with _DAILY_LOCK:
                payload = self._daily_load()
                entry = self._daily_entry(payload, self._daily_day_key(when))
                entry[key] = int(entry.get(key, 0) or 0) + n
                if name and key in _DETECTIONS:
                    groups = entry.setdefault(_DETECTIONS[key], {})
                    groups.setdefault(name, []).extend([when.timestamp()] * n)
                self._daily_prune(payload)
                self._daily_save(payload)
        except Exception:
            pass

    def _daily_bump(self, key, n=1, *, name=None, at=None):
        """Record one event into the persistent daily stats store."""
        self._daily_add(key, n, name=name, at=at)

    def _daily_begin_runtime(self):
        with _DAILY_LOCK:
            self._daily_runtime_stamp = (time.time(), time.monotonic())
            self._daily_run_seconds = 0

    def _flush_daily_playtime(self):
        """Checkpoint the live cycle without counting time between runs."""
        with _DAILY_LOCK:
            stamp = getattr(self, "_daily_runtime_stamp", None)
            if stamp is None:
                return
            wall, mono = time.time(), time.monotonic()
            self._daily_runtime_stamp = (wall, mono)
            delta = mono - stamp[1]
            # A suspended laptop or a wall-clock jump isn't verified runtime.
            if delta < 0 or delta > 60 or abs((wall - stamp[0]) - delta) > 3:
                return
            start, end = int(stamp[0]), int(wall)
            if end <= start:
                return
            payload = self._daily_load()
            if "runtime_tracked_since" not in payload:
                payload["runtime_tracked_since"] = start
            cutoff = end - 86400
            intervals = payload.get("runtime_intervals")
            intervals = [
                [max(cutoff, a), b] for a, b in _runtime_intervals(intervals)
                if cutoff < b <= end
            ]
            if intervals and intervals[-1][1] == start:
                intervals[-1][1] = end
            else:
                intervals.append([start, end])
            payload["runtime_intervals"] = intervals
            self._daily_run_seconds += end - start
            while start < end:
                boundary = min(end, (start // 86400 + 1) * 86400)
                day = datetime.fromtimestamp(start, timezone.utc)
                entry = self._daily_entry(payload, self._daily_day_key(day))
                entry["playtime_seconds"] = int(entry.get("playtime_seconds", 0) or 0) + boundary - start
                start = boundary
            self._daily_prune(payload)
            self._daily_save(payload)

    def _daily_stop_runtime(self):
        with _DAILY_LOCK:
            self._flush_daily_playtime()
            self._daily_runtime_stamp = None
            self._daily_run_seconds, session = 0, getattr(self, "_daily_run_seconds", 0)
            end = int(time.time())
            payload = self._daily_load()
            cutoff = end - 86400
            intervals = sorted(
                (max(cutoff, a), min(end, b)) for a, b in _runtime_intervals(payload.get("runtime_intervals"))
                if a < end and b > cutoff
            )
            previous_end = cutoff
            total = 0
            for a, b in intervals:
                total += max(0, b - max(a, previous_end))
                previous_end = max(previous_end, b)
            tracked_since = payload.get("runtime_tracked_since")
            partial = type(tracked_since) is not int or tracked_since > cutoff
            return total, session, partial

    # Daily stats reporting uses the existing 00:00 UTC reset.
    def start_daily_stats_loop(self):
        generation = getattr(self, "_detection_gen", None)
        while self.detection_running and generation == getattr(self, "_detection_gen", None):
            try:
                with _DAILY_LOCK:
                    if not self.detection_running or generation != getattr(self, "_detection_gen", None):
                        return
                    self._flush_daily_playtime()
                if self.config.get("daily_stats_webhook", False):
                    now_utc = datetime.now(timezone.utc)
                    day_key = self._daily_day_key(now_utc)
                    if now_utc.hour == 0 and getattr(self, "_daily_stats_sent_day", None) != day_key:
                        self._daily_stats_sent_day = day_key
                        self.send_daily_stats_webhook()
            except Exception as e:
                self.error_logging(e, "daily stats loop")
            # Leave within a second on stop instead of holding a stale worker
            # over into the next Start.
            for _ in range(20):
                if not self.detection_running or generation != getattr(self, "_detection_gen", None):
                    return
                time.sleep(1)

    def send_daily_stats_webhook(self):
        """Send the summary of the last completed stats day (00:00 UTC)."""
        from .mixin_webhook import corner_webhook_title

        try:
            self._flush_daily_playtime()
        except Exception:
            pass
        day_key = self._daily_day_key(datetime.now(timezone.utc) - timedelta(days=1))
        entry = (self._daily_load().get("days") or {}).get(day_key)
        if not isinstance(entry, dict):
            self.append_log(f"[DailyStats] No data recorded for {day_key} - summary skipped.")
            return
        stats = {key: int(entry.get(key, 0) or 0) for key in _DAILY_KEYS}
        playtime = int(entry.get("playtime_seconds", 0) or 0)
        hours, minutes = divmod(playtime // 60, 60)
        lines = [
            f"**Stats day:** {day_key}",
            f"**Auras found:** {stats.get('auras', 0)}",
            f"**Memory Match pairs:** {stats.get('mm_pairs', 0)}",
            f"**Fish caught:** {stats.get('fish', 0)}",
            f"**Macro runtime:** {hours}h {minutes}m",
        ]
        # Attribute the summary to the configured player (stats are collected
        # from the MAIN window's detector only — secondary windows never add
        # to them).
        uname = str((getattr(self, "config", {}) or {}).get("roblox_username", "") or "").strip()
        if uname:
            lines.insert(1, f"**Player:** {uname} (main window)")
        embed = {
            "title": corner_webhook_title("EndSol Macro — daily summary"),
            "fields": _detection_fields([entry]),
            "description": "\n".join(lines),
            "color": 0x7C5BF5,
            "footer": {"text": f"EndSol Macro {current_ver} · main window only"},
            # same as the biome and aura webhooks, Discord renders it in the
            # timezone of whoever reads it
            "timestamp": discord_timestamp(),
        }
        urls = self.get_webhook_list()
        if not urls:
            self.append_log("[DailyStats] No webhook configured - summary skipped.")
            return
        sent = 0
        for url in urls:
            try:
                resp = safe_post(url, json={"embeds": [embed], "allowed_mentions": {"parse": []}}, timeout=10)
                if resp is not None and getattr(resp, "status_code", 0) in (200, 204):
                    sent += 1
            except Exception as e:
                self.error_logging(e, "daily stats webhook send")
        self.append_log(f"[DailyStats] Summary for {day_key} sent to {sent}/{len(urls)} webhook(s): {stats}")

    # ── feature schedule view ───────────────────────────────────────────
    def feature_schedule(self):
        """Aggregated view of what each feature will do next (read-only)."""
        cfg = self.config if isinstance(getattr(self, "config", None), dict) else {}
        now = datetime.now()
        det = bool(getattr(self, "detection_running", False))

        def _mm_ready_in():
            try:
                return int(self.mm_seconds_until_ready())
            except Exception:
                return None

        def _next_from_last(attr_name, minutes_key, default_minutes):
            try:
                last = getattr(self, attr_name, None)
                if not isinstance(last, datetime) or last == datetime.min:
                    return 0  # eligible now
                interval = float(cfg.get(minutes_key, default_minutes))
                remaining = interval - (now - last).total_seconds() / 60.0
                return max(0, int(remaining * 60))
            except Exception:
                return None

        schedule = [
            {"name": "Biome Randomizer", "enabled": bool(cfg.get("biome_randomizer")),
             "active": bool(getattr(self, "_br_sc_running", False)),
             "next_in_sec": _next_from_last("last_br_time", "br_duration", 30)},
            {"name": "Strange Controller", "enabled": bool(cfg.get("strange_controller")),
             "active": bool(getattr(self, "_br_sc_running", False)),
             "next_in_sec": _next_from_last("last_sc_time", "sc_duration", 30)},
            {"name": "Merchant Teleporter", "enabled": bool(cfg.get("merchant_teleporter")),
             "active": bool(getattr(self, "_mt_running", False)),
             "next_in_sec": _next_from_last("last_mt_time", "merchant_interval_min", 30)},
            {"name": "Eden Path", "enabled": bool(cfg.get("go_to_eden_spawn")),
             "active": bool(getattr(self, "_eden_running", False)),
             "next_in_sec": None},
            {"name": "Memory Match", "enabled": bool(cfg.get("memory_match_enabled")),
             "active": bool(getattr(self, "_mm_session_active", False)),
             "next_in_sec": _mm_ready_in()},
            {"name": "Quest Board", "enabled": bool(cfg.get("quest_board_enabled")),
             "active": False, "next_in_sec": None},
            {"name": "Obby", "enabled": bool(cfg.get("enable_obby_path")),
             "active": bool(getattr(self, "_obby_running", False)), "next_in_sec": None},
        ]
        macro_stopped = not det
        for item in schedule:
            item["note"] = "Macro stopped" if macro_stopped else ""
            if item["next_in_sec"] is not None and not macro_stopped:
                secs = int(item["next_in_sec"])
                if secs <= 0:
                    item["note"] = "Eligible now (waits for a free slot)"
                else:
                    mins, s = divmod(secs, 60)
                    item["note"] = f"Ready in {mins}m {s:02d}s" if mins else f"Ready in {s}s"
        return {"detection_running": det, "features": schedule}
