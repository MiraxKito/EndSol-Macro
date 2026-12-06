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


def merchant_option_matches(text, option):
    labels = {"open", "shop"} if option == "open" else {option}
    return any(line.casefold().strip(" \t[]") in labels for line in (text or "").splitlines())

def merchant_item_name(text):
    name = " ".join(text.split("|", 1)[0].replace("’", "'").casefold().split())
    name = re.sub(r"[li1]\s*<", "k", name)
    return _ITEM_RARITY.sub("", name)


def merchant_shop_matches(text, name, *, exchange=False):
    for line in (text or "").lower().splitlines():
        line = line.strip()
        if exchange:
            if re.fullmatch(r"(?:item|jester'?s)\s+exchange(?:r)?", line):
                return True
        else:
            title = re.fullmatch(r"([a-z0-9]+?)\s*'?s?\s+shop", line)
            if title and _NAMES.get(title[1]) == name:
                return True
    return False


def merchant_point_configured(value):
    return isinstance(value, (list, tuple)) and len(value) == 2 and all(
        type(coordinate) is int for coordinate in value
    ) and any(value)
