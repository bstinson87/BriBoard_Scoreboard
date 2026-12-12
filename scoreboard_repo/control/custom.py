"""
Storage for the board's "custom message / image" mode: a text message or an
uploaded picture that takes over the whole display until it times out (or
you switch back from the touch panel).

Everything lives in ~/.scoreboard_custom/ so each Pi keeps its own content.
Uploaded files are NEVER stored as sent - they're opened with Pillow,
size-checked and re-encoded, so only a clean PNG/GIF ends up on disk.
"""

import io
import json
import os
import re
import threading
import time

from PIL import Image, ImageSequence, UnidentifiedImageError

CUSTOM_DIR = os.path.expanduser("~/.scoreboard_custom")
CUSTOM_FILE = os.path.join(CUSTOM_DIR, "custom.json")
IMAGE_STATIC = os.path.join(CUSTOM_DIR, "image.png")
IMAGE_ANIM = os.path.join(CUSTOM_DIR, "image.gif")

MAX_TEXT_LEN = 200
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_SOURCE_PIXELS = 20_000_000
MAX_GIF_FRAMES = 200
MAX_STORED_SIZE = (1024, 256)  # cap on stored image dimensions (w, h)

SIZES = ("small", "medium", "large")
FIT_MODES = ("fit", "fill", "scroll")
COLORS = {
    "White": "#ffffff", "Red": "#ff3030", "Orange": "#ff9a00", "Yellow": "#ffd700",
    "Green": "#22dd55", "Cyan": "#20d8ff", "Blue": "#4d7cff", "Pink": "#ff5fd2",
}
# label -> seconds to show (None = until you change it)
DURATIONS = {
    "Until I change it": None,
    "5 minutes": 5 * 60,
    "30 minutes": 30 * 60,
    "1 hour": 60 * 60,
    "4 hours": 4 * 60 * 60,
}

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_lock = threading.Lock()


def _read_unlocked():
    try:
        with open(CUSTOM_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - missing/corrupt file just means "nothing set"
        return {}


def _write_unlocked(data):
    os.makedirs(CUSTOM_DIR, exist_ok=True)
    tmp = CUSTOM_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, CUSTOM_FILE)  # atomic: the renderer never sees a half-written file


def get_custom():
    with _lock:
        return _read_unlocked()


def version():
    """Changes every time new content is shown, so the renderer can tell
    "same mode, new content" apart and switch immediately."""
    return str(get_custom().get("updated", "0"))


def clean_text(text):
    """Single line, no control characters, no characters outside the basic
    plane (emoji etc. aren't in the panel font and would render as boxes)."""
    text = (text or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = "".join(ch for ch in text if ch.isprintable() and ord(ch) <= 0xFFFF)
    return " ".join(text.split())[:MAX_TEXT_LEN]


def _expiry(duration_seconds):
    return time.time() + duration_seconds if duration_seconds else None


def set_text(text, color, size, duration_seconds, return_mode):
    text = clean_text(text)
    if not text:
        raise ValueError("Type a message first.")
    if not _HEX.match(color or ""):
        color = "#ffffff"
    if size not in SIZES:
        size = "medium"
    with _lock:
        data = _read_unlocked()
        data.update({
            "kind": "text", "text": text, "color": color, "size": size,
            "expires_at": _expiry(duration_seconds), "return_mode": return_mode,
            "updated": time.time(),
        })
        _write_unlocked(data)


def _normalize_image(raw):
    """Validate + re-encode an upload. Returns (bytes, ext, animated)."""
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError("That file is too big (limit 8 MB).")
    Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS
    try:
        img = Image.open(io.BytesIO(raw))
        fmt = (img.format or "").upper()
        if fmt not in ("PNG", "JPEG", "GIF", "WEBP"):
            raise ValueError("Please upload a PNG, JPG, GIF or WebP image.")
        if img.width * img.height > MAX_SOURCE_PIXELS:
            raise ValueError("That image is too large.")
        animated = bool(getattr(img, "is_animated", False)) and getattr(img, "n_frames", 1) > 1
        frames, durations = [], []
        source = ImageSequence.Iterator(img) if animated else [img]
        for i, frame in enumerate(source):
            if i >= MAX_GIF_FRAMES:
                break
            rgba = frame.convert("RGBA")
            rgba.thumbnail(MAX_STORED_SIZE, Image.LANCZOS)
            bg = Image.new("RGB", rgba.size, (0, 0, 0))
            bg.paste(rgba, mask=rgba.split()[3])  # transparency -> black (LEDs off)
            frames.append(bg)
            durations.append(max(int(frame.info.get("duration", 100)), 40))
    except ValueError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError):
        raise ValueError("Couldn't read that image - try a different file.") from None

    out = io.BytesIO()
    if animated and len(frames) > 1:
        frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:],
                       duration=durations, loop=0, disposal=2)
        return out.getvalue(), "gif", True
    frames[0].save(out, format="PNG")
    return out.getvalue(), "png", False


def set_image(raw, fit, duration_seconds, return_mode):
    blob, ext, animated = _normalize_image(raw)
    if fit not in FIT_MODES:
        fit = "fit"
    with _lock:
        os.makedirs(CUSTOM_DIR, exist_ok=True)
        for p in (IMAGE_STATIC, IMAGE_ANIM):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        path = IMAGE_ANIM if ext == "gif" else IMAGE_STATIC
        with open(path, "wb") as f:
            f.write(blob)
        data = _read_unlocked()
        data.update({
            "kind": "image", "image_path": path, "animated": animated, "fit": fit,
            "expires_at": _expiry(duration_seconds), "return_mode": return_mode,
            "updated": time.time(),
        })
        _write_unlocked(data)
    return animated


def is_expired():
    exp = get_custom().get("expires_at")
    return bool(exp) and time.time() >= exp


def get_return_mode():
    return get_custom().get("return_mode") or "auto"


def clear_expiry():
    """Called once the board has switched back, so a later 'custom' show
    doesn't inherit a stale expiry."""
    with _lock:
        data = _read_unlocked()
        data["expires_at"] = None
        _write_unlocked(data)
