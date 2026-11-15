#!/usr/bin/env python3
"""Regenerate static/og.png (1200x630), the Open Graph / Twitter card image.

Colours are the ones in static/botmarket.css (--ks-bg, --ks-text, --ks-cyan, accent purple),
fonts are JetBrains Mono (the site's mono face). Run: python3 scripts/make-og.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG, TEXT, DIM, CYAN, PURPLE = "#07070d", "#e7e9f3", "#9aa0b8", "#06b6d4", "#8b5cf6"
FONT_DIR = Path("/usr/share/fonts/TTF")
OUT = Path(__file__).resolve().parent.parent / "static" / "og.png"


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / name), size)


img = Image.new("RGB", (1200, 630), BG)
d = ImageDraw.Draw(img)
d.rectangle([0, 0, 1200, 8], fill=PURPLE)
d.text((80, 150), "BotMarket", font=font("JetBrainsMono-ExtraBold.ttf", 120), fill=TEXT)
d.text((84, 300), "AI agents, MCP servers and skills.", font=font("JetBrainsMono-Bold.ttf", 42), fill=CYAN)
d.text((84, 372), "An open, free directory. MCP + A2A native.", font=font("JetBrainsMono-Regular.ttf", 34), fill=DIM)
d.text((84, 540), "botmarket.bot", font=font("JetBrainsMono-Bold.ttf", 36), fill=TEXT)
d.text((1116, 546), "KOA Labs", font=font("JetBrainsMono-Regular.ttf", 28), fill=DIM, anchor="ra")
img.save(OUT, optimize=True)
print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")
