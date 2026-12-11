"""Read the item label inside the player's calibrated inventory slot."""
import re
import unicodedata


def _words(value):
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.findall(r"[a-z0-9]+", text)


def slot_matches_item(expected, observed):
    # The slot may wrap the name and show the stack count beneath it.
    raw = unicodedata.normalize("NFKC", str(observed or "")).casefold().strip()
    count = re.search(r"(?:^|[\s\]])[x\u00d7]\s*(\d+)\s*$", raw)
    if count:
        if not int(count[1]):
            return False
        raw = raw[:count.start()]
    want, got = _words(expected), _words(raw)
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
