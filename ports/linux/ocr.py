"""Tesseract text and word boxes for the shared recognition code."""
import io
import os
import subprocess
from collections import defaultdict
from functools import lru_cache
from types import SimpleNamespace

from PIL import Image

LANGUAGES = {"en": "eng", "en-us": "eng", "ja": "jpn", "ja-jp": "jpn", "ru": "rus"}


@lru_cache(maxsize=1)
def status():
    try:
        version = subprocess.run(["tesseract", "--version"], capture_output=True, text=True,
                                 timeout=5, check=True).stdout.splitlines()[0]
        languages = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True,
                                   timeout=5, check=True).stdout.splitlines()[1:]
        return {"installed": "eng" in languages, "version": version, "languages": languages}
    except (OSError, IndexError, subprocess.SubprocessError) as error:
        return {"installed": False, "version": None, "languages": [], "error": str(error)}


def parse_tsv(data):
    lines = defaultdict(list)
    for row in data.splitlines():
        fields = row.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5" or not fields[-1].strip():
            continue
        x, y, width, height = map(int, fields[6:10])
        box = SimpleNamespace(x=x, y=y, width=width, height=height)
        lines[tuple(fields[1:5])].append(SimpleNamespace(text=fields[-1].strip(), bounding_rect=box))
    result = [SimpleNamespace(words=words, text=" ".join(word.text for word in words)) for words in lines.values()]
    return SimpleNamespace(lines=result, text=" ".join(line.text for line in result))


def recognize(image, language="en"):
    lang = LANGUAGES.get(language.lower())
    if not lang or lang not in status()["languages"]:
        raise RuntimeError(f"Missing Tesseract language data: {lang or language}.")
    if min(image.size) <= 0 or image.width * image.height > 32_000_000:
        raise ValueError("Check the size of the OCR region.")
    data = io.BytesIO()
    image.convert("RGB").save(data, format="PNG", compress_level=1)
    # A full settings pane has two columns, a button only one line.
    mode = "11" if image.width > 1000 and image.height > 700 else "6"
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", lang, "--psm", mode, "tsv"],
        input=data.getvalue(), capture_output=True, timeout=6, check=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    return parse_tsv(result.stdout.decode("utf-8", errors="replace"))


async def recognize_pil(image, language="en"):
    return recognize(image, language)


def image_to_text(path):
    with Image.open(path) as image:
        return recognize(image).text
