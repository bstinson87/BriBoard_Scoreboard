"""
Downloads team/league logo images (from Yahoo/ESPN API responses or ESPN's
public logo CDN), caches them on disk, and resizes them to a fixed tile
size so they drop cleanly into the scroller and alert overlay.

Some ESPN default team logos are served as SVG rather than PNG/JPG - those
are rasterized via cairosvg before PIL can open them.

Logos are fetched lazily and cached in-memory + on-disk, so after the
first poll there's no extra network cost.
"""

import os
import time
import requests
from io import BytesIO
from PIL import Image

try:
    import cairosvg
    _HAS_CAIROSVG = True
except ImportError:
    _HAS_CAIROSVG = False

CACHE_DIR = os.path.expanduser("~/.scoreboard_logo_cache")
os.makedirs(CACHE_DIR, exist_ok=True)

_memory_cache = {}
_failed_until = {}          # (url, size) -> time before which we won't retry a failed fetch
_RETRY_AFTER_SECONDS = 120


def _safe_filename(url: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in url)[-150:] + ".png"


def _open_image_bytes(content: bytes, url: str, size) -> Image.Image:
    """
    Opens raster image bytes with PIL, falling back to rasterizing SVG
    content first if PIL can't identify the format directly.
    """
    try:
        return Image.open(BytesIO(content)).convert("RGBA")
    except Exception:
        looks_like_svg = url.lower().endswith(".svg") or content.lstrip().startswith(b"<")
        if looks_like_svg and _HAS_CAIROSVG:
            png_bytes = cairosvg.svg2png(
                bytestring=content, output_width=size[0] * 2, output_height=size[1] * 2
            )
            return Image.open(BytesIO(png_bytes)).convert("RGBA")
        raise


def _fill_and_crop(img: Image.Image, size) -> Image.Image:
    """
    Scales `img` so it fully COVERS `size` (the larger of width/height
    ratios), then center-crops the overflow - every logo ends up exactly
    `size`, filling it completely. This trades a bit of cropped edge on
    non-square source logos (wordmark-style logos especially) for
    consistent apparent size across the whole set - previously,
    aspect-preserving "fit within" scaling left naturally wide or narrow
    logos looking much smaller than square/circular team emblems.
    """
    scale = max(size[0] / img.width, size[1] / img.height)
    new_w, new_h = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    img = img.resize((new_w, new_h), Image.LANCZOS)

    left = (new_w - size[0]) // 2
    top = (new_h - size[1]) // 2
    return img.crop((left, top, left + size[0], top + size[1]))


def get_logo(url: str, size=(24, 24)) -> Image.Image | None:
    """
    Returns an RGBA PIL Image of the logo at `url`, scaled to fill `size`
    completely (center-cropped, so every logo appears the same visual
    size regardless of its source aspect ratio). Returns None if the
    logo can't be fetched (caller should fall back to text-only
    rendering).
    """
    if not url:
        return None

    cache_key = (url, size)
    if cache_key in _memory_cache:
        return _memory_cache[cache_key]
    if _failed_until.get(cache_key, 0) > time.time():
        return None   # failed recently - retrying on every redraw would stall the display

    disk_path = os.path.join(CACHE_DIR, _safe_filename(url))

    try:
        if os.path.exists(disk_path):
            img = Image.open(disk_path).convert("RGBA")
        else:
            resp = requests.get(url, timeout=6)
            resp.raise_for_status()
            img = _open_image_bytes(resp.content, url, size)
            img.save(disk_path)

        result = _fill_and_crop(img, size)

        _memory_cache[cache_key] = result
        return result
    except Exception as exc:  # noqa: BLE001 - a missing logo shouldn't kill the render loop
        print(f"[logos] failed to fetch {url}: {exc}")
        _failed_until[cache_key] = time.time() + _RETRY_AFTER_SECONDS
        return None


def preload(urls, size=(24, 24)):
    """Optionally warm the cache for a batch of URLs during a poll cycle."""
    for url in urls:
        get_logo(url, size)


def preload_parallel(urls, size=(24, 24), workers=8):
    """Warm the cache for many logos at once. A big league (all of Division I
    is ~100 teams) fetched one at a time can stall the display for a minute."""
    from concurrent.futures import ThreadPoolExecutor
    todo = [u for u in dict.fromkeys(urls) if u and (u, size) not in _memory_cache]
    if len(todo) < 2:
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda u: get_logo(u, size), todo))
