#!/usr/bin/env python3
"""Build web/fonts/nabla.woff2, a one-glyph font holding the nabla sign (U+2207).

    python tools/build_nabla_font.py

The Inter subsets shipped in web/fonts have no nabla and many phones have no font
with one, so the currency sign would show as an empty box. Needs `fonttools` and
`brotli`; they are not runtime dependencies because the built font is committed.
"""
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

EM = 1000
CAP = 727          # Inter's cap height, so the sign stands as tall as the digits
ADVANCE = 700
LEFT, RIGHT = 50, 650
ARM_LEFT, ARM_RIGHT, BAR = 105, 50, 62   # stroke widths, heavy arm on the left like a printed nabla


def nabla() -> tuple[list, list]:
    apex_x = (LEFT + RIGHT) / 2
    half = apex_x - LEFT
    slope = half / CAP                      # horizontal run of an arm per unit of height
    stretch = (half ** 2 + CAP ** 2) ** 0.5 / CAP
    left, right = LEFT + ARM_LEFT * stretch, RIGHT - ARM_RIGHT * stretch
    drop = (right - left) / 2 / slope       # depth of the counter below the top edge
    top = CAP - BAR
    outer = [(LEFT, CAP), (RIGHT, CAP), (apex_x, 0)]
    inner = [(left + BAR * slope, top), ((left + right) / 2, CAP - drop), (right - BAR * slope, top)]
    return [(round(x), round(y)) for x, y in outer], [(round(x), round(y)) for x, y in inner]


def main() -> None:
    pen = TTGlyphPen(None)
    for contour in nabla():
        pen.moveTo(contour[0])
        for point in contour[1:]:
            pen.lineTo(point)
        pen.closePath()
    empty = TTGlyphPen(None).glyph()

    fb = FontBuilder(EM, isTTF=True)
    fb.setupGlyphOrder([".notdef", "nabla"])
    fb.setupCharacterMap({0x2207: "nabla"})
    fb.setupGlyf({".notdef": empty, "nabla": pen.glyph()})
    fb.setupHorizontalMetrics({".notdef": (ADVANCE, 0), "nabla": (ADVANCE, LEFT)})
    fb.setupHorizontalHeader(ascent=969, descent=-242)
    fb.setupNameTable({"familyName": "Nabla Poker Sign", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=969, sTypoDescender=-242, sCapHeight=CAP)
    fb.setupPost()
    fb.font.flavor = "woff2"
    out = Path(__file__).resolve().parent.parent / "web" / "fonts" / "nabla.woff2"
    fb.save(out)
    print(f"{out} written ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
