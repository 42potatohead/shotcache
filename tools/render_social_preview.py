"""Generate GitHub's 1280×640 social preview from the README wordmark."""
from pathlib import Path

from PIL import Image

assets = Path(__file__).resolve().parents[1] / "docs/assets"
art = Image.open(assets / "banner.png").convert("RGBA")
art = art.resize((1200, 375), Image.Resampling.LANCZOS)
canvas = Image.new("RGB", (1280, 640), "#f7f5ef")
canvas.paste(art, (40, 132), art)
canvas.save(assets / "social-preview.png", optimize=True)
