"""HUB75 LED matrix renderer for the Raspberry Pi.

Pushes the same frame the web view shows, through the hzeller
rpi-rgb-led-matrix Python bindings. Untested until the panels arrive.
"""

from __future__ import annotations

from board.config import Config
from board.frame import Composer
from board.tracker import Event


class MatrixRenderer:
    def __init__(self, cfg: Config):
        try:
            from rgbmatrix import RGBMatrix, RGBMatrixOptions  # type: ignore
        except ImportError as e:
            raise SystemExit("rgbmatrix bindings not installed; see docs/BUILD-PLAN.md section 5") from e
        d = cfg.display
        opts = RGBMatrixOptions()
        opts.rows = d.panel_rows
        opts.cols = d.panel_cols
        opts.chain_length = d.chain_length
        opts.brightness = d.brightness
        opts.hardware_mapping = "adafruit-hat"
        self.matrix = RGBMatrix(options=opts)
        self.canvas = self.matrix.CreateFrameCanvas()
        self.composer = Composer(cfg)

    def render(self, events: list[Event], idle: list[dict] | None = None) -> None:
        self.canvas.SetImage(self.composer.compose(events, idle))
        self.canvas = self.matrix.SwapOnVSync(self.canvas)
