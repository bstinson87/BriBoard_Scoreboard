"""
Emoji support for the LED panel text.

The panel's regular text font has no emoji, so a fantasy team name like
"Gridiron Goats 🐐" lost the emoji (or showed an empty box). This module
supplies a drop-in for PIL's ImageDraw whose text()/textbbox()/textlength()
notice emoji, draw them as small colour pictures from the Noto Color Emoji
font, and leave all other text to the normal font. If that font isn't
installed, emoji are quietly left out instead of showing as boxes.

Install the font on the Pi with:  sudo apt install fonts-noto-color-emoji
"""

import glob
import re
import types

from PIL import Image, ImageDraw, ImageFont

_FONT_PATHS = [
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/truetype/noto-color-emoji/NotoColorEmoji.ttf",
    "/usr/share/fonts/opentype/noto/NotoColorEmoji.ttf",
]

# Emoji-presentation characters outside the main emoji block (the block
# 1F300-1FAFF and flag pairs are matched wholesale below).
_BMP_EMOJI = (
    "⌚⌛⏩-⏬⏰⏳◽◾☔☕♈-♓♿⚓⚡"
    "⚪⚫⚽⚾⛄⛅⛎⛔⛪⛲⛳⛵⛺⛽✅"
    "✊✋✨❌❎❓-❕❗➕-➗➰➿⬛⬜⭐⭕"
)
_BASE = f"[\U0001F300-\U0001FAFF{_BMP_EMOJI}]|[©®‼⁉™ℹ☀-➿⬅-⬇](?=️)"
_MOD = "[\U0001F3FB-\U0001F3FF]"
EMOJI_RE = re.compile(
    f"[\U0001F1E6-\U0001F1FF]{{2}}"                       # flags
    f"|(?:{_BASE})(?:{_MOD})?️?(?:‍(?:{_BASE})(?:{_MOD})?️?)*"
)
_STRAY = re.compile("[️‍]")   # leftovers that would otherwise draw as boxes

_font_state = {"font": None, "tried": False}
_image_cache = {}


def _emoji_font():
    if not _font_state["tried"]:
        _font_state["tried"] = True
        for path in _FONT_PATHS + glob.glob("/usr/share/fonts/**/NotoColorEmoji.ttf", recursive=True):
            try:
                _font_state["font"] = ImageFont.truetype(path, 109)   # the only size the colour font offers
                break
            except Exception:  # noqa: BLE001
                continue
    return _font_state["font"]


def _emoji_image(cluster, px):
    key = (cluster, px)
    if key in _image_cache:
        return _image_cache[key]
    img = None
    font = _emoji_font()
    if font is not None:
        try:
            canvas = Image.new("RGBA", (160, 144), (0, 0, 0, 0))
            ImageDraw.ImageDraw(canvas).text((0, 0), cluster, font=font, embedded_color=True)
            box = canvas.getbbox()
            if box:
                glyph = canvas.crop(box)
                scale = px / max(glyph.size)
                size = (max(1, round(glyph.width * scale)), max(1, round(glyph.height * scale)))
                img = glyph.resize(size, Image.LANCZOS)
        except Exception:  # noqa: BLE001 - e.g. Pillow built without PNG/colour-font support
            img = None
    _image_cache[key] = img
    return img


def _runs(text):
    """[(is_emoji, string), ...] in order."""
    out, pos = [], 0
    for m in EMOJI_RE.finditer(text):
        if m.start() > pos:
            out.append((False, text[pos:m.start()]))
        out.append((True, m.group()))
        pos = m.end()
    if pos < len(text):
        out.append((False, text[pos:]))
    return [(e, s if e else _STRAY.sub("", s)) for e, s in out if s]


def _emoji_px(font):
    ascent, _descent = font.getmetrics()
    return max(8, ascent + 1)


class EmojiDraw(ImageDraw.ImageDraw):
    def __init__(self, im, mode=None):
        super().__init__(im, mode)
        self._base_image = im

    @staticmethod
    def _has_emoji(text):
        return isinstance(text, str) and bool(EMOJI_RE.search(text) or _STRAY.search(text))

    def _advance(self, run, font, emoji):
        if not emoji:
            return super().textlength(run, font=font)
        img = _emoji_image(run, _emoji_px(font))
        return img.width + 1 if img is not None else 0

    def textlength(self, text, font=None, *args, **kwargs):
        if font is None or not self._has_emoji(text):
            return super().textlength(text, font=font, *args, **kwargs)
        return sum(self._advance(s, font, e) for e, s in _runs(text))

    def textbbox(self, xy, text, font=None, *args, **kwargs):
        if font is None or not self._has_emoji(text):
            return super().textbbox(xy, text, font=font, *args, **kwargs)
        plain = "".join(s for e, s in _runs(text) if not e) or "Ag"
        x0, y0, _x1, y1 = super().textbbox(xy, plain, font=font)
        width = sum(self._advance(s, font, e) for e, s in _runs(text))
        px = _emoji_px(font)
        ascent, _ = font.getmetrics()
        if any(e for e, _ in _runs(text)):
            top = xy[1] + ascent - px + 1
            y0, y1 = min(y0, top), max(y1, top + px)
        return (int(x0), int(y0), int(x0 + width + 0.999), int(y1))

    def text(self, xy, text, fill=None, font=None, *args, **kwargs):
        if font is None or not self._has_emoji(text):
            return super().text(xy, text, fill=fill, font=font, *args, **kwargs)
        x, y = xy
        ascent, _ = font.getmetrics()
        px = _emoji_px(font)
        for is_emoji, run in _runs(text):
            if is_emoji:
                img = _emoji_image(run, px)
                if img is not None:
                    top = int(y) + ascent - img.height + 1
                    self._base_image.paste(img, (int(x), top), img)
                    x += img.width + 1
            else:
                super().text((x, y), run, fill=fill, font=font, *args, **kwargs)
                x += super().textlength(run, font=font)


def _draw(im, mode=None):
    return EmojiDraw(im, mode)


# Stand-in for PIL's ImageDraw module inside render.py / custom_display.py
# (they only ever call ImageDraw.Draw).
draw_shim = types.SimpleNamespace(Draw=_draw, ImageDraw=EmojiDraw)
