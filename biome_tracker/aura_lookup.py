"""Aura name lookup for the detector and the webhooks.

The game logs the internal id, the wiki uses the page title. Most of the time
they are the same, but the game also writes the words in another order:

    game:  "Jade_True"      wiki: "True Jade"
    game:  "meta"           wiki: "Meta"

So the last fallback compares the sorted words: "Jade_True" and "True_Jade"
both become "jadetrue". No two auras in the dataset share the same words in a
different order, so it cannot pick the wrong one.
"""

import re
import unicodedata

_WORD_SPLIT = re.compile(r"[_\s:]+")


def normalize_aura_name(value) -> str:
    """Lowercase the name and drop everything but letters and digits."""
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def aura_name_words(value) -> str:
    """The name split into words and sorted - order independent."""
    parts = [p for p in _WORD_SPLIT.split(unicodedata.normalize("NFKC", str(value or ""))) if p]
    return "".join(sorted(p.casefold() for p in parts))


def build_aura_lookup(data: dict) -> tuple[dict, dict, dict]:
    """(by lower name, by normalized name, by sorted words) lookup tables.

    Both the data key and the "name" field are indexed - a few auras carry a
    different name than their key ("Pixelation" -> "PixelationStatic").
    """
    by_lower: dict[str, str] = {}
    by_norm: dict[str, str] = {}
    by_words: dict[str, list[str]] = {}

    def add(key, name):
        low = str(name).casefold()
        norm = normalize_aura_name(name)
        if norm and by_norm.get(norm, key) != key:
            return
        if low:
            by_lower.setdefault(low, key)
        if norm:
            by_norm.setdefault(norm, key)
        words = aura_name_words(name)
        if words and key not in by_words.setdefault(words, []):
            by_words[words].append(key)

    # A renamed Fandom page can redirect to a different aura. Game keys win.
    for key in data or ():
        if key:
            add(key, key)
    for field in ("name", "_fandom_title"):
        for key, entry in (data or {}).items():
            alias = entry.get(field) if isinstance(entry, dict) else None
            if key and isinstance(alias, str) and alias:
                add(key, alias)
    return by_lower, by_norm, by_words


def aura_snapshot(tracker):
    """Keep the catalog and its indices together while a Fandom refresh replaces them."""
    data = getattr(tracker, "auras_data", None)
    if not isinstance(data, dict) or not data:
        data = tracker.load_auras_json(allow_network=False) or {}
        tracker.auras_data = data
    cached = getattr(tracker, "_aura_indices", None)
    if cached is None or cached[0] is not data:
        cached = (data, build_aura_lookup(data))
        tracker._aura_indices = cached
    return cached


def aura_row(key, data, by_norm):
    entry = data.get(key)
    if not isinstance(entry, dict):
        return {}
    for field in ("name", "_fandom_title"):
        name = entry.get(field)
        if name and by_norm.get(normalize_aura_name(name), key) != key:
            entry = {k: v for k, v in entry.items() if k != field}
    return entry


def lookup_aura_key(name, by_lower: dict, by_norm: dict, by_words: dict):
    """Find the data key for a name from the game log or from the wiki.

    Returns None when nothing matches.
    """
    if not name:
        return None
    low = str(name).casefold()
    if low in by_lower:
        return by_lower[low]
    norm = normalize_aura_name(name)
    if norm in by_norm:
        return by_norm[norm]
    # The game can log the words in a different order ("Jade_True" for the
    # wiki's "True Jade").
    hits = by_words.get(aura_name_words(name)) or []
    if len(hits) == 1:
        return hits[0]
    return None


def pretty_aura_name(name, fallback="") -> str:
    """A readable name for the webhook: the game's own spelling with spaces."""
    text = str(name or "").strip()
    if not text:
        return str(fallback or "")
    text = text.replace("_", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text or str(fallback or "")
