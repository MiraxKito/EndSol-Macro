"""Read Daily Quests from a captured client using the saved row centers."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class DailyPanel:
    visible: bool
    rows: tuple[str, ...]
    detail: str = ""
    reroll: bool = False


# Compare objectives, not a changing progress counter or a reward amount.
_OBJECTIVE = re.compile(
    r"\b(?:roll\s+(?:\d+\s+times?|glock|undead)|(?:collect|use)\s+\d+\s+(?:lucky|speed)\s+potions?"
    r"|play\s+in\s+(?:the\s+)?\w+\s+biome|play\s+sols\s+rng\s+for\s+\d+\s+minutes?"
    r"|craft\s+(?:a\s+)?(?:fortune|haste)\s+potion\s+[iv1-3]+"
    r"|complete\s+(?:the\s+)?obby\b.{0,45}?\d+\s+times?|catch\s+\d+\s+fish(?:es)?)\b"
)
_HEADER = re.compile(r"\bdaily\s*quests?\b", re.I)
_REROLL = re.compile(r"\bre[\s-]*roll\b", re.I)
_BLOCKED = re.compile(r"\b(?:robux|watch|ads?|purchase|buy|completed|unavailable|limit reached|no more)\b"
                      r"|(?:\b0\s*(?:left|remaining|/)|(?:left|remaining|reroll)\s*[:(x]?\s*0\b)|r\$", re.I)


def _normalize(text):
    return " ".join(text.lower().replace("'", "").replace("’", "").split())


def objective(text):
    matches = set(_OBJECTIVE.findall(_normalize(text)))
    return matches.pop() if len(matches) == 1 else ""


def daily_panel(image, rect, config, ocr, *, selection=False):
    left, top, width, height = rect
    if image.size != (width, height):
        return None
    rows = [config.get(f"quest{i}_button") for i in range(1, 4)]
    close = config.get("inventory_close_button")
    # A screenshot does not require the reroll button to be calibrated.
    reroll = config.get("quest_reroll_button") if selection else (left, top)
    if any(not isinstance(p, (list, tuple)) or len(p) != 2 or not all(type(v) is int for v in p)
           for p in [*rows, close, reroll]):
        return None
    spacing = min(rows[1][1] - rows[0][1], rows[2][1] - rows[1][1])
    if spacing < 15 or min(x for x, _ in rows) <= reroll[0] or close[1] >= rows[0][1]:
        return None
    right = close[0] + spacing // 2
    split = min(x for x, _ in rows) - round(2.8 * spacing)
    if selection:
        split = max(split, reroll[0] + 2 * spacing)
    if split >= min(x for x, _ in rows) or right <= max(x for x, _ in rows):
        return None

    def region(x1, y1, x2, y2):
        x1, y1 = max(left, int(x1)), max(top, int(y1))
        x2, y2 = min(left + width, int(x2)), min(top + height, int(y2))
        if x1 >= x2 or y1 >= y2:
            return None
        crop = image.crop((x1 - left, y1 - top, x2 - left, y2 - top))
        return ocr((x1, y1, x2 - x1, y2 - y1), screenshot=crop, preserve_lines=True, failure=None)

    x, y = reroll
    header = region(x - 2*spacing, close[1] - spacing, right, rows[0][1] - spacing//2)
    texts = [region(split, cy - spacing//2, right, cy + spacing//2) for _, cy in rows]
    if header is None or any(text is None for text in texts):
        return None
    titles = tuple(objective(text) for text in texts)
    visible = bool(_HEADER.search(header) or sum(bool(title) for title in titles) >= 2)
    if not visible and any(titles):
        return None
    if not selection or not visible:
        return DailyPanel(visible, titles)
    detail = region(x - 2*spacing, close[1], split, y - spacing//2)
    action = region(x - 2*spacing, y - spacing//2, x + 2*spacing, y + spacing//2)
    if detail is None or action is None or len(set(_OBJECTIVE.findall(_normalize(detail)))) > 1:
        return None
    available = (_REROLL.search(action) and not _BLOCKED.search(action)
                 and not re.search(r"\b(?:completed|claimed|robux|watch ad)\b|r\$", detail, re.I)
                 and not re.search(r"\b10\b", action))
    return DailyPanel(True, titles, objective(detail), bool(available))


def replaced(before, after, index):
    return bool(after and after.visible and after.rows[index]
                and after.rows[index] != before.rows[index]
                and after.rows[index] not in before.rows
                and all(a == b for i, (a, b) in enumerate(zip(before.rows, after.rows)) if i != index))
