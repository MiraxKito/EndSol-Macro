"""A small wheel adjustment after reconnect, never a camera reset."""
import asyncio
import re
import threading

from PIL import Image

from .coordinates import capture_roblox_client


_FRAME_SLOT = threading.BoundedSemaphore(1)
HUD_TOGGLE = re.compile(r"(?:auto|quick) ?roll(?: on| off)?$")
BLOCKING_PANEL = re.compile(
    r"\b(?:inventory|settings|leaderboard|shop|storage|collection|workshop|merchant|"
    r"quest board|rewards|daily check in|report abuse|reset character|leave game|"
    r"return to menu|disconnected|server message|roll result|skip animation)\b"
)


def _label(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


async def _recognized_lines(image):
    import winocr

    result = await winocr.recognize_pil(image, "en")
    for line in result.lines:
        # Split adjacent HUD buttons only at wide gaps.
        groups = []
        for word in line.words:
            box = word.bounding_rect
            if groups:
                last = groups[-1][-1].bounding_rect
                if box.x - last.x - last.width > max(18, 1.65 * max(box.height, last.height)):
                    groups.append([])
            else:
                groups.append([])
            groups[-1].append(word)
        for group in groups:
            boxes = [word.bounding_rect for word in group]
            x = min(box.x for box in boxes)
            y = min(box.y for box in boxes)
            right = max(box.x + box.width for box in boxes)
            bottom = max(box.y + box.height for box in boxes)
            yield _label(" ".join(word.text for word in group)), (round(x), round(y), round(right), round(bottom))


def clear_playfield(lines, size, point):
    width, height = size
    px, py = point
    if width < 640 or height < 360 or not (0 <= px < width and 0 <= py < height):
        return False
    x, y = px / width, py / height
    # Stay away from the top bar, chat, side drawers and the roll buttons.
    # The small strip below the left toolbar can contain the old Play point.
    if not (.035 < x < .965 and .18 < y < .973):
        return False
    if (x < .32 and y < .52) or (x < .13 and y < .87) or x > .82 or (.30 < x < .72 and y > .83):
        return False
    roll, toggle = False, False
    for label, (left, top, right, bottom) in lines:
        cx = (left + right) / (2 * width)
        cy = (top + bottom) / (2 * height)
        if cy >= .80 and label == "roll" and .38 < cx < .62:
            roll = True
        if cy >= .80 and HUD_TOGGLE.fullmatch(label):
            toggle = True
        if .09 < cy < .83 and .12 < cx < .89 and BLOCKING_PANEL.search(label):
            return False
        if left - 30 <= px <= right + 30 and top - 22 <= py <= bottom + 22:
            return False
    return roll and toggle


def can_scroll(hwnd, size, point):
    if not _FRAME_SLOT.acquire(blocking=False):
        return False
    finished = threading.Event()
    clear = False

    def inspect():
        nonlocal clear
        try:
            frame = capture_roblox_client(hwnd)
            if frame is None or frame.size != size:
                return
            # One OCR pass over the real client. Avoid a 4K frame keeping
            # Windows OCR busy longer than the reconnect handoff.
            scale = min(1.0, 1920 / frame.width)
            if scale < 1:
                frame = frame.resize((round(frame.width * scale), round(frame.height * scale)), Image.Resampling.LANCZOS)
            async def labels():
                return [
                    (label, tuple(round(edge / scale) for edge in box))
                    async for label, box in _recognized_lines(frame)
                ]
            clear = clear_playfield(asyncio.run(labels()), size, point)
        except Exception:
            pass
        finally:
            _FRAME_SLOT.release()
            finished.set()

    try:
        threading.Thread(target=inspect, name="ReconnectCamera", daemon=True).start()
    except RuntimeError:
        _FRAME_SLOT.release()
        return False
    # The worker only reads pixels. A late OCR result can never send input.
    return finished.wait(1.0) and clear
