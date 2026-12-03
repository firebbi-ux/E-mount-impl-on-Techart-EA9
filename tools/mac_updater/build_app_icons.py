#!/usr/bin/env python3
"""Render the E9 Lab SVG mark into Windows ICO and macOS iconset assets."""
from pathlib import Path
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PIL import Image

ROOT = Path(__file__).resolve().parent
SVG = ROOT / "assets" / "e9-lab-logo.svg"
OUT = ROOT / "assets" / "generated-icons"
OUT.mkdir(parents=True, exist_ok=True)

app = QGuiApplication.instance() or QGuiApplication(sys.argv)
renderer = QSvgRenderer(str(SVG))
if not renderer.isValid():
    raise SystemExit(f"Invalid SVG logo: {SVG}")

def render_png(size: int, path: Path) -> None:
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    if not image.save(str(path), "PNG"):
        raise RuntimeError(f"Could not save {path}")

sizes = [16, 24, 32, 48, 64, 128, 256, 512, 1024]
pngs = {}
for size in sizes:
    path = OUT / f"e9-lab-{size}.png"
    render_png(size, path)
    pngs[size] = path

ico = Image.open(pngs[1024]).convert("RGBA")
ico.save(ROOT / "assets" / "e9-lab-logo.ico", format="ICO",
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                (128, 128), (256, 256)])

iconset = OUT / "E9Lab.iconset"
iconset.mkdir(exist_ok=True)
mapping = {
    "icon_16x16.png": 16, "icon_16x16@2x.png": 32,
    "icon_32x32.png": 32, "icon_32x32@2x.png": 64,
    "icon_128x128.png": 128, "icon_128x128@2x.png": 256,
    "icon_256x256.png": 256, "icon_256x256@2x.png": 512,
    "icon_512x512.png": 512, "icon_512x512@2x.png": 1024,
}
for name, size in mapping.items():
    target = iconset / name
    Image.open(pngs[size]).save(target, format="PNG")
print(f"Generated Windows ICO and macOS iconset from {SVG}")
