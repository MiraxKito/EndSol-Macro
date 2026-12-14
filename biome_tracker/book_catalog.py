"""Small, offline-safe indexes shared by the Book and the settings panel."""

import re
from urllib.parse import unquote, urlsplit

from .aura_lookup import build_aura_lookup, lookup_aura_key, normalize_aura_name


# These need an engineer event. A native bonus alone isn't an exclusive lock.
_ADMIN_WORLDS = frozenset({
    "THE HYPERSPACE REALM", "THE NULL'S EXISTENCE", "THE CITADEL OF ORDERS",
    "赤い満月", "THE RED FULL MOON", "RED FULL MOON",
})
_CONCERT_AURAS = frozenset({"Monstruo", "Show", "Vivarium", "Usseewa", "Odo"})
_CONCERT_ITEMS = frozenset({"Concert Ticket (Ado)", "VIP Concert Ticket (Ado)", "Miracle Rose"})
_SPECIAL_ROLL = frozenset({"Megaphone", "Astral_Astrald"})
_RESTRICTED_ITEMS = frozenset({
    "Word's hat", "dwjk pillow", "Shoney pillow", "Subspace Tripmine", "Hollow Purple",
    "Mind Control Minion", "Adele Doll", "Mandoo Mon Doll", "MandooMon Doll", "XC' Signature",
})
_HISTORIC = frozenset({"removed", "unreleased", "unobtainable", "unavailable", "retired"})
_ADMIN = frozenset({"dev_exclusive", "admin", "developer", "admin_only", "admin_exclusive"})
_STATUS = frozenset({"admin", "available", "unavailable"})


def aura_display_name(key, entry):
    # Some wiki titles are redirects. Don't offer "Eggis" for the game's "Aegis_EGGIS".
    key = str(key)
    title = str(entry.get("_fandom_title") or "").strip()
    if "|" in key:
        name = entry.get("name") or key
    elif title and re.sub(r"[\s:_]", "", title).casefold() == key.replace("_", "").casefold():
        name = title
    else:
        name = key
    return re.sub(r"\s+", " ", str(name).replace("_", " ").replace("|", " : ")).strip()


def availability(kind, name, entry):
    """Use the route to the reward, not the colour of the rarity badge."""
    flags = entry.get("flags")
    flags = {str(f).casefold() for f in flags} if isinstance(flags, (list, tuple, set)) else set()
    category = str(entry.get("category") or "").strip().casefold()
    tier = str(entry.get("rarity_name") or "").strip().casefold().replace("-", " ")
    method = str(entry.get("obtainment_type") or "").casefold()
    if flags & _ADMIN or category in _ADMIN or tier in {"dev exclusive", "admin exclusive"}:
        return "admin"
    if kind == "items" and name in _RESTRICTED_ITEMS:
        return "admin"
    if kind == "auras":
        lock = entry.get("exclusive_biome")
        raw = lock[0] if isinstance(lock, list) and lock else lock if isinstance(lock, str) else ""
        worlds = list(entry["exclusive_biomes"]) if isinstance(entry.get("exclusive_biomes"), list) else []
        worlds.extend(re.split(r"\s+OR\s+", str(raw), flags=re.I))
        worlds = {str(w).replace("_", " ").upper().strip() for w in worlds} - {"", "NONE"}
        if name in _SPECIAL_ROLL or (worlds and worlds <= _ADMIN_WORLDS):
            return "admin"
        # Older Glitched tables still list this roll without a limited flag.
        if normalize_aura_name(name) == "contentdeleted":
            return "unavailable"
    if flags & _HISTORIC or tier in _HISTORIC or method in _HISTORIC:
        return "unavailable"
    status = entry.get("availability")
    if isinstance(status, str) and status in _STATUS:
        return status
    if ((kind == "items" and name in _CONCERT_ITEMS)
            or (kind == "auras" and name in _CONCERT_AURAS)):
        return "available"
    if (entry.get("limited") or "limited" in flags or tier == "event" or category == "event"
            or (kind == "auras" and "limited" in {method, tier, category})):
        return "unavailable"
    return "available"


def catalog_rows(kind, data, fields=None):
    rows = {}
    if not isinstance(data, dict):
        return rows
    for name, entry in data.items():
        if not isinstance(entry, dict):
            continue
        row = dict(entry) if fields is None else {k: v for k, v in entry.items() if k in fields}
        row["availability"] = availability(kind, name, entry)
        if kind == "auras":
            row["display_name"] = aura_display_name(name, entry)
        rows[name] = row
    return rows


def is_biome_roll(key, entry):
    if availability("auras", key, entry) != "available" or entry.get("rarity_is_potion"):
        return False
    flags = entry.get("flags")
    methods = {str(entry.get("obtainment_type") or "").casefold()}
    if isinstance(flags, (list, tuple, set)):
        methods.update(str(f).casefold() for f in flags)
    return not methods.intersection({"craftable", "potion", "quest_reward", "boss_drop"})


def current_biome_rolls(biome_key, biome, auras, lookup=None):
    """The wiki keeps past event rolls alongside the current ones."""
    rolls = biome.get("native_auras")
    if (not isinstance(rolls, list) or not rolls or not isinstance(auras, dict)
            or availability("biomes", biome_key, biome) != "available"):
        return []
    lookup = lookup or build_aura_lookup(auras)
    current, seen = [], set()
    for roll in rolls:
        if isinstance(roll, str):
            roll = {"name": roll}
        name = roll.get("name") if isinstance(roll, dict) else None
        if not isinstance(name, str) or not name.strip():
            continue
        key = lookup_aura_key(name.strip(), *lookup)
        if not key or key in seen or not isinstance(auras.get(key), dict):
            continue
        # The NULL page mentions Breakthrough to explain that it can't roll there.
        if str(biome_key).upper() == "NULL" and normalize_aura_name(key) in {"breakthrough", "breakthroughaura"}:
            continue
        if is_biome_roll(key, roll) and is_biome_roll(key, auras[key]):
            current.append(roll)
            seen.add(key)
    return current


def biome_catalog_rows(data, auras):
    rows = catalog_rows("biomes", data)
    lookup = build_aura_lookup(auras) if isinstance(auras, dict) else None
    for name, row in rows.items():
        if "native_auras" in row:
            row["native_auras"] = current_biome_rolls(name, row, auras, lookup)
    return rows


def fandom_wikitext(response):
    # A perfectly valid article can start with "{{". Only unwrap actual JSON.
    try:
        body = response.json()
    except (ValueError, TypeError, AttributeError):
        text = getattr(response, "text", "")
        return text if isinstance(text, str) else ""
    if not isinstance(body, dict) or body.get("error"):
        return ""
    query = body.get("query")
    pages = query.get("pages") if isinstance(query, dict) else None
    if isinstance(pages, dict):
        pages = list(pages.values())
    if isinstance(pages, list) and pages and isinstance(pages[0], dict):
        revs = pages[0].get("revisions")
        if isinstance(revs, dict):
            revs = list(revs.values())
        if isinstance(revs, list) and revs and isinstance(revs[0], dict):
            slots = revs[0].get("slots")
            slot = slots.get("main") if isinstance(slots, dict) else revs[0]
            text = (slot.get("content") or slot.get("*")) if isinstance(slot, dict) else None
            if isinstance(text, str) and text.strip():
                return text
    parsed = body.get("parse")
    if not isinstance(parsed, dict):
        return ""
    parsed = parsed.get("wikitext")
    text = parsed.get("*") if isinstance(parsed, dict) else parsed
    return text if isinstance(text, str) else ""


def valid_biome_index(data, snapshot):
    if not isinstance(data, dict) or not data:
        return False
    if snapshot and not snapshot.keys() <= data.keys():
        return False
    if not all(isinstance(row, dict) and isinstance(row.get("name") or row.get("category"), str)
               for row in data.values()):
        return False
    known = [key for key, row in snapshot.items() if row.get("spawn_chance")]
    return all(isinstance(data[k].get("spawn_chance"), str) and data[k]["spawn_chance"].strip() for k in known)


def valid_aura_index(data, snapshot):
    if not isinstance(data, dict) or not data:
        return False
    if any(not isinstance(key, str) or not key.strip() or not isinstance(row, dict)
           or not row or not any(field in row for field in ("rarity", "rarity_name", "obtainment"))
           for key, row in data.items()):
        return False
    # A proxy can truncate the page at a clean template boundary.
    if snapshot and len(data.keys() & snapshot.keys()) < len(snapshot) * 0.95:
        return False
    # Fresh named entries may lack odds, but a broken parser must not erase known rolls.
    known = [k for k, row in snapshot.items() if isinstance(row.get("rarity"), int) and row["rarity"] > 0 and k in data]
    return all(type(data[k].get("rarity")) is int and data[k]["rarity"] > 0 for k in known)


def media_url_allowed(value):
    """Keep redirects, cached sidecars and direct reads on the same hosts."""
    if not isinstance(value, str) or not value or len(value) > 4096:
        return False
    try:
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.username is not None or parts.password is not None:
            return False
        if parts.port not in (443, None) or re.search(r"[\x00-\x1f\\]", value):
            return False
        path = unquote(parts.path)
        if re.search(r"%(?:2e|2f|5c|25)", path, re.I):
            return False
        if "\\" in path or re.search(r"[\x00-\x1f]", path) or ".." in path.split("/"):
            return False
        if not re.search(r"\.(?:gif|png|jpe?g|webp|bmp|avif|mp4|webm|mov|ogv|ogg|oga|mp3|wav)(?:/revision/(?:latest|\d+)(?:/(?:scale-to-width-down|scale-to-width|scale-to-height-down)/\d+)?)?$", path, re.I):
            return False
        if parts.hostname == "sol-rng.fandom.com":
            return path.startswith("/wiki/Special:FilePath/") and bool(path.split("/")[-1])
        if parts.hostname == "static.wikia.nocookie.net":
            return path.startswith(("/sol-rng/images/", "/wiki/"))
        if parts.hostname == "cdn.jsdelivr.net":
            return path.startswith("/gh/MiraxKito/EndSol-Macro@main/assets/biome_icons/")
    except (TypeError, ValueError):
        return False
    return False
