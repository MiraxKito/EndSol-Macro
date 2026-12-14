"""Secrets do not belong in a log preview or a Discord attachment."""
import re

_WEBHOOK_PATH = re.compile(r"(?i)(/webhooks/\d+/)[^\s/?#<>'\x22]+")
_BOT_TOKEN = re.compile(r"(?<![\w-])(?:mfa\.[\w-]{25,}|[\w-]{22,}\.[\w-]{5,}\.[\w-]{20,})(?![\w-])")
_PRIVATE_LINK = re.compile(r"(?i)([?&]privateServerLinkCode=|roblox\.com/share\?code=)[\w-]+")


def redact_log(value):
    text = _WEBHOOK_PATH.sub(r"\1[redacted]", str(value))
    text = _BOT_TOKEN.sub("[redacted]", text)
    return _PRIVATE_LINK.sub(r"\1[redacted]", text)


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
                    rows.append(redact_log(line.decode("utf-8", errors="replace")))
                    if len(rows) == limit:
                        break
            end = start
    rows.reverse()
    return rows
