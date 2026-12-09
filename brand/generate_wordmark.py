"""Gera os arquivos de identidade visual a partir das fontes (texto convertido em curvas)."""
import sys
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.boundsPen import BoundsPen

FONTS = "/home/user/bck/backend/app/assets/fonts/"
MARK = '''<g fill="none" stroke="#D9B66D" stroke-width="6" stroke-linejoin="round" stroke-linecap="square">
      <path d="M19 13 V51"/><path d="M19 13 H33 a8.5 8.5 0 0 1 0 17 H19"/><path d="M19 30 H36 a10.5 10.5 0 0 1 0 21 H19"/>
    </g><rect x="45" y="9" width="7" height="7" fill="#D9B66D"/>'''

def text_path(fontfile, text, size, tracking=0.0):
    f = TTFont(fontfile)
    gs = f.getGlyphSet(); cmap = f.getBestCmap(); upm = f["head"].unitsPerEm
    scale = size / upm
    x = 0; parts = []
    for ch in text:
        gname = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[gname].draw(pen)
        d = pen.getCommands()
        if d:
            parts.append(f'<path transform="translate({x:.2f} 0) scale({scale:.5f} {-scale:.5f})" d="{d}"/>')
        x += gs[gname].width * scale + tracking * size
    width = x - tracking * size
    return "".join(parts), width

def logo(textcolor, path):
    bck, w1 = text_path(FONTS + "Inter-Bold.ttf", "BCK", 30, tracking=0.02)
    fin, w2 = text_path(FONTS + "Inter-Medium.ttf", "FINANCE", 9.5, tracking=0.32)
    W = 64 + 10 + max(w1, w2) + 4
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} 64" width="{W*4:.0f}" height="256" role="img" aria-label="BCK Finance">
  <title>BCK Finance</title>
  {MARK}
  <g fill="{textcolor}" transform="translate(70 37)">{bck}</g>
  <g fill="#D9B66D" transform="translate(71 52)">{fin}</g>
</svg>
'''
    open(path, "w").write(svg)

logo("#F8FAFC", "logo-dark-bg.svg")   # para fundos escuros
logo("#0B111C", "logo-light-bg.svg")  # para fundos claros (documentos impressos)
