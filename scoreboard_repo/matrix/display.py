"""
Initializes the RGBMatrix from rpi-rgb-led-matrix as one seamless virtual
canvas spanning all chained/parallel panels.
"""

from rgbmatrix import RGBMatrix, RGBMatrixOptions

from PIL import Image

from config import MATRIX_CONFIG, PARALLEL_AS_STRIP


def create_matrix():
    options = RGBMatrixOptions()
    options.rows = MATRIX_CONFIG["rows"]
    options.cols = MATRIX_CONFIG["cols"]
    options.chain_length = MATRIX_CONFIG["chain_length"]
    options.parallel = MATRIX_CONFIG["parallel"]
    options.hardware_mapping = MATRIX_CONFIG["hardware_mapping"]
    options.gpio_slowdown = MATRIX_CONFIG["gpio_slowdown"]
    options.pwm_bits = MATRIX_CONFIG["pwm_bits"]
    options.brightness = MATRIX_CONFIG["brightness"]
    options.pwm_lsb_nanoseconds = MATRIX_CONFIG["pwm_lsb_nanoseconds"]
    options.led_rgb_sequence = MATRIX_CONFIG["led_rgb_sequence"]
    options.row_address_type = MATRIX_CONFIG["row_address_type"]
    # Reduces flicker; requires running as root without this if disabled.
    options.drop_privileges = False

    matrix = RGBMatrix(options=options)
    if PARALLEL_AS_STRIP and MATRIX_CONFIG["parallel"] > 1:
        return StripMatrix(matrix, MATRIX_CONFIG["parallel"], MATRIX_CONFIG["cols"] * MATRIX_CONFIG["chain_length"],
                           MATRIX_CONFIG["rows"])
    return matrix


def split_strip(img, segments, seg_w, rows):
    """Cut one long (segments*seg_w x rows) strip into `segments` pieces and stack them
    top to bottom: piece 0 -> chain 1, piece 1 -> chain 2, and so on."""
    out = Image.new("RGB", (seg_w, rows * segments))
    for i in range(segments):
        out.paste(img.crop((i * seg_w, 0, (i + 1) * seg_w, rows)), (0, i * rows))
    return out


class _StripCanvas:
    def __init__(self, inner, owner):
        self.inner = inner
        self._owner = owner

    def SetImage(self, img, *args, **kwargs):
        o = self._owner
        if img.mode != "RGB":
            img = img.convert("RGB")
        self.inner.SetImage(split_strip(img, o.segments, o.seg_w, o.rows), *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self.inner, name)


class StripMatrix:
    """Makes parallel chains look like one long strip to the rest of the program."""

    def __init__(self, matrix, segments, seg_w, rows):
        self._m, self.segments, self.seg_w, self.rows = matrix, segments, seg_w, rows

    def CreateFrameCanvas(self):
        return _StripCanvas(self._m.CreateFrameCanvas(), self)

    def SwapOnVSync(self, canvas, *args, **kwargs):
        return _StripCanvas(self._m.SwapOnVSync(canvas.inner, *args, **kwargs), self)

    def __getattr__(self, name):
        return getattr(self._m, name)

    def __setattr__(self, name, value):
        if name in ("_m", "segments", "seg_w", "rows"):
            object.__setattr__(self, name, value)
        else:
            setattr(self._m, name, value)
