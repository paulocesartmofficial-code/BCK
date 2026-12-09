"""Gera PNGs (logo, ícones web/PWA, ícones Android, logo dos PDFs) a partir dos SVGs desta pasta.
Uso (máquina de desenvolvimento):  pip install cairosvg fonttools && python brand/generate_assets.py
"""
from pathlib import Path

import cairosvg

B = Path(__file__).resolve().parent
ROOT = B.parent


def png(svg, out, w=None, h=None, bg=None):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cairosvg.svg2png(url=str(B / svg), write_to=str(out), output_width=w, output_height=h, background_color=bg)


# logos transparentes
png("logo-dark-bg.svg", B / "png/logo-dark-bg.png", h=256)
png("logo-light-bg.svg", B / "png/logo-light-bg.png", h=256)
png("logo-mark.svg", B / "png/logo-mark-512.png", 512, 512)
png("app-icon.svg", B / "png/app-icon-512.png", 512, 512)
# backend (PDF/recibos)
png("logo-light-bg.svg", ROOT / "backend/app/assets/logo-light.png", h=160)
png("logo-mark.svg", ROOT / "backend/app/assets/logo-mark.png", 256, 256)
# web / PWA
for s in (32, 180, 192, 512):
    png("app-icon.svg", ROOT / f"web/icons/icon-{s}.png", s, s)
png("app-icon-maskable.svg", ROOT / "web/icons/maskable-512.png", 512, 512)
# Android (ícones legados; o adaptativo usa vetor em res/drawable)
for folder, s in {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}.items():
    png("app-icon.svg", ROOT / f"app/src/main/res/mipmap-{folder}/ic_launcher.png", s, s)
    png("app-icon-round.svg", ROOT / f"app/src/main/res/mipmap-{folder}/ic_launcher_round.png", s, s)
print("ok")
