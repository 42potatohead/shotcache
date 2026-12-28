"""Create a 2:1 GitHub social preview from the code-designed README banner."""
from pathlib import Path
from PIL import Image

assets = Path(__file__).resolve().parents[1] / "docs/assets"
art = Image.open(assets / "banner.png").convert("RGBA")
# Preserve the original proportions, and give the card a consistent safe margin.
art = art.resize((1200, 450), Image.Resampling.LANCZOS)
canvas = Image.new("RGB", (1280, 640), "#0a111c")
canvas.paste(art, (40, 95), art)
canvas.save(assets / "social-preview.png", optimize=True)
