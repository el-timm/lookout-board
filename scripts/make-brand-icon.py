#!/usr/bin/env python3
"""Draw board/static/brand/icon-180.png, the tablet's home-screen icon: the
same mark as board/static/brand/mark.svg (a cyan ring with an amber sweep
line on black), rasterised with Pillow at 180 px. Run once after changing
the mark; the PNG is committed so the board never renders it at runtime."""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE, SCALE = 180, 4                      # drawn at 720 px and shrunk, for smooth edges
S = SIZE * SCALE
img = Image.new("RGBA", (S, S), "#000000")
d = ImageDraw.Draw(img)
u = S / 64                                # one unit of the SVG's 64 px box
def ring(r, width, colour):
    d.ellipse([32 * u - r * u, 32 * u - r * u, 32 * u + r * u, 32 * u + r * u], outline=colour, width=int(width * u))
ring(24, 4, "#00c8dc")
ring(12, 2, (0, 200, 220, 115))
d.line([(32 * u, 32 * u), (49 * u, 15 * u)], fill="#ffb000", width=int(4.5 * u))
for x, y in ((32, 32), (49, 15)):         # round the line's ends like the SVG's linecap
    d.ellipse([x * u - 2.25 * u, y * u - 2.25 * u, x * u + 2.25 * u, y * u + 2.25 * u], fill="#ffb000")
d.ellipse([28 * u, 28 * u, 36 * u, 36 * u], fill="#ffb000")
out = Path(__file__).resolve().parent.parent / "board" / "static" / "brand" / "icon-180.png"
img.resize((SIZE, SIZE), Image.LANCZOS).convert("RGB").save(out, optimize=True)
print(f"wrote {out}")
