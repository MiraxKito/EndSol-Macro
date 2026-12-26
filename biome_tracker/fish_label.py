"""Read the Fish caption as in v1.1.6-hotfix."""
import re


def matches_fish(text):
    if not isinstance(text, str):
        return False
    return any(re.fullmatch(r"[\W_]*f[iIl1|!]?[sg5]h[\W_]*", line, re.IGNORECASE | re.ASCII) for line in text.splitlines())


def read_fish(image, region, ocr):
    if image is None or tuple(image.size) != tuple(region[2:]) or not callable(ocr):
        return False
    text = ocr(region, screenshot=image, preserve_lines=True, failure=None)
    if text is None:
        raise OSError("Fish OCR is unavailable")
    return matches_fish(text)
