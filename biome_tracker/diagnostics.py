"""Secrets do not belong in a log preview or a Discord attachment."""
import json
import os
import re
import zipfile
from collections import deque

_WEBHOOK_PATH = re.compile(r"(?i)(/webhooks/\d+/)[^\s/?#<>'\x22]+")
_BOT_TOKEN = re.compile(r"(?<![\w-])(?:mfa\.[\w-]{25,}|[\w-]{22,}\.[\w-]{5,}\.[\w-]{20,})(?![\w-])")
_PRIVATE_LINK = re.compile(r"(?i)([?&]privateServerLinkCode=|roblox\.com/share\?code=)[\w-]+")
_COOKIE = re.compile(r"(?i)(\.ROBLOSECURITY\s*[:=]\s*['\"]?|_\|WARNING:-DO-NOT-SHARE-THIS[^\r\n]*?\|_)[^\s'\";,]+")
_LOG_PREFIX = re.compile(r"^(?:\[(?P<time>\d{2}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})\] )?(?:\[(?P<module>[^\[\]\r\n]{1,48})\] )?")
_RECONNECT_DETAIL = re.compile(r"^\[Details ([a-f0-9]+) \+([\d.]+)s\] ")
_RUN_DETAIL = re.compile(r"^\[Run ([a-f0-9]{12})\] ")
_LEVEL = re.compile(r"(?i)\b(error|exception|failed|warning|warn|skipped|deferred|unconfirmed|rejected)\b")
JOURNAL_MODULES = {
    "session": {"session", "offline", "disconnect"},
    "reconnect": {"reconnect", "scheduled rejoin", "autoreconnect", "auto reconnect"},
    "biome_aura": {"biome", "biome actions", "aura", "auras"},
    "fishing": {"fishing", "fish in place", "captain sale", "spot fishing"},
    "merchant": {"merchant", "merchantocr", "chat ocr"},
    "discord": {"webhook", "discord", "remote", "remote access"},
    "accounts": {"multiinstance", "multiinstances", "profile", "launcher", "anti-afk"},
}


def redact_log(value):
    text = _WEBHOOK_PATH.sub(r"\1[redacted]", str(value))
    text = _BOT_TOKEN.sub("[redacted]", text)
    text = _PRIVATE_LINK.sub(r"\1[redacted]", text)
    return _COOKIE.sub("[redacted]", text)


def _panel_log_line(line):
    # Older session logs also contain the raw game-state marker.
    text = redact_log(line)
    if "[Reconnect]" in text or "Timed out waiting for the in-game state" in text:
        return text.replace("Equipped received;", "Game entry confirmed.").replace(
            '("state":"Equipped") ', "").replace("Equipped", "game entry")
    return text


def read_session_tail(path, limit=50, *, max_lines=50):
    """Read the current file backwards; never return the middle of a long line."""
    limit = min(max_lines, max(0, int(limit)))
    if not limit:
        return []
    rows = []
    carry = b""
    with path.open("rb") as stream:
        end = stream.seek(0, 2)
        floor = max(0, end - 256 * 1024)
        while end > floor and len(rows) < limit:
            start = max(floor, end - 8192)
            stream.seek(start)
            chunks = (stream.read(end - start) + carry).split(b"\n")
            carry = chunks.pop(0) if start else b""
            for line in reversed(chunks):
                line = line.rstrip(b"\r")
                if line.strip():
                    rows.append(_panel_log_line(line.decode("utf-8", errors="replace")))
                    if len(rows) == limit:
                        break
            end = start
    rows.reverse()
    return rows


def journal_entry(line):
    prefix = _LOG_PREFIX.match(line)
    body = line[prefix.end():]
    module = (prefix["module"] or "").casefold()
    category = next((name for name, tags in JOURNAL_MODULES.items() if module in tags), "other")
    if category == "other":
        if body.startswith(("Detected Biome:", "Detected Aura:")):
            category = "biome_aura"
        elif body.startswith(("Delivery unconfirmed for ", "Webhook rejected for ", "Attachment rejected for ", "Webhook URL is missing")) or (
                body.startswith(("Sent ", "Failed to send ")) and "webhook" in body.casefold()):
            category = "discord"
    detail = _RECONNECT_DETAIL.match(body) if category == "reconnect" else None
    run = _RUN_DETAIL.match(body) if module == "session" else None
    severity = _LEVEL.search(body)
    level = "info"
    if severity:
        level = "error" if severity[0].lower() in {"error", "exception", "failed", "rejected"} else "warning"
    return {"text": line, "module": category, "level": level, "time": prefix["time"],
            "attempt": detail[1] if detail else None, "run": run[1] if run else None}


def _reverse_log_lines(stream, end, floor):
    carry = b""
    while end > floor:
        start = max(floor, end - 8192)
        stream.seek(start)
        chunks = (stream.read(end - start) + carry).split(b"\n")
        carry = chunks.pop(0) if start else b""
        offset = start + (len(carry) + 1 if start else 0)
        offsets = []
        for line in chunks:
            offsets.append(offset)
            offset += len(line) + 1
        for line, offset in zip(reversed(chunks), reversed(offsets)):
            if line.strip():
                yield offset, _panel_log_line(line.rstrip(b"\r").decode("utf-8", errors="replace"))
        end = start


def _older_boundary(stream, offset):
    while offset:
        start = max(0, offset - 8192)
        stream.seek(start)
        newline = stream.read(offset - start).rfind(b"\n")
        if newline >= 0:
            return start + newline + 1
        offset = start
    return 0


def read_journal(path, cursor=None, *, query="", module="", level="", limit=100):
    """Read newest first, including the last rotation, with a bounded scan per request."""
    limit = min(150, max(1, int(limit)))
    query = query[:160].strip().casefold()
    opened = []
    try:
        for candidate in (path, path.with_suffix(".txt.bak")):
            try:
                stream = candidate.open("rb")
            except FileNotFoundError:
                continue
            opened.append(stream)
        states = [(stream, os.fstat(stream.fileno())) for stream in opened]
        anchors = [f"{stat.st_dev:x}-{stat.st_ino:x}" for _, stat in states]
        index = 0
        position = None
        if cursor is not None:
            anchor, position = cursor
            if anchor not in anchors:
                return {"rows": [], "cursor": None, "reset": True}
            index = anchors.index(anchor)
            if not 0 <= position <= states[index][1].st_size:
                return {"rows": [], "cursor": None, "reset": True}

        rows = []
        for item in range(index, len(states)):
            stream, stat = states[item]
            end = position if item == index and position is not None else stat.st_size
            floor = max(0, end - 1024 * 1024)
            for offset, line in _reverse_log_lines(stream, end, floor):
                row = journal_entry(line[:2000])
                if (query and query not in line.casefold()) or (module and module != row["module"]) or (level and level != row["level"]):
                    continue
                rows.append(row)
                if len(rows) == limit:
                    return {"rows": rows, "cursor": [anchors[item], offset] if offset else (
                        [anchors[item + 1], states[item + 1][1].st_size] if item + 1 < len(states) else None)}
            if floor:
                # Resume at a line boundary. Skip an oversized record if the
                # scan budget ended inside it, rather than exposing a fragment.
                boundary = _older_boundary(stream, floor)
                return {"rows": rows, "cursor": [anchors[item], boundary] if boundary else (
                    [anchors[item + 1], states[item + 1][1].st_size] if item + 1 < len(states) else None)}
        return {"rows": rows, "cursor": None}
    finally:
        for stream in opened:
            stream.close()


def redact_support_text(text):
    text = redact_log(text)
    text = re.sub(r"(?i)\b(?:roblox-player|roblox):[^\r\n]+|\b(?:https?://|file://|www\.)[^\s<>]+", "[link]", text)
    text = re.sub(r"(?i)(?:[A-Z]:[\\/]|\\\\)[^\r\n'\"<>|]+", "[path]", text)
    text = re.sub(r"(?i)\b(?:user_?id|username|account(?:_id)?|ticket|token|password|cookie)\s*(?:[:=]|%3[ad])\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)", "[private]", text)
    text = re.sub(r"(?i)\bBearer\s+[^\s,;]+|\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b", "[private]", text)
    for name in (os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME")):
        if name:
            text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", "[private]", text, flags=re.IGNORECASE)
    return text


def support_preview(log_path, *, version, running, idle, client_size, windows_build):
    facts = {"version": version, "windows_build": windows_build, "running": bool(running),
             "idle": bool(idle), "client_size": list(client_size) if client_size else None}
    page = read_journal(log_path, limit=150)
    # Export an allow-listed timeline, not free-text logs. Redaction alone
    # cannot prove that arbitrary chat/OCR content or exception text is safe.
    rows = []
    last_run = next((entry["run"] for entry in page["rows"] if entry["run"]), None)
    for row in page["rows"]:
        if last_run and row["run"] and row["run"] != last_run:
            break
        if row["module"] not in JOURNAL_MODULES:
            continue
        text = row["text"].casefold()
        code = next((code for pattern, code in (
            (r"\b(?:timed out|timeout)\b", "timeout"),
            (r"\b(?:offline|network unavailable)\b", "offline"),
            (r"\b(?:retry|retrying)\b", "retry"),
            (r"\b(?:blocked|deferred|skipped)\b", "deferred"),
            (r"\b(?:cancelled|canceled)\b", "cancelled"),
            (r"\b(?:unconfirmed|not verified)\b", "unconfirmed"),
            (r"\b(?:stopped|stop)\b", "stopped"),
            (r"\b(?:started|starting)\b", "started"),
        ) if re.search(pattern, text)), row["level"])
        timestamp = row["time"] or "time-unavailable"
        rows.append(f'{timestamp} | {row["module"]} | {code}')
        if last_run and row["run"] == last_run and code == "started":
            break
        if len(rows) == 50:
            break
    return {"system": facts, "log": list(reversed(rows))}



def write_support_archive(path, preview):
    """Write exactly the local snapshot that the user reviewed."""
    import tempfile

    fd, temp = tempfile.mkstemp(prefix=".endsol-report-", suffix=".zip", dir=path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("system.json", json.dumps(preview["system"], ensure_ascii=False, indent=2) + "\n")
            archive.writestr("macro-log.txt", "\n".join(preview["log"]) + "\n")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
