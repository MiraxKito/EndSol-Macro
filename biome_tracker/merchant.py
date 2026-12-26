import re

from .npc_dialogue import skip_npc_dialogue

MERCHANT_ALERT_COOLDOWN = 15 * 60

_NAMES = {
    "mari": "Mari", "marl": "Mari", "mar1": "Mari", "mori": "Mari",
    "jester": "Jester", "jestor": "Jester", "dester": "Jester", "joster": "Jester",
    "rin": "Rin", "r1n": "Rin", "rln": "Rin", "r|n": "Rin",
}
_ARRIVAL = re.compile(
    r"^[ \t]*(?:\[server\][ \t]*:?[ \t]*)?\[\s*merchant\s*\][ \t]*:?\s*"
    r"([a-z0-9|]+)\s+has\s+arrived\s+(?:on|at)\s+the\s+island\b",
    re.IGNORECASE | re.MULTILINE,
)
_DIALOGUE = re.compile(r"^\s*(?:\[?merchant\]?\s*:?\s*)?\[?([a-z0-9|]+)\]?\s*(?:[!.]*$|:)")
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


def advance_merchant_dialogue(point, click, wait, input_delay):
    return wait(max(0.35, input_delay)) and skip_npc_dialogue(
        lambda: click(point), wait, between=0.3 + input_delay, settle=0.65 + input_delay
    )


def legacy_merchant_leave_point(config):
    rect = config.get("_calibration_reference_rect")
    point = config.get("merchant_open_button")
    if (not isinstance(rect, (list, tuple)) or len(rect) != 4
            or not all(type(n) is int for n in rect)
            or not merchant_point_configured(point)):
        return [0, 0]
    left, top, width, height = rect
    x, y = point
    if not (width > 0 and height > 0 and left <= x < left + width and top <= y < top + height):
        return [0, 0]
    presets = {
        ((0, 0, 1920, 1080), (654, 946)): [1266, 946],
        ((0, 23, 1920, 1017), (660, 905)): [1260, 905],
        ((0, 23, 1920, 1009), (660, 897)): [1260, 897],
    }
    # Keep the former click location for an existing custom calibration.
    return presets.get((tuple(rect), tuple(point)), [2 * left + width - 1 - x, y])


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


def _mari_potion_name(match):
    prefix, size = match.groups()
    name = "lucky" if prefix.endswith("ucky") else "speed" if prefix.startswith("sp") else "mixed"
    suffix = " xl" if size and size.startswith("x") else " l" if size else ""
    return name + " potion" + suffix


_MARI_ALIASES = (
    (re.compile(r"ge[aon]r\s*([ab])"), lambda match: "gear " + match[1]),
    (re.compile(r"(?:v[o0][i1l]d|vola)\s*c[o0][i1l]n"), lambda match: "void coin"),
    (re.compile(r"[l1i]ucky\s*p[eoa]nny"), lambda match: "lucky penny"),
    (re.compile(r"([l1i]ucky|sp[eoa][eoa]d|m[i1l]x[eoa]d)\s+p[o0]t[i1l][o0]n(?:\s+(l|x[l1i]))?"), _mari_potion_name),
    (re.compile(r"f[o0]rtune\s+sp[o0][i1l]d\s+([i1l]{1,3})"),
     lambda match: "fortune spoid " + "i" * len(match[1])),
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

