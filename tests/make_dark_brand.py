"""
Generate dark-theme brand images from the light ones.

Every visible pixel becomes white (Moen's reversed wordmark); each pixel keeps
its alpha, so antialiased edges and image sizes are unchanged.

USAGE:
    python tests/make_dark_brand.py   (needs Pillow)
"""

from pathlib import Path

from PIL import Image

BRAND = Path(__file__).parent.parent / "custom_components" / "moen_sump_pump" / "brand"

for name in ("icon.png", "icon@2x.png", "logo.png", "logo@2x.png"):
    src = Image.open(BRAND / name).convert("RGBA")
    alpha = src.getchannel("A")
    dark = Image.new("RGBA", src.size, (255, 255, 255, 0))
    dark.putalpha(alpha)
    out = BRAND / f"dark_{name}"
    dark.save(out, optimize=True)
    print(f"{out.name}: {dark.size[0]}x{dark.size[1]}")
