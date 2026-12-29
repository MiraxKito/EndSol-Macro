"""Read the Fish caption in one OCR pass."""
import re

from PIL import ImageFilter, ImageOps


def matches_fish(text):
    if not isinstance(text, str):
        return False
    return any(re.fullmatch(r"[\W_]*f[iIl1|!]?[sg5]h[\W_]*", line, re.IGNORECASE | re.ASCII) for line in text.splitlines())


def read_fish(image, region, ocr):
    if image is None or tuple(image.size) != tuple(region[2:]) or not callable(ocr):
        return False
    # A translucent button can lose most of its contrast against the biome.
    # Preserve the calibrated crop and leave normal-contrast captions alone.
    gray = image.convert("L")
    low, high = gray.getextrema()
    span = high - low
    # Sparse highlights can hide faint lettering even with a wide range.
    bright = sum(gray.histogram()[high - span // 20:])
    if span and (span < 85 or bright * 100 < gray.width * gray.height):
        gray = ImageOps.autocontrast(gray, cutoff=1)
        image = gray.filter(ImageFilter.UnsharpMask(radius=1, percent=25, threshold=3)).convert("RGB")
    text = ocr(region, screenshot=image, preserve_lines=True, failure=None)
    if text is None:
        raise OSError("Fish OCR is unavailable")
    return matches_fish(text)
