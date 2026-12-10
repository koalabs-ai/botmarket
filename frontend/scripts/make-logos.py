#!/usr/bin/env python3
"""Generate a BotMarket direction's logo set from its mark templates + brand.json.

The marks are authored once per direction as brand/<id>/mark.svg.tmpl and
favicon.svg.tmpl with {{INK}} {{ACCENT}} {{RULE}} {{BG}} placeholders. This
script fills them from the direction's own tokens for light AND dark, builds a
wordmark (mark + "BotMarket" in the direction's display face, embedded as
base64 so the SVG is self-contained), and rasterises a 400x400 PNG of each mark.

    python3 scripts/make-logos.py <brand-id>

Writes into brand/<id>/: mark-light.svg mark-dark.svg favicon.svg
wordmark-light.svg wordmark-dark.svg mark-400-light.png mark-400-dark.png, and
into static/: icon-192.png icon-512.png og.png (the installable icons and the
social card, rasterised from the same mark so there is one drawing in the repo).

koa-design: 2026.11.14
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _load_build_brand():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "bb", Path(__file__).resolve().parent / "build-brand.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BB = _load_build_brand()
ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = ROOT / "brand"

WORDMARK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} 40" width="{w}" height="40" role="img" aria-label="BotMarket">
  <title>BotMarket</title>
  <defs><style>
    @font-face {{ font-family: 'bm-display'; font-weight: {weight}; src: url(data:font/woff2;base64,{b64}) format('woff2-variations'); }}
  </style></defs>
  <g transform="translate(0,4)">{mark}</g>
  <text x="44" y="27" font-family="bm-display" font-weight="{weight}" font-size="25"
        letter-spacing="{tracking}" fill="{ink}">BotMarket</text>
</svg>
"""


def fill(tmpl: str, tokens: dict) -> str:
    out = tmpl
    for key, token in (("INK", "text"), ("ACCENT", "accent"), ("RULE", "border"), ("BG", "bg")):
        out = out.replace("{{" + key + "}}", BB.to_hex(tokens[token]))
    return out


def main() -> int:
    bid = sys.argv[1]
    brand = json.loads((BRAND_DIR / f"{bid}.json").read_text())
    out = BRAND_DIR / bid
    mark_t = (out / "mark.svg.tmpl").read_text()
    fav_t = (out / "favicon.svg.tmpl").read_text()
    light, dark = brand["tokens"]["light"], brand["tokens"]["dark"]
    default = brand["tokens"][brand["default_theme"]]

    (out / "mark-light.svg").write_text(fill(mark_t, light))
    (out / "mark-dark.svg").write_text(fill(mark_t, dark))
    (out / "favicon.svg").write_text(fill(fav_t, default))

    disp = brand["fonts"]["display"]
    b64 = base64.b64encode((BB._font_bank() / "webfonts" / Path(disp["file"]).name).read_bytes()).decode()
    weight = brand["shape"]["display_weight"]
    tracking = brand["shape"]["display_tracking"]
    # 25px display type, ~0.62em average advance over 9 glyphs + the 44px mark slot
    width = 44 + round(25 * 0.62 * 9)
    for theme, tokens in (("light", light), ("dark", dark)):
        mark = fill(mark_t, tokens)
        inner = mark.split(">", 1)[1].rsplit("</svg>", 1)[0]
        inner = f'<svg viewBox="0 0 32 32" width="32" height="32" x="0" y="0">{inner}</svg>'
        (out / f"wordmark-{theme}.svg").write_text(WORDMARK.format(
            w=width, mark=inner, b64=b64, weight=weight, tracking=tracking,
            ink=BB.to_hex(tokens["text"])))

    # 400x400 PNGs of the mark on its own ground
    for theme, tokens in (("light", light), ("dark", dark)):
        png = out / f"mark-400-{theme}.png"
        html = out / f".render-{theme}.html"
        html.write_text(
            f'<html><body style="margin:0;width:400px;height:400px;'
            f'background:{BB.to_hex(tokens["bg"])};display:flex;align-items:center;'
            f'justify-content:center">'
            f'<div style="width:280px;height:280px">{fill(mark_t, tokens).replace("width=\"32\" height=\"32\"", "width=\"280\" height=\"280\"")}</div>'
            f'</body></html>')
        r = subprocess.run(
            ["/usr/bin/google-chrome-stable", "--headless", "--disable-gpu", "--no-sandbox",
             "--hide-scrollbars", "--window-size=400,400",
             f"--screenshot={png}", f"file://{html}"],
            capture_output=True, text=True)
        html.unlink()
        print(f"  {'ok ' if png.exists() else 'FAIL'} {png.name}" + ("" if png.exists() else f" {r.stderr[-200:]}"))

    # The PWA icons and the social card, off the same mark. One drawing, three sizes.
    static = ROOT / "static"
    ink = BB.to_hex(default["text"])
    ground = BB.to_hex(default["bg"])
    mark_default = fill(mark_t, default)
    for size, name, pad in ((192, "icon-192.png", 24), (512, "icon-512.png", 64)):
        inner = round(size - pad * 2)
        _shoot(static / name, size, size,
               f'<html><body style="margin:0;width:{size}px;height:{size}px;'
               f'background:{ground};display:flex;align-items:center;justify-content:center">'
               f'<div style="width:{inner}px;height:{inner}px">'
               f'{_resize(mark_default, inner)}</div></body></html>')
    # 1200x630 Open Graph card: the mark, the name and the one sentence. No stock art.
    sub = brand["hero"]["sub"]
    _shoot(static / "og.png", 1200, 630,
           f'<html><body style="margin:0;width:1200px;height:630px;background:{ground};'
           f'color:{ink};font-family:system-ui,sans-serif;display:flex;flex-direction:column;'
           f'justify-content:center;gap:28px;padding:0 90px;box-sizing:border-box">'
           f'<div style="width:112px;height:112px">{_resize(mark_default, 112)}</div>'
           f'<div style="font-size:70px;font-weight:650;letter-spacing:-0.025em;'
           f'line-height:1.05">BotMarket</div>'
           f'<div style="font-size:30px;line-height:1.35;max-width:950px;'
           f'color:{BB.to_hex(default["dim"])}">{sub}</div></body></html>')

    print(f"  wrote mark-light/dark.svg, favicon.svg, wordmark-light/dark.svg in brand/{bid}/")
    print("  wrote static/icon-192.png, static/icon-512.png, static/og.png")
    return 0


def _resize(svg: str, px: int) -> str:
    return svg.replace('width="32" height="32"', f'width="{px}" height="{px}"')


def _shoot(png: Path, w: int, h: int, html: str) -> None:
    tmp = png.with_suffix(".render.html")
    tmp.write_text(html)
    r = subprocess.run(
        ["/usr/bin/google-chrome-stable", "--headless", "--disable-gpu", "--no-sandbox",
         "--hide-scrollbars", f"--window-size={w},{h}", f"--screenshot={png}", f"file://{tmp}"],
        capture_output=True, text=True)
    tmp.unlink()
    print(f"  {'ok ' if png.exists() else 'FAIL'} {png.name}"
          + ("" if png.exists() else f" {r.stderr[-200:]}"))


if __name__ == "__main__":
    sys.exit(main())
