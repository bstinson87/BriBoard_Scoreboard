"""
Pixels for the "custom message / image" mode. Kept free of rgbmatrix and
network code so it can be previewed/tested on any computer with Pillow.
"""

import os

from PIL import Image, ImageFont

from matrix.emoji_text import draw_shim as ImageDraw   # ImageDraw that can also draw emoji

from config import DISPLAY_WIDTH, DISPLAY_HEIGHT
from control import custom

_FONT_PIXELS = {"small": None, "medium": 16, "large": 24}
_GAP = 48          # blank space between repeats while a long message scrolls
_MARGIN = 10


def _font(size_name):
    px = _FONT_PIXELS.get(size_name)
    if px:
        try:
            return ImageFont.load_default(size=px)
        except Exception:  # noqa: BLE001 - older Pillow without sized default font
            pass
    return ImageFont.load_default()


def _hex_to_rgb(h):
    h = (h or "#ffffff").lstrip("#")
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 255, 255)


def build_text(data):
    """Returns (image, scroll). Short messages are centered and static;
    long ones become a wide strip for scroll_image()."""
    text = custom.clean_text(data.get("text", ""))
    font = _font(data.get("size", "medium"))
    color = _hex_to_rgb(data.get("color"))
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    bbox = probe.textbbox((0, 0), text or " ", font=font)
    text_w = bbox[2] - bbox[0]
    ref = probe.textbbox((0, 0), "Ag", font=font)           # consistent baseline for any text
    y = (DISPLAY_HEIGHT - (ref[3] - ref[1])) // 2 - ref[1]

    if text_w + 2 * 4 <= DISPLAY_WIDTH:
        img = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0))
        ImageDraw.Draw(img).text(((DISPLAY_WIDTH - text_w) // 2 - bbox[0], y), text, font=font, fill=color)
        return img, False

    width = _MARGIN + text_w + _GAP
    img = Image.new("RGB", (max(width, DISPLAY_WIDTH), DISPLAY_HEIGHT), (0, 0, 0))
    ImageDraw.Draw(img).text((_MARGIN - bbox[0], y), text, font=font, fill=color)
    return img, True


def _resample_for(src_size, dst_size):
    upscaling = dst_size[0] > src_size[0] or dst_size[1] > src_size[1]
    return Image.NEAREST if upscaling else Image.LANCZOS   # crisp pixel art, smooth photos


def _place(frame, fit):
    """Returns (image, scroll) for one source frame."""
    frame = frame.convert("RGB")
    w, h = frame.size
    if fit == "fill":
        return frame.resize((DISPLAY_WIDTH, DISPLAY_HEIGHT), _resample_for(frame.size, (DISPLAY_WIDTH, DISPLAY_HEIGHT))), False

    if fit == "scroll":
        new_w = max(1, round(w * DISPLAY_HEIGHT / h))
        scaled = frame.resize((new_w, DISPLAY_HEIGHT), _resample_for(frame.size, (new_w, DISPLAY_HEIGHT)))
        if new_w > DISPLAY_WIDTH:
            strip = Image.new("RGB", (new_w + _GAP, DISPLAY_HEIGHT), (0, 0, 0))
            strip.paste(scaled, (0, 0))
            return strip, True
        frame, w, h = scaled, new_w, DISPLAY_HEIGHT   # narrow enough - centered below

    scale = min(DISPLAY_WIDTH / w, DISPLAY_HEIGHT / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    if (nw, nh) != frame.size:
        frame = frame.resize((nw, nh), _resample_for(frame.size, (nw, nh)))
    canvas = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0))
    canvas.paste(frame, ((DISPLAY_WIDTH - nw) // 2, (DISPLAY_HEIGHT - nh) // 2))
    return canvas, False


def build_image(data):
    """Returns (frames, durations_seconds, scroll). Animated GIFs always use
    fit/fill (scrolling an animation isn't supported)."""
    path = data.get("image_path")
    if not path or not os.path.exists(path):
        return [], [], False
    fit = data.get("fit", "fit")
    img = Image.open(path)
    if getattr(img, "is_animated", False):
        if fit == "scroll":
            fit = "fit"
        frames, durations = [], []
        for i in range(img.n_frames):
            img.seek(i)
            placed, _ = _place(img.copy(), fit)
            frames.append(placed)
            durations.append(max(img.info.get("duration", 100), 40) / 1000.0)
        return frames, durations, False
    placed, scroll = _place(img, fit)
    return [placed], [0.0], scroll


_cache = {"key": None, "value": None}


def get_content():
    """Cached by content version, so the render loop can call this every
    iteration without re-decoding the image or re-measuring the text."""
    data = custom.get_custom()
    key = (data.get("updated"), DISPLAY_WIDTH, DISPLAY_HEIGHT)
    if _cache["key"] == key:
        return _cache["value"]
    try:
        if data.get("kind") == "image":
            frames, durations, scroll = build_image(data)
        elif data.get("kind") == "text":
            img, scroll = build_text(data)
            frames, durations = [img], [0.0]
        else:
            frames, durations, scroll = [], [], False
    except Exception as exc:  # noqa: BLE001 - a bad file must never take the display down
        print(f"[custom] couldn't build content: {exc}")
        frames, durations, scroll = [], [], False
    value = (frames, durations, scroll)
    _cache["key"], _cache["value"] = key, value
    return value
