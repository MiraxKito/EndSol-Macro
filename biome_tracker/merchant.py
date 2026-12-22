import re

MERCHANT_ALERT_COOLDOWN = 15 * 60

_NAMES = {
    "mari": "Mari", "marl": "Mari", "mar1": "Mari", "mori": "Mari",
    "jester": "Jester", "jestor": "Jester", "dester": "Jester", "joster": "Jester",
    "rin": "Rin", "r1n": "Rin",
}
_ARRIVAL = re.compile(
    r"^[ \t]*(?:\[server\][ \t]*:?[ \t]*)?\[\s*merchant\s*\][ \t]*:?\s*"
    r"([a-z0-9]+)\s+has\s+arrived\s+(?:on|at)\s+the\s+island\b",
    re.IGNORECASE | re.MULTILINE,
)
_DIALOGUE = re.compile(r"^\s*(?:\[?merchant\]?\s*:?\s*)?\[?([a-z0-9]+)\]?\s*(?:[!.]*$|:)")
_ITEM_RARITY = re.compile(
    r"\s+[il1!]\s+(?:common|uncommon|r[ao]re|epic|unique|legendary|mythic(?:al)?|exotic|divine|special|limited|unclassified)$"
)


def merchant_arrivals(text):
    return tuple(
        _NAMES[name] for match in _ARRIVAL.finditer(text or "")
        if (name := match[1].lower()) in _NAMES
    )


def new_merchant_arrival(previous, current):
    if not current or current == previous:
        return None
    for overlap in range(min(len(previous), len(current)), 0, -1):
        if previous[-overlap:] == current[:overlap]:
            return current[-1] if overlap < len(current) else None
    if any(previous[i:i + len(current)] == current for i in range(len(previous))):
        return None
    return current[-1]


def merchant_dialogue_name(text):
    for line in (text or "").lower().splitlines():
        match = _DIALOGUE.match(line)
        if match and match[1] in _NAMES:
            return _NAMES[match[1]]
    return None


def merchant_item_name(text):
    name = " ".join(text.split("|", 1)[0].replace("’", "'").casefold().split())
    name = re.sub(r"[li1]\s*<", "k", name)
    name = _ITEM_RARITY.sub("", name)
    return "curruptaine" if name == "curruptoine" else name


def merchant_point_configured(value):
    return isinstance(value, (list, tuple)) and len(value) == 2 and all(
        type(coordinate) is int for coordinate in value
    ) and any(value)


def merchant_item_title_region(calibration):
    if (not isinstance(calibration, (tuple, list)) or len(calibration) != 4
            or any(type(value) is not int for value in calibration)
            or min(calibration[2:]) <= 0):
        return None

    return tuple(calibration)


def exchange_selection(config):
    items = config.get("Jester_Exchange_Items")
    if config.get("enable_jester_exchange") not in (True, 1) or not isinstance(items, dict):
        return {}
    selected = {}
    for name, row in items.items():
        if (not isinstance(name, str) or not name.strip() or not isinstance(row, (tuple, list))
                or not row or row[0] not in (True, 1)):
            continue
        amount = str(row[1] if len(row) > 1 else 1).strip()
        if amount.isascii() and amount.isdigit() and len(amount) <= 9 and int(amount) > 0:
            selected[name] = (True, int(amount), False, len(row) > 3 and row[3] in (True, 1))
    return selected


def exchange_progress(config):
    try:
        count = max(0, int(config.get("jester_exchange_count", 0)))
    except (ValueError, TypeError, OverflowError):
        count = 0
    try:
        threshold = max(1, int(config.get("jester_exchange_threshold") or 1))
    except (ValueError, TypeError, OverflowError):
        threshold = 1
    return min(count + 1, threshold), threshold


_MARI_ALIASES = (
    (re.compile(r"ge[aon]r\s*([ab])"), lambda m: "gear " + m[1]),
    (re.compile(r"(?:v[o0][i1l]d|vola)\s*c[o0][i1l]n"), lambda m: "void coin"),
    (re.compile(r"[l1]ucky\s*penny"), lambda m: "lucky penny"),
)


def stock_title(text, merchant, catalog):
    """Match the full catalog, including items the user didn't select."""
    if not text or not text.strip():
        return None, "unreadable"
    known = {}
    for name in catalog:
        known.setdefault(merchant_item_name(name), set()).add(name)
    found = set()
    parts = [merchant_item_name(part) for part in re.split(r"[\n|]", text)]
    if (merchant == "Mari" and any(re.match(r"ge[aon]r", key) for key in parts)
            and any(key in {"a", "b", "8", "?"} for key in parts)):
        return None, "ambiguous"
    for key in parts:
        found.update(known.get(key, ()))
        if merchant == "Mari":
            for pattern, canonical in _MARI_ALIASES:
                hit = pattern.fullmatch(key)
                if hit:
                    found.update(known.get(canonical(hit), ()))
    if len(found) != 1:
        return None, "ambiguous" if found else "unknown"
    name = found.pop()
    return name, name


def shop_crop(image, rect, title, first, close, last):
    """Exclude chat and the world around the shop without resizing the item cards."""
    x, y, w, h = rect
    if image.size != (w, h):
        return None
    left = max(0, min(first[0], title[0]) - x - round(h * 0.14))
    top = max(0, min(close[1], title[1]) - y - round(h * 0.075))
    right = min(w, max(close[0], title[0] + title[2], last[0]) - x + round(h * 0.11))
    bottom = min(h, max(first[1], last[1]) - y + round(h * 0.16))
    if left >= right or top >= bottom:
        return None
    return image.crop((left, top, right, bottom))
