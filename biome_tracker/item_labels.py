"""Read the item label inside the player's calibrated inventory slot."""
import re
import unicodedata


def item_search_text(value):
    text = unicodedata.normalize("NFKC", str(value or "")).translate(
        str.maketrans({"\u2018": "'", "\u2019": "'", "\u02bc": "'", "\u0060": "'", "\u00b4": "'"}))
    text = " ".join(text.split())
    if re.fullmatch(r"stella(?:'?s|\s+s)?\s+candle", text, re.I):
        return "Stella's Candle"
    return text


def _words(value, possessives=()):
    text = item_search_text(value).casefold()
    # OCR may join the possessive, separate the s, or drop the apostrophe.
    for stem in possessives:
        text = re.sub(rf"\b{re.escape(stem)}(?:\s*['\s]\s*s)\b", stem + "s", text)
    text = re.sub(r"(?<=[a-z])'(?=s\b)", "", text)
    return re.findall(r"[a-z0-9]+", text)


def slot_matches_item(expected, observed):
    # The slot may wrap the name and show the stack count beneath it.
    raw = unicodedata.normalize("NFKC", str(observed or "")).casefold().strip()
    count = re.search(r"(?:^|[\s\]])[x\u00d7]\s*(\d+)\s*$", raw)
    if count:
        if not int(count[1]):
            return False
        raw = raw[:count.start()]
    canonical = item_search_text(expected).casefold()
    possessives = tuple(re.findall(r"\b([a-z]+)'s\b", canonical))
    want, got = _words(canonical, possessives), _words(raw, possessives)
    if not want or len(want) != len(got):
        return False

    confusions = ("ao0", "il1", "s5", "b8", "z2")
    differences = 0
    for target, word in zip(want, got):
        if target == word:
            continue
        if len(target) < 4 or len(target) != len(word) or re.fullmatch(r"[ivxlcdm]+|\d+", target):
            return False
        for a, b in zip(target, word):
            if a != b:
                if not any(a in group and b in group for group in confusions):
                    return False
                differences += 1
        if differences > 2:
            return False
    return True
