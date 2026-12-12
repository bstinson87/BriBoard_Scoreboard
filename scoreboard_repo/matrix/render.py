"""
Turns score data into pixels: builds a wide PIL image per "screen" (one
fantasy league, or one live-sports league), scrolls it across the combined
canvas seamlessly, and overlays a short flash/graphic when pop_alerts()
reports a score change.
"""

import os
import re
import time

from PIL import Image, ImageFont

from matrix.emoji_text import draw_shim as ImageDraw   # ImageDraw that can also draw emoji

from config import (
    DISPLAY_WIDTH,
    DISPLAY_HEIGHT,
    SCROLL_SPEED_PX_PER_FRAME,
    FRAME_DELAY_SECONDS,
    LEAGUE_DWELL_SECONDS,
    ALERT_FLASH_SECONDS,
    ALERT_DURATION_SECONDS,
    ALERT_FRAME_DELAY_SECONDS,
)
import config as _config_for_box
SHOW_BOX_SCORE_FOR_FINALS = getattr(_config_for_box, "SHOW_BOX_SCORE_FOR_FINALS", True)
from matrix.logos import get_logo
from matrix.custom_display import get_content as get_custom_content

LOGO_SIZE = (DISPLAY_HEIGHT, DISPLAY_HEIGHT)

FONT = ImageFont.load_default()

# Slightly larger variants of the default font used for the stacked
# name/score and name/record blocks specifically - the score/record line
# is drawn a size up from the name, for visual emphasis. Newer Pillow
# versions support a size override on the default bitmap font; on an
# older Pillow this call raises, so fall back gracefully.
try:
    NAME_SCORE_FONT = ImageFont.load_default(size=14)
except Exception:  # noqa: BLE001 - older Pillow without size support
    NAME_SCORE_FONT = FONT

try:
    SCORE_FONT = ImageFont.load_default(size=18)
except Exception:  # noqa: BLE001 - older Pillow without size support
    SCORE_FONT = NAME_SCORE_FONT

# Dedicated sizes for the game-time and betting-spread block specifically,
# tuned so their real ink heights (10 and 9) plus 5/3/5 padding add up
# exactly to the panel height.
try:
    TIME_FONT = ImageFont.load_default(size=14)
except Exception:  # noqa: BLE001 - older Pillow without size support
    TIME_FONT = FONT

try:
    SPREAD_FONT = ImageFont.load_default(size=12)
except Exception:  # noqa: BLE001 - older Pillow without size support
    SPREAD_FONT = FONT

# A proper monospace font for the box score's numbers specifically. The
# default bitmap font above is fine for general text, but its individual
# digit glyphs have slightly inconsistent internal bearing (e.g. "1" vs
# "8" aren't padded quite the same), which makes perfectly centering
# every possible number combination impossible with a single constant
# offset - some numbers end up 1-2px off no matter what. A real
# monospace font gives every digit identical width/bearing, eliminating
# that whole category of jitter. DejaVu Sans Mono ships by default on
# Raspberry Pi OS; if it's missing for any reason, fall back to the
# default bitmap font rather than crashing.
_MONO_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dseg/DSEG7Classic-Bold.ttf",
    "/usr/share/fonts/opentype/dseg/DSEG7Classic-Bold.ttf",
    os.path.expanduser("~/Scoreboard/fonts/DSEG7Classic-Bold.ttf"),
]
MONO_FONT = FONT
for _path in _MONO_FONT_CANDIDATES:
    try:
        MONO_FONT = ImageFont.truetype(_path, 9)
        break
    except Exception:  # noqa: BLE001 - keep trying the next candidate, or fall back to FONT
        continue

COLOR_TEXT = (255, 255, 255)
COLOR_FAVORITE = (255, 215, 0)
COLOR_HEADER = (255, 176, 0)
COLOR_ALERT_UP = (0, 220, 90)
COLOR_ALERT_DOWN = (220, 40, 40)
COLOR_BG = (0, 0, 0)


def _text_width(draw, text, font=FONT):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _row_text_y(row_y, row_height, font=FONT):
    """
    Vertical position for text centered in a row, using the font's fixed
    ascent/descent metrics rather than each string's own ink bounding
    box. Different strings (e.g. "21" vs "Purdue") have different actual
    ink extents even at the same font size, so centering each one
    independently by its own bbox can leave them visibly 1px+ apart on
    the same row. Using the font's constant line height instead gives
    every piece of text in a row the same baseline regardless of content.

    +1 correction: the font's reserved descent space (room for letters
    like "g"/"y") sits mostly unused for the all-caps/digit strings this
    app actually draws, which visually pushes text 1px high of true
    center. Measured directly against real hardware photos (11px/13px
    top/bottom split in one row height, 3px/5px in another) - both
    needed exactly this same 1px nudge despite different row heights,
    confirming it's a constant font-metric offset, not proportional to
    row size.
    """
    ascent, descent = font.getmetrics()
    line_h = ascent + descent
    return row_y + (row_height - line_h) // 2 + 1


def _ink_text_y(draw, texts, font, row_height):
    """Top y that vertically centres the real ink of `texts` in a row and
    keeps it fully on the panel (never past the bottom edge), whatever
    the font's own ascent/descent metrics claim."""
    top, bottom = None, None
    for t in texts:
        try:
            _x0, y0, _x1, y1 = draw.textbbox((0, 0), t, font=font)
        except Exception:  # noqa: BLE001
            continue
        top = y0 if top is None else min(top, y0)
        bottom = y1 if bottom is None else max(bottom, y1)
    if top is None:
        return _row_text_y(0, row_height, font)
    y = (row_height - (bottom - top)) // 2 - top
    y = min(y, row_height - bottom)      # bottom of the ink stays on the panel
    return max(y, -top)                  # and so does the top


def _fit_text(draw, text, max_width):
    """
    Truncates `text` with a trailing "…" if it would overflow max_width -
    used for the static (non-scrolling) alert flash frames, which are
    fixed to the panel's actual width and can't grow to fit long content
    the way the scrolling strips do.
    """
    w, _ = _text_width(draw, text)
    if w <= max_width:
        return text
    while text and _text_width(draw, text + "…")[0] > max_width:
        text = text[:-1]
    return text + "…" if text else "…"


def _readable_text_color(bg_rgb):
    """
    Picks black or white text, whichever reads better against `bg_rgb`,
    using standard relative-luminance weighting.
    """
    r, g, b = bg_rgb
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return (0, 0, 0) if luminance > 140 else (255, 255, 255)


def _colors_clash(rgb_a, rgb_b, threshold=110):
    """
    True if two colors are close enough to clash - used to check whether
    a team's own background color is too close to the gold used for the
    box score's winner highlight (e.g. a team whose brand color IS
    gold/yellow), in which case the winner's row should fall back to that
    team's secondary color instead so the gold text stays readable.
    """
    distance = sum((a - b) ** 2 for a, b in zip(rgb_a, rgb_b)) ** 0.5
    return distance < threshold


def _box_score_image(item, away_label, home_label, height=DISPLAY_HEIGHT):
    """
    A compact table for one completed game: a team-name column on the
    left, then one row per team - away on top, home below - split into
    quarter/period columns by thin vertical divider lines rather than a
    labeled header row (fans reading a scoreboard already know
    1st/2nd/3rd/4th/Total order). Each row is filled with that team's
    actual brand color (from ESPN's team data), with text automatically
    switched to black or white for readability. Returned as a standalone
    RGB image sized to its content, dropped into the league strip like a
    big "logo" block. `away_label`/`home_label` are the same
    rank-prefixed names used in the intro line right before this table.
    """
    away_ls = item.get("away_linescores") or []
    home_ls = item.get("home_linescores") or []
    n_periods = max(len(away_ls), len(home_ls))

    away_bg = item.get("away_color") or COLOR_BG
    home_bg = item.get("home_color") or COLOR_BG
    away_text = _readable_text_color(away_bg)
    home_text = _readable_text_color(home_bg)

    # Winner's row gets gold text instead of the normal contrast color -
    # ties (possible in a few sports) get no highlight on either side.
    # If the winner's own background is itself close to gold (a team
    # whose brand color IS gold/yellow), fall back to their secondary
    # color for that row's background so the gold text stays readable.
    if item["away_score"] > item["home_score"]:
        away_text = COLOR_FAVORITE
        if _colors_clash(away_bg, COLOR_FAVORITE) and item.get("away_secondary_color"):
            away_bg = item["away_secondary_color"]
    elif item["home_score"] > item["away_score"]:
        home_text = COLOR_FAVORITE
        if _colors_clash(home_bg, COLOR_FAVORITE) and item.get("home_secondary_color"):
            home_bg = item["home_secondary_color"]

    dummy = Image.new("RGB", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy)
    name_col_w = max(
        _text_width(dummy_draw, away_label)[0], _text_width(dummy_draw, home_label)[0]
    ) + 6

    col_w = 16  # fixed width per period/total column - fits 2-digit scores comfortably
    total_w = name_col_w + col_w * (n_periods + 1) + 2  # +1 Total column, +2 clean right edge

    row_h = height // 2
    img = Image.new("RGB", (total_w, height), COLOR_BG)
    draw = ImageDraw.Draw(img)

    def _centered_in_row(text, col_x, row_y, row_height, fill, width=col_w, font=FONT):
        # Use the font's advance width (how far the cursor moves per
        # character - constant for every glyph in a monospace font),
        # not the tight ink bounding box, which varies slightly per
        # character (e.g. "1" has less visible ink than "8") even in a
        # monospace font - centering on ink bbox made same-length
        # numbers land at inconsistent positions; advance width doesn't.
        w = draw.textlength(text, font=font)
        draw.text((col_x + (width - w) / 2, _row_text_y(row_y, row_height, font=font)), text, font=font, fill=fill)

    # Away row - filled with the away team's color
    draw.rectangle([0, 0, total_w, row_h], fill=away_bg)
    _centered_in_row(away_label, 0, 0, row_h, away_text, width=name_col_w)
    x = name_col_w
    for value in away_ls:
        _centered_in_row(str(value), x, 0, row_h, away_text, font=MONO_FONT)
        x += col_w
    _centered_in_row(str(item["away_score"]), x, 0, row_h, away_text, font=MONO_FONT)

    # Home row - filled with the home team's color
    draw.rectangle([0, row_h, total_w, height], fill=home_bg)
    _centered_in_row(home_label, 0, row_h, height - row_h, home_text, width=name_col_w)
    x = name_col_w
    for value in home_ls:
        _centered_in_row(str(value), x, row_h, height - row_h, home_text, font=MONO_FONT)
        x += col_w
    _centered_in_row(str(item["home_score"]), x, row_h, height - row_h, home_text, font=MONO_FONT)

    # Vertical divider lines: after the name column, between each
    # quarter/period, and before the Total column - each drawn in that
    # half's own readable text color so it stays visible regardless of
    # the team colors on either side.
    for i in range(0, n_periods + 2):
        x = name_col_w + i * col_w
        draw.line([(x, 0), (x, row_h)], fill=away_text, width=1)
        draw.line([(x, row_h), (x, height)], fill=home_text, width=1)

    return img


_reference_height_cache = {}


def _reference_ink_height(font):
    """
    A fixed ink height for `font`, measured against a string containing
    both a capital letter and a descender ("Agy") - used to position the
    SECOND line of a stacked block at a consistent height regardless of
    what the first line's specific text happens to be. Without this, a
    name with a descender (e.g. "Guy", "Bryan") measures taller than one
    without, shifting the line below it down inconsistently from name to
    name - this fixes that by always reserving the same worst-case
    height for line 1, no matter which string is actually drawn there.
    """
    if font not in _reference_height_cache:
        dummy = Image.new("RGB", (10, 10))
        dummy_draw = ImageDraw.Draw(dummy)
        bbox = dummy_draw.textbbox((0, 0), "Agy", font=font)
        _reference_height_cache[font] = bbox[3] - bbox[1]
    return _reference_height_cache[font]


def _time_spread_image(line1, line2, left_margin=14, right_margin=4,
                        font1=FONT, font2=FONT, top_pad=1, line_gap=1, bottom_pad=1, height=None,
                        use_reference_height=True):
    """
    A small two-line block - top line, bottom line - with explicit,
    independently-controllable padding above the first line, between the
    two lines, and below the second line.

    Always renders at the full row height (DISPLAY_HEIGHT) unless
    overridden, with content anchored from the TOP using the padding
    values given - not internally centered. This matters: the shared
    rendering pipeline centers any image shorter than the row height,
    which was adding its own extra space on top of our padding (visible
    as symmetric top/bottom padding much larger than requested). Always
    returning a full-height image makes that outer centering a no-op, so
    our own padding is the only thing determining the visible gaps.

    Padding is measured against each line's actual visible ink (via
    textbbox), not the font's abstract ascent+descent box - that box
    reserves extra invisible space for ascenders/descenders a given
    string may not use, which made explicit padding values land nowhere
    near where they were supposed to when measured directly against real
    hardware output. When `use_reference_height` is True, line 1's
    height uses a fixed reference height (see _reference_ink_height)
    rather than that specific string's own ink height, so line 2 always
    sits at the same vertical position regardless of whether line 1
    happens to contain a descender - needed for fantasy team names
    (user-chosen, can contain any characters). Pass False for content
    that's guaranteed never to have a descender (e.g. all-caps sports
    abbreviations like "KC"), which restores exact per-string sizing -
    mixing in the worst-case reference height there would reserve more
    vertical space than was actually needed and push line 2 (and
    everything after it) further down than the surrounding padding was
    calibrated for.

    Originally built for the time/spread block, where it needs breathing
    room after a full matchup text line - that's what the 14/4 margin
    defaults are tuned for. When this same block sits right next to a
    logo instead (team name/score, name/record), pass smaller margins -
    the logo already provides its own visual separation. `font2` can be
    a larger size than `font1` for visual emphasis on the second line
    (e.g. the score, under a smaller team name).
    """
    if height is None:
        height = DISPLAY_HEIGHT

    dummy = Image.new("RGB", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy)

    bbox1 = dummy_draw.textbbox((0, 0), line1, font=font1)
    w1, top1 = bbox1[2] - bbox1[0], bbox1[1]
    if use_reference_height:
        h1 = _reference_ink_height(font1)
    else:
        h1 = bbox1[3] - bbox1[1]
    bbox2 = dummy_draw.textbbox((0, 0), line2, font=font2)
    w2, top2 = bbox2[2] - bbox2[0], bbox2[1]

    content_w = max(w1, w2)
    width = left_margin + content_w + right_margin

    img = Image.new("RGB", (width, height), COLOR_BG)
    draw = ImageDraw.Draw(img)

    # Anchored from the top of the FULL row height, not centered - so
    # top_pad is the true distance from the row's real top edge.
    y1 = top_pad - top1
    y2 = top_pad + h1 + line_gap - top2
    draw.text((left_margin + (content_w - w1) // 2, y1), line1, font=font1, fill=COLOR_TEXT)
    draw.text((left_margin + (content_w - w2) // 2, y2), line2, font=font2, fill=COLOR_HEADER)
    return img


def _football_icon(size=12, height=DISPLAY_HEIGHT):
    """
    A small hand-drawn football (brown filled ellipse, white laces) -
    drawn with plain PIL shapes rather than a Unicode glyph, since the
    star character used elsewhere for favorites didn't render correctly
    at this size (showed as a garbled placeholder instead of an actual
    star). Shapes drawn directly are guaranteed to render regardless of
    what the font itself supports. Used as a possession indicator next
    to whichever team currently has the ball (NFL/NCAAF only).
    """
    width = size + 4
    img = Image.new("RGB", (width, height), COLOR_BG)
    draw = ImageDraw.Draw(img)

    cx, cy = width // 2, height // 2
    rx, ry = size // 2, size // 3

    football_brown = (139, 69, 19)
    draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=football_brown)
    # Center lace line + a few cross-ticks
    draw.line([(cx - rx // 2, cy), (cx + rx // 2, cy)], fill=(255, 255, 255), width=1)
    for tick_x in range(cx - rx // 2 + 1, cx + rx // 2, 2):
        draw.line([(tick_x, cy - 1), (tick_x, cy + 1)], fill=(255, 255, 255), width=1)

    return img


def _segment_parts(item, is_live):
    """
    Breaks one matchup/game into an ordered list of ("logo", url) and
    ("text", string, color) parts, so build_league_strip can lay out logos
    and text side by side instead of collapsing everything to a text line.
    Favorite-team games (item["favorite"]) render in gold instead of
    white. Ranked teams (item["away_rank"]/["home_rank"]) get a "#N"
    prefix. Completed games with quarter-by-quarter data show a compact
    box-score line (periods + final) instead of just the final score.
    """
    away_score = item["away_score"]
    home_score = item["home_score"]
    score_fmt = "{}" if is_live else "{:.1f}"
    color = COLOR_FAVORITE if item.get("favorite") else COLOR_TEXT
    # No favorite-team star marker - the default bitmap font doesn't
    # render the star glyph properly at this size (showed as a garbled
    # placeholder character instead). Favorites are still distinguished
    # via the gold text color used elsewhere for `color`.
    away_star = ""
    home_star = ""

    away_rank = item.get("away_rank")
    home_rank = item.get("home_rank")
    away_label = f"#{away_rank} {item['away']}" if away_rank else item["away"]
    home_label = f"#{home_rank} {item['home']}" if home_rank else item["home"]

    away_ls = item.get("away_linescores") or []
    home_ls = item.get("home_linescores") or []
    show_box_score = SHOW_BOX_SCORE_FOR_FINALS and is_live and item.get("completed") and away_ls and home_ls

    if show_box_score:
        return [
            ("logo", item.get("away_logo")),
            ("text", f" {away_star}{away_label}  @  ", color),
            ("logo", item.get("home_logo")),
            ("text", f" {home_label}  ", color),
            ("image", _box_score_image(item, away_label, home_label)),
            ("text", "    •    ", COLOR_TEXT),
        ]

    if is_live and item.get("is_pregame"):
        # No score to show yet - stack each team's name above their
        # win-loss record instead (reusing the same 2-line stacking
        # helper used for the time/spread block).
        parts = [
            ("logo", item.get("away_logo")),
            ("image", _time_spread_image(away_label, item.get("away_record") or "", left_margin=2, right_margin=2, font1=NAME_SCORE_FONT, font2=SCORE_FONT, top_pad=3, line_gap=3, bottom_pad=3)),
            ("text", "  @  ", color),
            ("logo", item.get("home_logo")),
            ("image", _time_spread_image(home_label, item.get("home_record") or "", left_margin=2, right_margin=2, font1=NAME_SCORE_FONT, font2=SCORE_FONT, top_pad=3, line_gap=3, bottom_pad=3)),
        ]
        if item.get("status"):
            if item.get("spread"):
                parts.append(("image", _time_spread_image(item["status"], item["spread"], left_margin=2, right_margin=2, top_pad=5, line_gap=3, bottom_pad=5, font1=TIME_FONT, font2=SPREAD_FONT)))
            else:
                parts.append(("text", f"  ({item['status']} )", color))
        parts.append(("text", "    •    ", COLOR_TEXT))
        return parts

    parts = [
        ("logo", item.get("away_logo")),
    ]
    if item.get("away_has_ball"):
        parts.append(("image", _football_icon()))
    parts.append(
        ("image", _time_spread_image(f"{away_star}{away_label}", score_fmt.format(away_score), left_margin=2, right_margin=2, font1=NAME_SCORE_FONT, font2=SCORE_FONT, top_pad=3, line_gap=3, bottom_pad=3, use_reference_height=not is_live))
    )
    parts.append(("text", "  @  ", color))
    parts.append(("logo", item.get("home_logo")))
    if item.get("home_has_ball"):
        parts.append(("image", _football_icon()))
    parts.append(
        ("image", _time_spread_image(f"{home_star}{home_label}", score_fmt.format(home_score), left_margin=2, right_margin=2, font1=NAME_SCORE_FONT, font2=SCORE_FONT, top_pad=3, line_gap=3, bottom_pad=3, use_reference_height=not is_live))
    )
    if is_live and item.get("status"):
        if item.get("spread"):
            parts.append(("image", _time_spread_image(item["status"], item["spread"], left_margin=2, right_margin=2, top_pad=5, line_gap=3, bottom_pad=5, font1=TIME_FONT, font2=SPREAD_FONT)))
        else:
            parts.append(("text", f"  ({item['status']} )", color))
    parts.append(("text", "    •    ", COLOR_TEXT))
    return parts


def build_league_strip(name, items, is_live=False, height=DISPLAY_HEIGHT, logo_url=None, min_width=None):
    """
    Renders one league's header + matchups into a single wide image that
    we'll scroll horizontally, with team logos inline next to each score
    (falls back to text-only if a logo can't be fetched). Favorite teams
    (see config.FAVORITE_TEAMS) are highlighted in gold. If `logo_url` is
    given (the league's own logo, e.g. the NFL shield), it's shown right
    before the league name in the header.
    """
    dummy = Image.new("RGB", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy)

    try:
        from matrix.logos import preload_parallel
        urls = [logo_url] + [v for it in items for k, v in it.items() if k.endswith("_logo") and isinstance(v, str)]
        preload_parallel(urls, LOGO_SIZE)
    except Exception:  # noqa: BLE001 - a prefetch problem must never stop the strip
        pass

    all_parts = [("logo", logo_url), ("text", f"   {name.upper()}  |    ", COLOR_TEXT)]
    for item in items:
        all_parts.extend(_segment_parts(item, is_live))

    # First pass: resolve logos/images and compute total width.
    resolved = []
    total_width = 0
    for part in all_parts:
        if part[0] == "logo":
            value = part[1]
            logo_img = get_logo(value, LOGO_SIZE) if value else None
            if logo_img is not None:
                resolved.append(("logo", logo_img))
                total_width += logo_img.width + 4
            # if no logo, just skip it - the text already has the team name
        elif part[0] == "image":
            value = part[1]
            resolved.append(("image", value))
            total_width += value.width + 4
        else:
            _, value, color = part
            w, _ = _text_width(dummy_draw, value)
            resolved.append(("text", value, color))
            total_width += w

    floor = DISPLAY_WIDTH if min_width is None else min_width
    img = Image.new("RGB", (max(total_width + 20, floor), height), COLOR_BG)
    draw = ImageDraw.Draw(img)

    x = 10
    for part in resolved:
        if part[0] == "logo":
            value = part[1]
            y = (height - value.height) // 2
            img.paste(value, (x, y), value)
            x += value.width + 4
        elif part[0] == "image":
            value = part[1]
            y = (height - value.height) // 2
            img.paste(value, (x, y))
            x += value.width + 4
        else:
            _, value, color = part
            w, _ = _text_width(draw, value)
            draw.text((x, _row_text_y(0, height)), value, font=FONT, fill=color)
            x += w

    return img


def build_race_strip(league, height=DISPLAY_HEIGHT):
    """
    Renders a racing series' leaderboard (position + driver name) as a
    single wide scrolling strip, same pattern as build_league_strip but
    without logos, since driver/position data doesn't include them.
    """
    dummy = Image.new("RGB", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy)

    header = f"  {league['name'].upper()}"
    if league.get("race_status"):
        header += f" - {league['race_status']}"
    header += "  |  "

    entries = league.get("leaderboard", [])
    if not entries:
        text = header + "No leaderboard data available    "
    else:
        driver_bits = "    ".join(f"{d['position']}. {d['driver']}" for d in entries)
        text = header + driver_bits + "    "

    w, _ = _text_width(dummy_draw, text)
    img = Image.new("RGB", (max(w + 20, DISPLAY_WIDTH), height), COLOR_BG)
    draw = ImageDraw.Draw(img)
    draw.text((10, _row_text_y(0, height)), text, font=FONT, fill=COLOR_TEXT)
    return img


def build_matchup_strip(alert, height=DISPLAY_HEIGHT):
    """
    Renders the full matchup for an alert - both teams, both current
    scores, with the team that just scored highlighted in gold and a
    small arrow/delta next to their score. Scrolled (via scroll_image) so
    it's fully visible regardless of team name length or panel width.
    """
    dummy = Image.new("RGB", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy)

    up = alert["delta"] > 0
    arrow = "▲" if up else "▼"
    scored_color = COLOR_ALERT_UP if up else COLOR_ALERT_DOWN

    if alert.get("is_live"):
        scored_score_text = f"{int(alert['new_score'])}"
        opp_score_text = f"{int(alert['opponent_score'])}"
        delta_text = f"{arrow}{int(abs(alert['delta']))}"
    else:
        scored_score_text = f"{alert['new_score']:.1f}"
        opp_score_text = f"{alert['opponent_score']:.1f}"
        delta_text = f"{arrow}{abs(alert['delta']):.1f}"

    parts = [
        ("text", "  SCORE UPDATE  |  ", COLOR_HEADER),
        ("logo", alert.get("logo")),
        ("text", f" {alert['team']} {scored_score_text} {delta_text} ", scored_color),
        ("text", "vs ", COLOR_TEXT),
        ("logo", alert.get("opponent_logo")),
        ("text", f" {alert['opponent']} {opp_score_text}    ", COLOR_TEXT),
    ]
    if alert.get("last_play"):
        parts.append(("text", f"|  {alert['last_play']}    ", COLOR_TEXT))

    resolved = []
    total_width = 0
    for part in parts:
        if part[0] == "logo":
            logo_img = get_logo(part[1], LOGO_SIZE) if part[1] else None
            if logo_img is not None:
                resolved.append(("logo", logo_img))
                total_width += logo_img.width + 4
        else:
            _, value, color = part
            w, _ = _text_width(dummy_draw, value)
            resolved.append(("text", value, color))
            total_width += w

    img = Image.new("RGB", (max(total_width + 20, DISPLAY_WIDTH), height), COLOR_BG)
    draw = ImageDraw.Draw(img)
    text_y = _ink_text_y(draw, [p[1] for p in resolved if p[0] == "text"], FONT, height)

    x = 10
    for part in resolved:
        if part[0] == "logo":
            value = part[1]
            y = (height - value.height) // 2
            img.paste(value, (x, y), value)
            x += value.width + 4
        else:
            _, value, color = part
            w, _ = _text_width(draw, value)
            draw.text((x, text_y), value, font=FONT, fill=color)
            x += w

    return img


def build_alert_overlay(alert, width=DISPLAY_WIDTH, height=DISPLAY_HEIGHT):
    """
    A short full-width "flash" graphic shown the instant a score changes:
    team name, old -> new score, and a colored arrow/bar. Grabs attention
    before show_alert follows up with the full scrolling matchup.
    """
    up = alert["delta"] > 0
    color = COLOR_ALERT_UP if up else COLOR_ALERT_DOWN
    arrow = "▲" if up else "▼"

    img = Image.new("RGB", (width, height), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width - 1, height - 1], outline=color, width=2)

    text_x = 6
    logo_img = get_logo(alert.get("logo"), (height - 8, height - 8))
    if logo_img is not None:
        img.paste(logo_img, (6, 4), logo_img)
        text_x = 6 + logo_img.width + 8

    line1 = f"{alert['team']}"
    if alert.get("is_live"):
        line2 = f"{int(alert['old_score'])} -> {int(alert['new_score'])} {arrow} {int(abs(alert['delta']))}"
    else:
        line2 = f"{alert['old_score']:.1f} -> {alert['new_score']:.1f} {arrow} {abs(alert['delta']):.1f}"

    max_text_width = width - text_x - 4
    line1 = _fit_text(draw, line1, max_text_width)
    line2 = _fit_text(draw, line2, max_text_width)

    y1 = _ink_text_y(draw, [line1], FONT, height // 2)
    y2 = height // 2 + _ink_text_y(draw, [line2], FONT, height - height // 2)
    draw.text((text_x, y1), line1, font=FONT, fill=COLOR_HEADER)
    draw.text((text_x, y2), line2, font=FONT, fill=color)
    return img


def _message_strip(text, height=DISPLAY_HEIGHT):
    """A one-line text strip that scrolls across the panel."""
    probe = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    w, _ = _text_width(probe, text, NAME_SCORE_FONT)
    img = Image.new("RGB", (DISPLAY_WIDTH + w + 40, height), COLOR_BG)
    d = ImageDraw.Draw(img)
    d.text((DISPLAY_WIDTH, _row_text_y(0, height, NAME_SCORE_FONT)), text, font=NAME_SCORE_FONT, fill=COLOR_HEADER)
    return img


def _centered_message(text, width=DISPLAY_WIDTH, height=DISPLAY_HEIGHT):
    """Static text centred on the whole panel (wrapped onto lines if the panel is narrow)."""
    img = Image.new("RGB", (width, height), COLOR_BG)
    d = ImageDraw.Draw(img)
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if cur and _text_width(d, trial)[0] > width - 4:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    line_h = 12
    y = (height - line_h * len(lines)) // 2
    for ln in lines:
        w, _ = _text_width(d, ln)
        d.text(((width - w) // 2, _row_text_y(y, line_h)), ln, font=FONT, fill=COLOR_HEADER)
        y += line_h
    return img


def scroll_image(matrix, canvas, img, min_seconds, poller=None, expected_identity=None, frame_delay=None):
    """
    Scrolls `img` leftward across the matrix canvas, wrapping seamlessly
    (the tail of the image connects back to its head). Always completes a
    whole number of full passes across the image's width - driven by exact
    pixel-step counting rather than elapsed wall-clock time, since per-frame
    render overhead on real hardware means a time-based cutoff drifts short
    and can chop off the tail end of the content.

    If `poller` and `expected_identity` (a (mode, league_filter) tuple) are
    given, the scroll stops early - mid-pass - the moment the poller's
    current (mode, league_filter) no longer matches, so a tap on the touch
    control panel (including switching between individual leagues) takes
    effect immediately instead of waiting for the current scroll to finish.

    `frame_delay` overrides the global FRAME_DELAY_SECONDS for this call -
    used to give alerts a slower, dedicated pace so a single pass is
    usually enough to cover `min_seconds`, avoiding a second lap that can
    look like a mid-sentence cutoff when it ends.
    """
    delay = frame_delay if frame_delay is not None else FRAME_DELAY_SECONDS
    w, h = img.size
    # Pad a duplicate copy so the wrap-around looks continuous.
    wrapped = Image.new("RGB", (w * 2, h))
    wrapped.paste(img, (0, 0))
    wrapped.paste(img, (w, 0))

    steps_per_pass = max(1, -(-w // SCROLL_SPEED_PX_PER_FRAME))  # ceil(w / speed)
    pass_seconds = steps_per_pass * delay
    passes = max(1, -(-min_seconds // pass_seconds))  # ceil(min_seconds / pass_seconds)
    total_steps = int(passes * steps_per_pass)

    offset = 0
    for _ in range(total_steps):
        if poller is not None and (poller.mode, poller.league_filter) != expected_identity:
            break  # mode/league switched - bail out now instead of finishing the pass

        frame = wrapped.crop((offset, 0, offset + DISPLAY_WIDTH, DISPLAY_HEIGHT))
        canvas.SetImage(frame)
        canvas = matrix.SwapOnVSync(canvas)

        offset = (offset + SCROLL_SPEED_PX_PER_FRAME) % w
        time.sleep(delay)

    return canvas


def build_final_overlay(alert, width=DISPLAY_WIDTH, height=DISPLAY_HEIGHT):
    """
    A short full-width "flash" graphic shown the moment a game ends:
    a gold FINAL banner plus the winning team's logo.
    """
    home_won = alert["home_score"] > alert["away_score"]
    winner_logo_url = alert["home_logo"] if home_won else alert["away_logo"]

    img = Image.new("RGB", (width, height), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width - 1, height - 1], outline=COLOR_HEADER, width=2)

    text_x = 6
    logo_img = get_logo(winner_logo_url, (height - 8, height - 8))
    if logo_img is not None:
        img.paste(logo_img, (6, 4), logo_img)
        text_x = 6 + logo_img.width + 8

    draw.text((text_x, 4), "FINAL", font=FONT, fill=COLOR_HEADER)
    max_text_width = width - text_x - 4
    league_line = _fit_text(draw, f"{alert['league']}", max_text_width)
    draw.text((text_x, 16), league_line, font=FONT, fill=COLOR_TEXT)
    return img


def build_final_strip(alert, height=DISPLAY_HEIGHT):
    """
    Scrolls the finished game's full final score - both teams, both
    scores, winner highlighted in gold - so it's fully visible regardless
    of panel width.
    """
    dummy = Image.new("RGB", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy)

    home_won = alert["home_score"] > alert["away_score"]
    away_won = alert["away_score"] > alert["home_score"]
    away_color = COLOR_FAVORITE if away_won else COLOR_TEXT
    home_color = COLOR_FAVORITE if home_won else COLOR_TEXT

    parts = [
        ("text", "  FINAL  |  ", COLOR_HEADER),
        ("logo", alert.get("away_logo")),
        ("text", f" {alert['away']} {alert['away_score']}  @  ", away_color),
        ("logo", alert.get("home_logo")),
        ("text", f" {alert['home']} {alert['home_score']}    ", home_color),
    ]

    resolved = []
    total_width = 0
    for part in parts:
        if part[0] == "logo":
            logo_img = get_logo(part[1], LOGO_SIZE) if part[1] else None
            if logo_img is not None:
                resolved.append(("logo", logo_img))
                total_width += logo_img.width + 4
        else:
            _, value, color = part
            w, _ = _text_width(dummy_draw, value)
            resolved.append(("text", value, color))
            total_width += w

    img = Image.new("RGB", (max(total_width + 20, DISPLAY_WIDTH), height), COLOR_BG)
    draw = ImageDraw.Draw(img)

    x = 10
    for part in resolved:
        if part[0] == "logo":
            value = part[1]
            y = (height - value.height) // 2
            img.paste(value, (x, y), value)
            x += value.width + 4
        else:
            _, value, color = part
            w, _ = _text_width(draw, value)
            draw.text((x, _row_text_y(0, height)), value, font=FONT, fill=color)
            x += w

    return img


def _sleep_unless_changed(seconds, poller, identity):
    """Sleeps in short slices so a tap on the touch panel can cut it short."""
    end = time.time() + seconds
    while time.time() < end:
        if poller is not None and (poller.mode, poller.league_filter) != identity:
            return
        time.sleep(min(0.1, max(0.0, end - time.time())))


def show_alert(matrix, canvas, alert, poller=None):
    """Plays one alert. If `poller` is given, the alert stops early the
    moment the mode/league is changed from the touch panel."""
    identity = (poller.mode, poller.league_filter) if poller is not None else None

    def _changed():
        return poller is not None and (poller.mode, poller.league_filter) != identity

    if alert.get("type") == "final":
        img = build_final_overlay(alert)
        canvas.SetImage(img)
        canvas = matrix.SwapOnVSync(canvas)
        _sleep_unless_changed(ALERT_FLASH_SECONDS, poller, identity)
        if _changed():
            return canvas

        strip = build_final_strip(alert)
        canvas = scroll_image(matrix, canvas, strip, ALERT_DURATION_SECONDS,
                              poller=poller, expected_identity=identity,
                              frame_delay=ALERT_FRAME_DELAY_SECONDS)
        return canvas

    # Quick flash to grab attention...
    img = build_alert_overlay(alert)
    canvas.SetImage(img)
    canvas = matrix.SwapOnVSync(canvas)
    _sleep_unless_changed(ALERT_FLASH_SECONDS, poller, identity)
    if _changed():
        return canvas

    # ...then scroll the full matchup so both teams' current scores are
    # visible regardless of name length or panel width. Uses its own
    # slower pace so a single pass usually covers ALERT_DURATION_SECONDS,
    # avoiding a second lap that can look like a mid-sentence cutoff.
    strip = build_matchup_strip(alert)
    canvas = scroll_image(matrix, canvas, strip, ALERT_DURATION_SECONDS,
                          poller=poller, expected_identity=identity,
                          frame_delay=ALERT_FRAME_DELAY_SECONDS)
    return canvas


def _play_pending_alerts(matrix, canvas, poller):
    """Plays queued alerts one by one. If the mode/league is switched while
    they're playing, the rest of the backlog is discarded (it belonged to
    what you were just looking at)."""
    identity = (poller.mode, poller.league_filter)
    for alert in poller.pop_alerts():
        if (poller.mode, poller.league_filter) != identity:
            break
        canvas = show_alert(matrix, canvas, alert, poller=poller)
    return canvas


def _show_custom(matrix, canvas, poller, snapshot):
    """One pass of the custom message/image screen. Returns quickly (or as
    soon as the mode/content changes) so render_loop re-checks every time."""
    frames, durations, scroll = get_custom_content()
    identity = (snapshot["mode"], snapshot["league_filter"])
    if not frames:
        time.sleep(0.5)
        return canvas

    if scroll:
        return scroll_image(matrix, canvas, frames[0], 1, poller=poller, expected_identity=identity)

    if len(frames) == 1:
        canvas.SetImage(frames[0])
        canvas = matrix.SwapOnVSync(canvas)
        time.sleep(0.25)   # re-send is cheap; keeps mode changes responsive
        return canvas

    for frame, duration in zip(frames, durations):   # animated GIF
        if (poller.mode, poller.league_filter) != identity:
            break
        canvas.SetImage(frame)
        canvas = matrix.SwapOnVSync(canvas)
        time.sleep(duration)
    return canvas


GAME_STATIC_SECONDS = 12   # redraw window before render_loop re-checks the mode


COLOR_DIVIDER = (45, 45, 55)
COLOR_FIELD = (0, 55, 10)


def _scaled(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


import config as _config
# How the team-colour wash behind each score is drawn in single-game mode:
#   "bands"    - three flat steps (default; steady on the panel)
#   "solid"    - one flat tint
#   "gradient" - smooth fade (can shimmer on some panels)
#   "none"     - no wash
WASH_STYLE = getattr(_config, "SINGLE_GAME_BACKGROUND", "bands")

# HUB75 panels shimmer on very dim colours (the pixel is lit only by the
# shortest PWM pulses). A smooth fade passes through every one of those
# levels; snapping channels to a few well-spaced, brighter levels (or off)
# keeps the wash steady.
_DIM_FLOOR = 32
_LEVEL_STEP = 16


def _panel_safe(color, source=None):
    """Snap channels to steady levels. A dark team colour (navy etc.) would
    fall entirely under the floor and vanish, so it's first brightened just
    enough to land on the lowest steady level. (`source` = the team's
    full-strength colour; near-black teams are left dark on purpose.)"""
    top = max(color)
    if source is not None and max(source) >= 40 and 0 < top < _DIM_FLOOR + _LEVEL_STEP:
        color = tuple(int(c * (_DIM_FLOOR + _LEVEL_STEP) / top) for c in color)
    return tuple(0 if c < _DIM_FLOOR else (c // _LEVEL_STEP) * _LEVEL_STEP for c in color)


def _draw_wash(draw, color, x0, x1, fade_right, height, style=None):
    """Team-colour backdrop for one score block. strength is 1 on the logo
    side and 0 towards the centre."""
    style = style or WASH_STYLE
    if not color or style == "none":
        return
    span = max(1, x1 - x0 - 1)
    for i, x in enumerate(range(x0, x1)):
        frac = i / span
        strength = 1 - frac if fade_right else frac
        if style == "gradient":
            col = _scaled(color, 0.34 * strength)
        elif style == "solid":
            col = _panel_safe(_scaled(color, 0.26), color)
        else:  # bands
            k = 0.36 if strength > 0.66 else 0.24 if strength > 0.33 else 0.14
            col = _panel_safe(_scaled(color, k), color)
        if col != (0, 0, 0):
            draw.line([(x, 0), (x, height - 1)], fill=col)


def _draw_field_bar(draw, x0, x1, y0, y1, game, trail=None):
    """Mini football field: end zones in team colours, the ball as a white
    marker, the first-down line in yellow, and the red zone tinted."""
    away_c = game["away"].get("color") or (90, 90, 90)
    home_c = game["home"].get("color") or (90, 90, 90)
    ez = 8
    draw.rectangle([x0, y0, x1, y1], fill=COLOR_FIELD)
    draw.rectangle([x0, y0, x0 + ez - 1, y1], fill=_scaled(away_c, 0.8))
    draw.rectangle([x1 - ez + 1, y0, x1, y1], fill=_scaled(home_c, 0.8))

    field_x0, field_x1 = x0 + ez, x1 - ez
    span = field_x1 - field_x0

    def _x(yards):
        return field_x0 + int(round(span * yards / 100.0))

    for yards in range(10, 100, 10):   # a faint line every 10 yards
        draw.line([(_x(yards), y0), (_x(yards), y1)], fill=(0, 105, 25) if yards == 50 else (0, 85, 18))

    f = game.get("field")
    if not f:
        return
    if game.get("red_zone") and f.get("drive"):
        # the 20 yards in front of the end zone the offense is attacking
        if f["drive"] > 0:
            draw.rectangle([_x(80), y0, field_x1, y1], fill=(95, 15, 15))
        else:
            draw.rectangle([field_x0, y0, _x(20), y1], fill=(95, 15, 15))
    if f.get("first_down") is not None:
        draw.line([(_x(f["first_down"]), y0), (_x(f["first_down"]), y1)], fill=(255, 220, 0))
    if trail:
        # The last play: a bar from where the ball was to where it is now -
        # green for yards gained, red for yards lost.
        tx0, tx1 = sorted((_x(trail["from"]), _x(trail["to"])))
        color = (0, 220, 90) if trail["gain"] else (230, 50, 50)
        draw.rectangle([tx0, y0, max(tx1, tx0 + 1), y1], fill=color)
    bx = _x(f["pos"])
    draw.rectangle([bx - 1, y0 - 1, bx + 1, y1 + 1], fill=(255, 255, 255))


SMALL_DISPLAY_MAX_WIDTH = 128   # narrower than this (a single 64px panel) uses the compact layout
# Digit size for the compact (single-panel) layout. Smaller digits leave more
# room for the logos; raise it (e.g. 10-12) if you'd rather have bigger digits.
SMALL_SCORE_FONT_SIZE = getattr(_config, "SINGLE_GAME_SCORE_FONT_SIZE", 9)
try:
    SMALL_SCORE_FONT = ImageFont.load_default(size=SMALL_SCORE_FONT_SIZE)
except Exception:  # noqa: BLE001 - older Pillow without size support
    SMALL_SCORE_FONT = FONT


def _short_situation(extra):
    """"4th & 7" -> "4&7", "3rd & Goal" -> "3&G": the short form that fits
    next to the clock on a 64px panel."""
    m = re.match(r"^(\d)(?:st|nd|rd|th)\s*&\s*(\w+)", extra or "")
    if not m:
        return extra or ""
    dist = "G" if m.group(2).lower().startswith("goal") else m.group(2)
    return f"{m.group(1)}&{dist}"


def _ink_y(draw, text, font, y0, height):
    """y to draw `text` so its actual ink (not the font's line box) is
    vertically centred in the band y0..y0+height."""
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    return y0 + (height - (bottom - top)) // 2 - top


def _build_game_frame_small(game, phase, flash, width, height):
    """
    Compact single-game screen for a single 64x32 panel - no field bar:

        Q3 1:40  4&7              <- clock + down & distance
        [LOGO] 17    21 [LOGO]    <- big logos, scores in between

    The ball is marked with a tiny football under the score of the team that
    has it. Before kickoff the scores are replaced by "@".

    `phase` alternates the top line between clock and situation only if the
    two don't fit side by side.
    """
    img = Image.new("RGB", (width, height), COLOR_BG)
    draw = ImageDraw.Draw(img)
    flash = flash or {}

    state = game["state"]
    pre, post, live = state == "pre", state == "post", state == "in"
    away, home = game["away"], game["home"]
    margin = 1
    usable = width - 2 * margin

    # --- top line
    status = game["status"] or ""
    situation = _short_situation(game.get("extra")) if (live or pre) else ""
    y_top = _ink_y(draw, "0", FONT, 0, 10)   # measured on a digit so Q's tail doesn't push the line up
    w_status, _ = _text_width(draw, status)
    w_sit, _ = _text_width(draw, situation) if situation else (0, 0)
    gap = 5
    if situation and w_status + gap + w_sit <= usable:
        x = (width - (w_status + gap + w_sit)) // 2
        draw.text((x, y_top), status, font=FONT, fill=COLOR_HEADER)
        draw.text((x + w_status + gap, y_top), situation,
                  font=FONT, fill=(255, 90, 90) if game.get("red_zone") else COLOR_TEXT)
    else:
        text, color = status, COLOR_HEADER
        if situation and phase == 1:
            text, color = situation, COLOR_TEXT
        text = _fit_text(draw, text, usable)
        w, _ = _text_width(draw, text)
        draw.text(((width - w) // 2, y_top), text, font=FONT, fill=color)

    # --- logo score   logo score
    # Each score sits right after its own team's logo. Logos as big as will
    # fit: whatever width the two (small) scores leave over, capped by the
    # height under the top line.
    band_y, band_h = 10, height - 10
    pad, mid_gap = 2, 3            # logo<->score gap, minimum gap between the two scores
    MAX_LOGO = 22

    def _score_text(t):
        return "@" if pre else str(t["score"])

    def _right_edge(text, font):
        # to the glyphs' real right edge, so a right-aligned score never clips
        return draw.textbbox((0, 0), text, font=font)[2]

    def _fit(font):
        wa = _right_edge(_score_text(away), font)
        wh = _right_edge(_score_text(home), font)
        size = (width - wa - wh - mid_gap - 2 * pad - 2) // 2
        return font, wa, wh, min(MAX_LOGO, band_h, size)

    if pre:
        font, wa, wh, logo = SMALL_SCORE_FONT, 0, 0, min(MAX_LOGO, band_h)   # no scores yet: "@" between big logos
    else:
        font, wa, wh, logo = _fit(SMALL_SCORE_FONT)
        logo = max(10, logo)

    def _logo_at(t, x):
        img_ = get_logo(t["logo"], (logo, logo)) if t["logo"] else None
        if img_ is not None:
            img.paste(img_, (x, band_y + (band_h - img_.height) // 2), img_)

    # Away pair hugs the left edge, home pair hugs the right edge; any spare
    # room becomes the gap between the pairs.
    away_logo_x = 0
    away_x = away_logo_x + logo + pad
    home_x = width - wh - 1
    home_logo_x = home_x - pad - logo
    if pre:
        home_logo_x = width - logo              # no scores yet: logos at the edges, "@" between
    _logo_at(away, away_logo_x)
    _logo_at(home, home_logo_x)

    ball_shown = live and (away["has_ball"] or home["has_ball"])

    def _score_y(text):
        # Centred on the logos; nudged up only when the ball marker needs the space below.
        return _ink_y(draw, text or "0", font, band_y, band_h - (6 if ball_shown else 0))

    def _ball_marker(cx):
        y = height - 5
        draw.ellipse([cx - 4, y - 2, cx + 3, y + 2], fill=(139, 69, 19))
        draw.line([(cx - 2, y), (cx + 1, y)], fill=(255, 255, 255))

    if pre:
        draw.text(((width - wa_at(draw, font)) // 2, _ink_y(draw, "@", font, band_y, band_h)), "@", font=font, fill=COLOR_TEXT)
    else:
        away_color = COLOR_FAVORITE if (post and away["score"] > home["score"]) else \
            (COLOR_ALERT_UP if flash.get("away") else COLOR_TEXT)
        home_color = COLOR_FAVORITE if (post and home["score"] > away["score"]) else \
            (COLOR_ALERT_UP if flash.get("home") else COLOR_TEXT)
        # Un-smoothed (1-bit) text: small anti-aliased digits go blurry on an
        # LED matrix, crisp pixels stay readable at 8-9px.
        draw.fontmode = "1"
        draw.text((away_x, _score_y(_score_text(away))), _score_text(away), font=font, fill=away_color)
        draw.text((home_x, _score_y(_score_text(home))), _score_text(home), font=font, fill=home_color)
        draw.fontmode = "L"
        if live and away["has_ball"]:
            _ball_marker(away_x + wa // 2)
        elif live and home["has_ball"]:
            _ball_marker(home_x + wh // 2)
    return img


def wa_at(draw, font):
    return _text_width(draw, "@", font)[0]


def build_game_frame(game, phase=0, flash=None, trail=None, width=DISPLAY_WIDTH, height=DISPLAY_HEIGHT):
    """
    Single-game ("Gamecast") screen, one static 192x32 frame:

        [logo] AWY      clock / period      HOM [logo]
               score    down & distance     score
               ====== field / ball / first down ======

    A team-colour wash frames each side, a mini football field
    tracks the ball and first-down line, timeout pips sit under each team,
    and a score that just changed shows in green (`flash` = {"home": bool,
    "away": bool}). `trail` ({"from", "to", "gain"}) paints the last play on
    the field bar. `phase` (0/1) flips the second centre line between down
    & distance and the ball's field position.
    """
    if width < SMALL_DISPLAY_MAX_WIDTH:
        return _build_game_frame_small(game, phase, flash, width, height)
    if game.get("sport") in ("basketball", "volleyball"):
        return _build_game_frame_basketball(game, phase, flash, width, height)

    img = Image.new("RGB", (width, height), COLOR_BG)
    draw = ImageDraw.Draw(img)

    state = game["state"]
    pre, post, live = state == "pre", state == "post", state == "in"
    away, home = game["away"], game["home"]
    away_won = post and away["score"] > home["score"]
    home_won = post and home["score"] > away["score"]
    flash = flash or {}

    block_w = 36
    away_block_x = 33
    home_block_x = width - 33 - block_w
    compact = live and bool(game.get("extra"))   # clock + down & distance on ONE line, bigger field bar

    # --- background: team-colour wash behind each score block.
    for t, x0, x1, fade_right in ((away, 32, 72, True), (home, width - 72, width - 32, False)):
        _draw_wash(draw, t.get("color"), x0, x1, fade_right, height)

    # --- thin dividers framing the centre column
    div_l, div_r = away_block_x + block_w + 1, home_block_x - 2
    if not compact:
        draw.line([(div_l, 3), (div_l, height - 4)], fill=COLOR_DIVIDER)
        draw.line([(div_r, 3), (div_r, height - 4)], fill=COLOR_DIVIDER)

    def _team(t, logo_x, block_x, won, flashing, outer):
        logo = get_logo(t["logo"], LOGO_SIZE) if t["logo"] else None
        if logo is not None:
            img.paste(logo, (logo_x, (height - logo.height) // 2), logo)

        color = COLOR_FAVORITE if won else (COLOR_ALERT_UP if flashing else COLOR_TEXT)
        abbr = t["abbr"]
        aw, _ = _text_width(draw, abbr)
        has_ball = t["has_ball"] and live and not compact   # compact draws the ball icon by the yard line
        icon_w = 11 if has_ball else 0
        if compact:
            # Pushed to the outer edge so the middle of the top row is free
            # for the clock + down & distance line.
            ax = block_x + 1 if outer == "left" else block_x + block_w - 1 - aw
        else:
            ax = block_x + max(0, (block_w - aw - icon_w) // 2)
        draw.text((ax, _row_text_y(0, 11)), abbr, font=FONT, fill=color)
        if has_ball:
            img.paste(_football_icon(8, 9), (ax + aw + 1, 1))

        # Score (or W-L record before kickoff), in the biggest font that fits.
        value = (t["record"] or "") if pre else str(t["score"])
        font = SCORE_FONT
        if pre or _text_width(draw, value, font)[0] > block_w:
            font = NAME_SCORE_FONT
        if _text_width(draw, value, font)[0] > block_w:
            font = FONT
        vw, _ = _text_width(draw, value, font)
        draw.text((block_x + (block_w - vw) // 2, _row_text_y(9, 20, font)), value, font=font, fill=color)

        # Timeout pips (football gives these) - lit = remaining.
        tos = t.get("timeouts")
        if live and isinstance(tos, int) and 0 <= tos <= 3:
            pip_w, gap = 4, 2
            total = 3 * pip_w + 2 * gap
            px = block_x + (block_w - total) // 2
            for i in range(3):
                col = (255, 200, 60) if i < tos else (50, 50, 50)
                draw.line([(px + i * (pip_w + gap), 0), (px + i * (pip_w + gap) + pip_w - 1, 0)], fill=col)

    _team(away, 0, away_block_x, away_won, flash.get("away"), "left")
    _team(home, width - 32, home_block_x, home_won, flash.get("home"), "right")

    # --- centre column
    if compact:
        _centre_compact(img, draw, game, phase, width, away_block_x + 25, home_block_x + block_w - 25, height)
    else:
        cx0 = away_block_x + block_w + 3
        cx1 = home_block_x - 3
        cw = cx1 - cx0
        line1 = game["status"] or ""
        line2 = game.get("extra") if pre else None
        line1 = _fit_text(draw, line1, cw)
        w1, _ = _text_width(draw, line1)
        if line2:
            line2 = _fit_text(draw, line2, cw)
            w2, _ = _text_width(draw, line2)
            draw.text((cx0 + (cw - w1) // 2, 5), line1, font=FONT, fill=COLOR_HEADER)
            draw.text((cx0 + (cw - w2) // 2, 17), line2, font=FONT, fill=COLOR_TEXT)
        else:
            draw.text((cx0 + (cw - w1) // 2, _row_text_y(0, height)), line1, font=FONT, fill=COLOR_HEADER)

    if live and game.get("field"):
        # Full width between the two logos, along the bottom edge.
        _draw_field_bar(draw, 33, width - 34, height - 5, height - 1, game, trail)
    return img


def _is_crunch_time(game):
    """Last 2 minutes of regulation/overtime in a game within 5 points."""
    if game.get("state") != "in" or game.get("sport") != "basketball":
        return False
    last_period = 2 if game.get("league") == "mens-college-basketball" else 4
    secs = game.get("clock_secs")
    if (game.get("period") or 0) < last_period or secs is None or secs > 120:
        return False
    return abs(game["home"]["score"] - game["away"]["score"]) <= 5


def _countdown_text(start_ts, what="TIP-OFF"):
    secs = int(start_ts - time.time())
    if secs <= 0:
        return what
    if secs >= 24 * 3600:
        return None
    h, rem = divmod(secs, 3600)
    return f"{what} IN {h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"{what} IN {rem // 60}:{rem % 60:02d}"


def _build_game_frame_basketball(game, phase, flash, width, height):
    """Wide basketball screen: big logos, team-colour score blocks, a centre
    clock with the lead underneath, a '+N' pop-up beside a team that just
    scored, a red flashing border in close-game crunch time, and a tip-off
    countdown (with network and spread) before the game."""
    img = Image.new("RGB", (width, height), COLOR_BG)
    draw = ImageDraw.Draw(img)
    state = game["state"]
    pre, post, live = state == "pre", state == "post", state == "in"
    away, home = game["away"], game["home"]
    away_won = post and away["score"] > home["score"]
    home_won = post and home["score"] > away["score"]
    flash = flash or {}
    crunch = _is_crunch_time(game)
    flicker = crunch and phase == 0

    block_w = 36
    away_x = 33
    home_x = width - 33 - block_w
    for t, x0, x1, fade_right in ((away, 32, 72, True), (home, width - 72, width - 32, False)):
        _draw_wash(draw, t.get("color"), x0, x1, fade_right, height)

    def _team(t, logo_x, block_x, won, side):
        logo = get_logo(t["logo"], LOGO_SIZE) if t["logo"] else None
        if logo is not None:
            img.paste(logo, (logo_x, (height - logo.height) // 2), logo)
        flashing = flash.get(side)
        color = COLOR_FAVORITE if won else (COLOR_ALERT_UP if flashing else COLOR_TEXT)
        aw, _ = _text_width(draw, t["abbr"])
        draw.text((block_x + (block_w - aw) // 2, _row_text_y(0, 11)), t["abbr"], font=FONT, fill=color)
        value = (t["record"] or "") if pre else str(t["score"])
        font = SCORE_FONT
        if pre or _text_width(draw, value, font)[0] > block_w:
            font = NAME_SCORE_FONT
        if _text_width(draw, value, font)[0] > block_w:
            font = FONT
        vw, _ = _text_width(draw, value, font)
        draw.text((block_x + (block_w - vw) // 2, _row_text_y(9, 20, font)), value, font=font,
                  fill=(200, 200, 200) if pre else color)

    _team(away, 0, away_x, away_won, "away")
    _team(home, width - 32, home_x, home_won, "home")

    # "+3" pop-up beside the team that just scored (while its score is green)
    for side, t, x_in in (("away", away, away_x + block_w + 3), ("home", home, home_x - 3)):
        d = flash.get(side + "_delta")
        if live and flash.get(side) and d and d > 0 and game.get("sport") == "basketball":
            txt = f"+{d}"
            w, _ = _text_width(draw, txt, NAME_SCORE_FONT)
            draw.text((x_in if side == "away" else x_in - w, _row_text_y(9, 20, NAME_SCORE_FONT)),
                      txt, font=NAME_SCORE_FONT, fill=COLOR_ALERT_UP)

    cx0, cx1 = away_x + block_w + 3, home_x - 3
    cw = cx1 - cx0

    # Team fouls this quarter: 5 pips per team along the top corners of the
    # centre column; all red once that team has 4 (the other team is then
    # in the bonus, which is spelled out on the second line).
    fouls = game.get("fouls") if live else None
    if fouls:
        pip, gap = 3, 2
        span = 5 * pip + 4 * gap
        for side, x_start in (("away", cx0 + 2), ("home", cx1 - 2 - span)):
            n = fouls[side]
            hot = n >= 4
            for i in range(5):
                x = x_start + i * (pip + gap)
                col = ((230, 40, 40) if hot else (235, 235, 235)) if i < n else (55, 55, 55)
                draw.rectangle([x, 3, x + pip - 1, 3 + pip - 1], fill=col)
        for side in ("away", "home"):
            if fouls["bonus_" + side] and not (flash.get(side) and flash.get(side + "_delta")):
                w, _ = _text_width(draw, "BONUS")
                bx = cx0 + 3 if side == "away" else cx1 - 3 - w
                draw.text((bx, 19), "BONUS", font=FONT, fill=COLOR_HEADER)

    def _centred(text, y, font, fill):
        text = _fit_text(draw, text, cw)
        w, _ = _text_width(draw, text, font)
        draw.text((cx0 + (cw - w) // 2, y), text, font=font, fill=fill)

    sets = game.get("set_scores") if game.get("sport") == "volleyball" else None
    if live and game.get("sport") == "volleyball":
        _centred(game["status"] or "", _row_text_y(0, 16, NAME_SCORE_FONT), NAME_SCORE_FONT, COLOR_HEADER)
        if sets:
            _centred("  ".join(f"{a}-{h}" for a, h in sets[-4:]), 19, FONT, COLOR_TEXT)
    elif post and sets:
        _centred(game["status"] or "Final", _row_text_y(0, 16, NAME_SCORE_FONT), NAME_SCORE_FONT, COLOR_HEADER)
        _centred("  ".join(f"{a}-{h}" for a, h in sets[-5:]), 19, FONT, COLOR_TEXT)
    elif live:
        _centred(game["status"] or "", _row_text_y(0, 16, NAME_SCORE_FONT) if not crunch else 2,
                 NAME_SCORE_FONT, (255, 90, 90) if flicker else COLOR_HEADER)
        diff = home["score"] - away["score"]
        if crunch:
            label = "CLOSE GAME" if diff == 0 else f"CLOSE GAME  {(home if diff > 0 else away)['abbr']} +{abs(diff)}"
        elif diff == 0:
            label = "TIED"
        else:
            label = f"{(home if diff > 0 else away)['abbr']} +{abs(diff)}"
        # Leave room for the BONUS words on the second line; shorten the label if it won't fit.
        room = cw - (2 * 44 if fouls and (fouls["bonus_home"] or fouls["bonus_away"]) else 0)
        if crunch and _text_width(draw, label)[0] > room:
            tail = label.split("  ", 1)[1] if "  " in label else ""
            label = " ".join(x for x in ("CLOSE", tail) if x) if _text_width(draw, "CLOSE " + tail)[0] <= room else tail or "CLOSE"
        _centred(label, 19, FONT, COLOR_HEADER if crunch else COLOR_TEXT)
    elif pre:
        what = "FIRST SERVE" if game.get("sport") == "volleyball" else "TIP-OFF"
        cd = _countdown_text(game["start_ts"], what) if game.get("start_ts") else None
        _centred(cd or (game.get("extra") or ""), 0, FONT, COLOR_HEADER)
        when = game["status"] or ""
        if game.get("network"):
            when = f"{when}  {game['network']}"
        _centred(when, 10, FONT, COLOR_TEXT)
        bits = [b for b in (game.get("spread"), f"O/U {game['over_under']}" if game.get("over_under") else None) if b]
        if bits:
            _centred("   ".join(bits), 20, FONT, (170, 170, 170))
    else:
        _centred(game["status"] or "Final", _row_text_y(0, height), FONT, COLOR_HEADER)

    if flicker:
        draw.rectangle([0, 0, width - 1, height - 1], outline=(200, 30, 30))
    return img


def _centre_compact(img, draw, game, phase, width, x0, x1, height):
    """Live game centre: ONE top line with the clock and down & distance
    (gold + white), and the ball's yard line below it with a football
    pointing at whichever team has the ball."""
    avail = x1 - x0
    status = game["status"] or ""
    extra = game.get("extra") or ""
    red = (255, 90, 90) if game.get("red_zone") else COLOR_TEXT

    tight = extra.replace(" & ", "&")   # "4th & 7" -> "4th&7" so more fits on the line
    w_status, _ = _text_width(draw, status)
    w_tight, _ = _text_width(draw, tight)
    y = _row_text_y(0, 11)
    if w_status + 5 + w_tight <= avail:
        x = x0 + (avail - (w_status + 5 + w_tight)) // 2
        draw.text((x, y), status, font=FONT, fill=COLOR_HEADER)
        draw.text((x + w_status + 5, y), tight, font=FONT, fill=red)
    else:
        # Too long to share a line (e.g. "Q4 12:34" + "3rd & Goal") - alternate.
        text, color = (status, COLOR_HEADER) if phase == 0 else (extra, red)
        text = _fit_text(draw, text, avail)
        w, _ = _text_width(draw, text)
        draw.text((x0 + (avail - w) // 2, y), text, font=FONT, fill=color)

    spot = game.get("spot")
    if spot:
        spot = _fit_text(draw, spot, 40)
        w, _ = _text_width(draw, spot)
        icon = _football_icon(8, 9)
        gap = 1
        has_ball_side = "home" if game["home"]["has_ball"] else "away" if game["away"]["has_ball"] else None
        total = w + (icon.width + gap if has_ball_side else 0)
        cx = width // 2
        x = cx - total // 2
        yy = 13
        if has_ball_side == "away":
            img.paste(icon, (x, yy + 1))
            x += icon.width + gap
        draw.text((x, yy), spot, font=FONT, fill=red)
        if has_ball_side == "home":
            img.paste(icon, (x + w + gap, yy + 1))


# Last frame sent to the panel in game mode. The panel keeps showing it, so
# an identical frame doesn't need to be re-sent - re-sending every half
# second (and the Python work around it) is what can show up as flicker.
# Cleared whenever anything else has drawn to the panel.
_game_draw = {"data": None}

_flash_state = {"id": None, "scores": None, "until": {"home": 0.0, "away": 0.0},
                "delta": {"home": 0, "away": 0}}
SCORE_FLASH_SECONDS = 12   # how long a changed score stays green


def _score_flash(game):
    """Which side(s) just scored, judged by comparing against the last frame
    drawn - lets the score turn green the moment it changes, ahead of the
    (debounced) alert."""
    if not game:
        return {}
    now = time.time()
    scores = (game["away"]["score"], game["home"]["score"])
    st = _flash_state
    if st["id"] != game["event_id"]:
        st.update(id=game["event_id"], scores=scores, until={"home": 0.0, "away": 0.0})
    elif st["scores"] != scores:
        if scores[0] != st["scores"][0]:
            st["until"]["away"] = now + SCORE_FLASH_SECONDS
            st["delta"]["away"] = scores[0] - st["scores"][0]
        if scores[1] != st["scores"][1]:
            st["until"]["home"] = now + SCORE_FLASH_SECONDS
            st["delta"]["home"] = scores[1] - st["scores"][1]
        st["scores"] = scores
    out = {side: st["until"][side] > now for side in ("home", "away")}
    for side in ("home", "away"):
        out[side + "_delta"] = st["delta"][side]
    return out


_trail_state = {"id": None, "pos": None, "drive": None, "trail": None, "until": 0.0}
TRAIL_SECONDS = 10   # how long the last play's gain/loss bar stays on the field


def _field_trail(game):
    """If the ball just moved on the same possession, returns the span it
    covered (for the field bar); None once it fades or when possession
    changes (a punt/turnover isn't a 'gain')."""
    st = _trail_state
    f = (game or {}).get("field")
    if not f:
        return None
    now = time.time()
    if st["id"] != game["event_id"]:
        st.update(id=game["event_id"], pos=f["pos"], drive=f["drive"], trail=None, until=0.0)
    elif f["pos"] != st["pos"]:
        if f["drive"] is not None and f["drive"] == st["drive"]:
            gain = (f["pos"] - st["pos"]) * f["drive"] > 0
            st["trail"] = {"from": st["pos"], "to": f["pos"], "gain": gain}
            st["until"] = now + TRAIL_SECONDS
        else:
            st["trail"] = None
        st.update(pos=f["pos"], drive=f["drive"])
    return st["trail"] if st["until"] > now else None


def _show_game(matrix, canvas, poller, snapshot):
    """One cycle of the single-game screen: a live scoreboard frame redrawn
    every half second (so clock, score, down & distance and the ball marker
    follow the poller). Returns early if the mode/game changes or an alert
    is waiting."""
    identity = (snapshot["mode"], snapshot["league_filter"])
    end = time.time() + GAME_STATIC_SECONDS
    while time.time() < end:
        if (poller.mode, poller.league_filter) != identity or poller.alerts:
            return canvas
        game = poller.get_snapshot()["game"]
        flash = _score_flash(game)
        if game is None:
            img = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), COLOR_BG)
            ImageDraw.Draw(img).text((8, _row_text_y(0, DISPLAY_HEIGHT)), "Loading...", font=FONT, fill=COLOR_HEADER)
        else:
            img = build_game_frame(game, phase=int(time.time() // 3) % 2, flash=flash,
                                   trail=_field_trail(game))
        data = img.tobytes()
        if data != _game_draw["data"]:
            canvas.SetImage(img)
            canvas = matrix.SwapOnVSync(canvas)
            _game_draw["data"] = data
        time.sleep(0.5)
    return canvas


def _setup_done():
    try:
        from control import setup as _board_setup
        return _board_setup.is_done()
    except Exception:  # noqa: BLE001 - never block the display on this
        return True


def render_loop(matrix, poller):
    """
    Main render loop: cycles through leagues (fantasy or live, depending on
    poller.mode), scrolling each for LEAGUE_DWELL_SECONDS, and cuts in an
    alert graphic whenever the poller reports a score change.
    """
    canvas = matrix.CreateFrameCanvas()

    # Once per start-up: scroll the control-panel address so nobody has to hunt for the IP.
    if _setup_done():
        try:
            from control import setup as _board_setup
            _addr = _board_setup.address_text()
            if _addr:
                canvas = scroll_image(matrix, canvas, _message_strip(_addr), 0)
        except Exception:  # noqa: BLE001 - never block the display on this
            pass

    while True:
        snapshot = poller.get_snapshot()

        if snapshot["mode"] != "game":
            _game_draw["data"] = None   # something else owns the panel now

        if snapshot["mode"] == "off":
            # Blank the panel and idle, checking every second so turning
            # it back on via the touch panel takes effect promptly.
            blank = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), COLOR_BG)
            canvas.SetImage(blank)
            canvas = matrix.SwapOnVSync(canvas)
            time.sleep(1)
            continue

        if snapshot["mode"] == "custom":
            # Message/image from the control panel takes over the whole
            # display - no score alerts cut in while it's up.
            canvas = _show_custom(matrix, canvas, poller, snapshot)
            continue

        if not _setup_done():
            # Brand-new board: tell whoever is standing there how to finish setup.
            from control import setup as _board_setup
            canvas = scroll_image(matrix, canvas, _message_strip(_board_setup.welcome_text()), 0,
                                  poller=poller, expected_identity=(snapshot["mode"], snapshot["league_filter"]))
            continue

        if snapshot["mode"] == "game":
            # One game, shown in detail. Score/final alerts still cut in.
            if poller.alerts:
                _game_draw["data"] = None   # an alert is about to take over the panel
            canvas = _play_pending_alerts(matrix, canvas, poller)
            canvas = _show_game(matrix, canvas, poller, snapshot)
            continue

        # Alerts take priority - show any that queued up since last check.
        canvas = _play_pending_alerts(matrix, canvas, poller)

        if snapshot["mode"] == "fantasy":
            screens = [
                ("game", lg["name"], lg["matchups"], False, None)
                for lg in snapshot["leagues"] if lg["matchups"]
            ]
        else:
            screens = [
                ("game", lg["name"], lg["games"], True, lg.get("league_logo"))
                for lg in snapshot["live_leagues"] if lg["games"]
            ]
            screens += [
                ("race", lg, None, None, None)
                for lg in snapshot["racing_leagues"] if lg.get("leaderboard")
            ]
            screens += [
                ("rankings", lg, None, None, None)
                for lg in snapshot["rankings_leagues"] if lg.get("leaderboard")
            ]

        if not screens and snapshot.get("favorites_note"):
            # Favorites mode with nothing to show: say so instead of a blank panel.
            current_identity = (snapshot["mode"], snapshot["league_filter"])
            msg = ("Pick your favorite teams in the control panel (Favorite Teams)"
                   if snapshot["favorites_note"] == "nofavorites"
                   else "No games today for your favorite teams")
            canvas = scroll_image(matrix, canvas, _message_strip(msg), 8,
                                  poller=poller, expected_identity=current_identity)
            continue

        if not screens:
            # Nothing to show: say so (centred, not scrolling, so the screen
            # changes the instant data arrives) instead of freezing.
            if not snapshot.get("loaded", True):
                msg = "Loading..."
            elif snapshot["mode"] == "fantasy":
                msg = "No fantasy matchups"
            else:
                msg = "No games right now"
            canvas.SetImage(_centered_message(msg))
            canvas = matrix.SwapOnVSync(canvas)
            time.sleep(0.25)
            continue

        current_identity = (snapshot["mode"], snapshot["league_filter"])

        if snapshot.get("league_filter") == "favorites":
            # Favorites are usually a handful of games spread over several
            # leagues. One continuous strip, scrolled once per pass, flows
            # from game to game and league to league with no repeats or jumps.
            strips = [build_league_strip(p, it, is_live=lv, logo_url=lg, min_width=0)
                      for kind, p, it, lv, lg in screens if kind == "game"]
            if strips:
                total = sum(st.width for st in strips)
                combined = Image.new("RGB", (max(total, DISPLAY_WIDTH), DISPLAY_HEIGHT), COLOR_BG)
                x = 0
                for st in strips:
                    combined.paste(st, (x, 0))
                    x += st.width
                canvas = scroll_image(matrix, canvas, combined, 0,
                                      poller=poller, expected_identity=current_identity)
                continue

        for kind, payload, items, is_live, league_logo in screens:
            # Check alerts between each league too, not just each full loop.
            canvas = _play_pending_alerts(matrix, canvas, poller)

            if kind in ("race", "rankings"):
                strip = build_race_strip(payload)
            else:
                strip = build_league_strip(payload, items, is_live=is_live, logo_url=league_logo)

            canvas = scroll_image(
                matrix, canvas, strip, LEAGUE_DWELL_SECONDS,
                poller=poller, expected_identity=current_identity,
            )

            if (poller.mode, poller.league_filter) != current_identity:
                break  # mode/league changed mid-loop - rebuild screens now
