"""One original background drawing for each colour theme of The International, for tools/gen_scene.py.

Each returns the SVG inside one ``<g class="sc-fx sc-<theme>">``. Only shapes computed here: no Valve artwork, no
pictures, no text. Colours are CSS classes (ui.css), so they follow the theme:

  m-*  filled   l-*  outlined        a accent, ah a light accent, e ember (second colour), h hot ember, w white

The random numbers have a fixed seed for each theme, so the file does not change between runs. Standard library only.
"""
from __future__ import annotations

import math
import random

FAR, NEAR = 'filter="url(#sc-far)"', 'filter="url(#sc-near)"'


def _n(value: float) -> str:
    text = f"{value:.0f}" if abs(value) >= 40 else f"{value:.1f}"     # the picture is 1600 wide: whole numbers do
    return text[:-2] if text.endswith(".0") else text


def _line(points) -> str:
    return "M" + "L".join(f"{_n(x)} {_n(y)}" for x, y in points)


def _closed(points) -> str:
    return _line(points) + "Z"


def _smooth(points) -> str:
    """A soft curve through ``points`` (Catmull-Rom written as cubic Beziers)."""
    out = [f"M{_n(points[0][0])} {_n(points[0][1])}"]
    for i in range(len(points) - 1):
        p0, p1 = points[max(0, i - 1)], points[i]
        p2, p3 = points[i + 1], points[min(len(points) - 1, i + 2)]
        out.append("C" + " ".join(f"{_n(x)} {_n(y)}" for x, y in (
            (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6),
            (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6), p2)))
    return "".join(out)


def _path(d: str, cls: str, opacity: float, extra: str = "") -> str:
    return f'<path class="{cls}" opacity="{_n2(opacity)}"{" " + extra if extra else ""} d="{d}"/>'


def _stroke(d: str, cls: str, width: float, opacity: float, extra: str = "") -> str:
    return _path(d, cls, opacity, f'stroke-width="{_n(width)}"' + (" " + extra if extra else ""))


def _dot(x: float, y: float, r: float, cls: str, opacity: float, extra: str = "") -> str:
    return (f'<circle class="{cls}" cx="{_n(x)}" cy="{_n(y)}" r="{_n(r)}" opacity="{_n2(opacity)}"'
            f'{" " + extra if extra else ""}/>')


def _n2(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _specks(dots) -> list:
    """Many small dots, ``(x, y, radius, "a"|"ah"|"e"|"h"|"w", opacity)``, as few paths."""
    groups: dict = {}
    for x, y, r, colour, opacity in dots:
        key = (colour, max(1, round(r * 2)), min(9, max(2, round(opacity * 10))))
        groups.setdefault(key, []).append(f"M{_n(x)} {_n(y)}h0")
    return [_stroke("".join(d), f"l-{colour}", width, strength / 10) for (colour, width, strength), d in sorted(groups.items())]


def _layers(d: str, *layers) -> list:
    """One long line drawn several times, ``(class, width, opacity, extra)``."""
    return [_stroke(d, cls, width, opacity, extra) for cls, width, opacity, extra in layers]


def _halo(x: float, y: float, r: float) -> str:
    return f'<circle fill="url(#sc-halo)" cx="{_n(x)}" cy="{_n(y)}" r="{_n(r)}"/>'


def _glint(x: float, y: float, r: float, cls: str, opacity: float) -> str:
    """A four-pointed sparkle."""
    s = r * .13
    return _path(_closed([(x, y - r), (x + s, y - s), (x + r, y), (x + s, y + s), (x, y + r), (x - s, y + s),
                          (x - r, y), (x - s, y - s)]), cls, opacity)


def _cloud(rng, x: float, y: float, spread: float, size: float, count: int, cls: str, opacity: float) -> str:
    puffs = "".join(_dot(x + rng.uniform(-spread, spread), y + rng.uniform(-spread * .28, spread * .28),
                         size * rng.uniform(.55, 1.15), cls, 1) for _ in range(count))
    return f'<g opacity="{_n2(opacity)}" {FAR}>{puffs}</g>'


# --------------------------------------------------------------------------- TI2: a current of light
def ti2(rng) -> list:
    out = []
    cx, cy = 1120.0, 660.0
    for i in range(30):
        start, sweep = rng.uniform(0, math.tau), rng.uniform(1.3, 3.0)
        radius = rng.uniform(70, 600)
        points = []
        for step in range(7):
            t = step / 6
            angle = start + sweep * t
            r = radius * (1 + .34 * t) + rng.uniform(-28, 28)
            points.append((cx + r * math.cos(angle), cy + r * .56 * math.sin(angle)))
        d = _smooth(points)
        if i % 6 == 0:
            out.append(_stroke(d, "l-e", rng.uniform(34, 58), .72, FAR))
        out.append(_stroke(d, "l-h", rng.uniform(1.4, 4.2), rng.uniform(.36, .86)))
        if i % 5 == 0:
            out.append(_stroke(d, "l-w", .7, .28))
    out += _specks([(rng.uniform(820, 1560), rng.uniform(260, 960), rng.uniform(.9, 2.6), "a", rng.uniform(.35, .85))
                    for _ in range(26)])                   # warm motes, the second colour
    out.append(_dot(cx, cy - 30, 84, "m-a", .42, FAR))
    out.append(_halo(cx, cy - 40, 250))
    return out


# --------------------------------------------------------------------------- TI3: rings in green smoke
def ti3(rng) -> list:
    out = []
    rings = [(1380, 250, 190), (1520, 430, 130), (1230, 150, 110), (1450, 760, 230), (1180, 880, 150),
             (990, 990, 120), (1590, 120, 150), (1050, 660, 80), (1300, 560, 62), (700, 1010, 170), (1530, 960, 90)]
    for x, y, r in rings:
        out.append(f'<circle fill="url(#sc-bubble)" cx="{x}" cy="{y}" r="{r}"/>')
        out.append(_dot(x, y, r, "l-h", .34, 'stroke-width="1.6"'))
        out.append(_dot(x + rng.uniform(-9, 9), y + rng.uniform(-9, 9), r * .82, "l-e", .55, 'stroke-width="3"'))
        a = rng.uniform(0, math.tau)                        # a silver glint on each ring
        arc = [(x + r * math.cos(a + k * .16), y + r * math.sin(a + k * .16)) for k in range(7)]
        out.append(_stroke(_smooth(arc), "l-ah", 2.2, .6))
    out += _specks([(rng.uniform(880, 1570), rng.uniform(80, 960), rng.uniform(.7, 2), "ah", rng.uniform(.2, .6))
                    for _ in range(40)])
    return out


# --------------------------------------------------------------------------- TI4: a purple storm
def ti4(rng) -> list:
    out = []
    for x, y, spread, size, count, cls, opacity in (
            (1420, 190, 190, 92, 13, "m-e", .62), (1530, 520, 110, 110, 10, "m-e", .55),
            (1300, 950, 330, 118, 18, "m-e", .66), (800, 1030, 330, 96, 16, "m-e", .5),
            (1470, 820, 160, 96, 11, "m-h", .36), (1210, 120, 140, 62, 9, "m-h", .3),
            (1060, 940, 230, 58, 12, "m-h", .26), (1500, 150, 90, 46, 7, "m-ah", .2), (1180, 900, 180, 40, 9, "m-ah", .14)):
        out.append(_cloud(rng, x, y, spread, size, count, cls, opacity))
    for spine in ([(1470, 210), (1420, 320), (1450, 340), (1372, 470), (1398, 486), (1318, 640)],
                  [(1420, 320), (1366, 356), (1372, 392), (1312, 430)],
                  [(1372, 470), (1408, 548), (1392, 576), (1420, 646)]):
        d = _line(spine)
        out.append(_stroke(d, "l-h", 9, .5, NEAR))
        out.append(_stroke(d, "l-ah", 1.6, .72))
    out.append(_halo(1372, 470, 170))
    return out


# --------------------------------------------------------------------------- TI5: golden light
def ti5(rng) -> list:
    sx, sy = 1340.0, 110.0
    out = [f'<defs><radialGradient id="sc-rays" gradientUnits="userSpaceOnUse" cx="{_n(sx)}" cy="{_n(sy)}" r="1080">'
           '<stop offset="0" class="s-ray"/><stop offset="1" class="s-ray-end"/></radialGradient></defs>']
    rays = []
    for i in range(24):
        a = math.radians(i * 15 + rng.uniform(-4, 4))
        half = math.radians(rng.uniform(1.0, 3.2))
        length = rng.uniform(420, 1180)
        rays.append(_closed([(sx, sy), (sx + length * math.cos(a - half), sy + length * math.sin(a - half)),
                             (sx + length * math.cos(a + half), sy + length * math.sin(a + half))]))
    out.append(f'<path fill="url(#sc-rays)" {NEAR} d="{"".join(rays)}"/>')
    out.append(_halo(sx, sy, 330))
    out.append(_dot(sx, sy, 70, "m-ah", .55, FAR))
    for i, (width, opacity) in enumerate(((3.2, .62), (1.4, .7), (1.0, .5), (2.0, .4), (.8, .55))):
        lift = i * 26
        d = _smooth([(560, 1010 - lift * .3), (820, 902 - lift), (1080, 918 - lift * .7), (1330, 812 - lift),
                     (1640, 660 - lift * 1.3)])
        out.append(_stroke(d, "l-a" if i % 2 else "l-ah", width, opacity))
    for x, y, r in ((1130, 890, 340), (1500, 700, 210)):
        out.append(f'<ellipse class="l-h" cx="{x}" cy="{y}" rx="{r}" ry="{r * .22:.0f}" stroke-width="1.2" opacity=".3"/>')
    out += _specks([(rng.triangular(700, 1600, 1360), rng.uniform(40, 980), rng.uniform(.6, 2.1), "ah", rng.uniform(.2, .8))
                    for _ in range(130)])
    for x, y, r in ((1340, 110, 62), (1490, 342, 20), (1140, 236, 14), (1400, 786, 18)):
        out.append(_glint(x, y, r, "m-w", .72))
    return out


# --------------------------------------------------------------------------- TI8: emerald crystals
def _crystal(x, y, height, width, lean, rng) -> list:
    """A pointed prism standing on (x, y), leaning ``lean`` radians."""
    def at(u, v):                                            # u across, v up the crystal's own axis
        return x + u * math.cos(lean) + v * math.sin(lean), y + u * math.sin(lean) - v * math.cos(lean)
    w, h = width / 2, height
    neck = h * rng.uniform(.74, .84)
    ridge = rng.uniform(-.25, .25) * w
    left = [at(-w, 0), at(-w * .92, neck), at(ridge, h), at(ridge, 0)]
    right = [at(ridge, 0), at(ridge, h), at(w * .92, neck * rng.uniform(.94, 1.04)), at(w, 0)]
    return [_path(_closed(left), "m-e", .82), _path(_closed(right), "m-h", .36),
            _stroke(_line([left[0], left[1], left[2], right[2], right[3]]), "l-ah", 1.4, .66),
            _stroke(_line([at(ridge, 0), at(ridge, h)]), "l-ah", .9, .42)]


def ti8(rng) -> list:
    out = [_dot(1390, 940, 260, "m-h", .3, FAR), _dot(1590, 470, 150, "m-h", .2, FAR), _dot(760, 1040, 170, "m-h", .18, FAR)]
    for x, y, height, width, lean in (
            (1300, 1040, 330, 96, -.34), (1470, 1050, 300, 90, .2), (1385, 1060, 470, 128, -.02),
            (1555, 1040, 210, 80, .48), (1230, 1040, 180, 72, -.62), (1335, 1055, 170, 70, .3),
            (1085, 1040, 210, 66, -.12), (1020, 1045, 130, 52, -.5), (1140, 1050, 140, 56, .34),
            (1650, 560, 230, 70, -1.3), (1645, 470, 170, 56, -1.05), (1650, 640, 150, 52, -1.62),
            (640, 1045, 150, 52, -.2), (700, 1050, 95, 40, .42), (585, 1050, 90, 38, -.6),
            (1620, 40, 190, 62, -2.3), (1540, -10, 140, 50, -2.75)):
        out.extend(_crystal(x, y, height, width, lean, rng))
    for x, y, r in ((1384, 592, 26), (1262, 746, 16), (1508, 772, 14), (1456, 410, 12), (1092, 830, 12)):
        out.append(_glint(x, y, r, "m-ah", .8))
    out += _specks([(rng.uniform(860, 1580), rng.uniform(300, 920), rng.uniform(.7, 1.9), "ah", rng.uniform(.2, .6))
                    for _ in range(46)])
    return out


# --------------------------------------------------------------------------- TI9: a night garden
def _petal(x, y, length, angle, cls, opacity, wide=.52) -> str:
    def at(u, v):
        return (x + u * math.cos(angle) - v * math.sin(angle), y + u * math.sin(angle) + v * math.cos(angle))
    w = length * wide
    a, b, c, d, tip = at(length * .2, -w), at(length * .78, -w * .8), at(length * .78, w * .8), at(length * .2, w), at(length, 0)
    text = lambda p: f"{_n(p[0])} {_n(p[1])}"
    return _path(f"M{_n(x)} {_n(y)}C{text(a)} {text(b)} {text(tip)}C{text(c)} {text(d)} {_n(x)} {_n(y)}Z", cls, opacity)


def ti9(rng) -> list:
    out = [_dot(1400, 830, 240, "m-e", .5, FAR)]
    for x, y, length, angle in ((1520, 900, 190, -2.5), (1430, 990, 170, -1.9), (1290, 1010, 150, -2.3),
                                (1580, 760, 170, -2.9), (1190, 1030, 130, -1.3), (1600, 640, 120, 3.0),
                                (1350, 930, 140, -.7), (900, 1040, 130, -1.9), (820, 1050, 100, -2.6)):
        out.append(_petal(x, y, length, angle, "m-e", .72, .3))
        out.append(_stroke(_line([(x, y), (x + length * .9 * math.cos(angle), y + length * .9 * math.sin(angle))]),
                           "l-h", 1.2, .5))
    for x, y, size in ((1430, 862, 92), (1310, 962, 62), (1535, 735, 56), (1196, 990, 38), (1500, 968, 44),
                       (1385, 758, 30), (1090, 1004, 30), (862, 990, 40), (1568, 610, 30), (1256, 876, 24)):
        turn = rng.uniform(0, math.tau)
        for k in range(5):
            out.append(_petal(x, y, size, turn + k * math.tau / 5, "m-h", .72))
            out.append(_petal(x, y, size * .62, turn + k * math.tau / 5 + .1, "m-a", .5, .34))
        out.append(_dot(x, y, size * .15, "m-ah", .95))
    for _ in range(38):                                      # fireflies
        x, y = rng.triangular(640, 1600, 1360), rng.uniform(140, 940)
        r = rng.uniform(1, 2.8)
        out.append(_halo(x, y, r * 6))
        out.append(_dot(x, y, r, "m-ah", rng.uniform(.5, .95)))
    out.append(_stroke(_smooth([(1620, 40), (1470, 90), (1400, 200), (1430, 300)]), "l-e", 12, .7))
    out.append(_stroke(_smooth([(1500, 80), (1440, 40), (1360, 50), (1300, 110)]), "l-e", 7, .6))
    return out


# --------------------------------------------------------------------------- TI10: silver clouds, gold dust
def ti10(rng) -> list:
    out = []
    for x, y, spread, size, count, cls, opacity in (
            (1450, 130, 210, 100, 15, "m-w", .17), (1540, 420, 100, 100, 10, "m-w", .12),
            (1120, 70, 190, 70, 11, "m-w", .1), (1360, 960, 300, 110, 16, "m-w", .13),
            (860, 1040, 300, 92, 13, "m-e", .55), (1500, 760, 130, 96, 9, "m-e", .5),
            (1270, 180, 130, 56, 9, "m-w", .11)):
        out.append(_cloud(rng, x, y, spread, size, count, cls, opacity))
    out.append(_halo(1360, 250, 250))
    band = [(720, 1020), (1000, 830), (1110, 620), (1300, 500), (1330, 330), (1500, 70)]
    dust = []
    for _ in range(300):
        i = rng.randrange(len(band) - 1)
        t = rng.random()
        x = band[i][0] + (band[i + 1][0] - band[i][0]) * t + rng.gauss(0, 46)
        y = band[i][1] + (band[i + 1][1] - band[i][1]) * t + rng.gauss(0, 30)
        dust.append((x, y, rng.triangular(.5, 3.4, .9), "a" if rng.random() < .7 else "ah", rng.uniform(.3, .95)))
    out += _specks(dust)
    for x, y, r in ((1360, 250, 58), (1142, 606, 30), (1462, 128, 22), (950, 872, 24), (1262, 468, 16), (1548, 520, 18)):
        out.append(_glint(x, y, r, "m-ah", .92))
    return out


# --------------------------------------------------------------------------- TI11: cracked rock over lava
def ti11(rng) -> list:
    out = [_dot(1360, 820, 280, "m-e", .5, FAR), _dot(1520, 240, 170, "m-e", .36, FAR)]
    cols, rows = 8, 7
    grid = {(c, r): (640 + c * 150 + rng.uniform(-55, 55), 20 + r * 176 + rng.uniform(-60, 60))
            for c in range(cols) for r in range(rows)}
    main, fine = [], []
    for (c, r), a in grid.items():
        for other in ((c + 1, r), (c, r + 1)):
            b = grid.get(other)
            if b is None:
                continue
            # fewer and thinner cracks away from the lower right, where the heat is
            heat = max(0.0, min(1.0, ((a[0] + b[0]) / 2 - 720) / 760 + ((a[1] + b[1]) / 2 - 560) / 900))
            if rng.random() > .2 + heat * .72:
                continue
            points = [a]
            for k in (1, 2, 3):
                t = k / 4
                points.append((a[0] + (b[0] - a[0]) * t + rng.uniform(-17, 17), a[1] + (b[1] - a[1]) * t + rng.uniform(-17, 17)))
            points.append(b)
            (main if heat > .45 else fine).append(_line(points))
    out += _layers("".join(main), ("l-e", 22, .55, NEAR), ("l-h", 6, .8, ""), ("l-a", 1.8, .9, ""))
    out += _layers("".join(fine), ("l-e", 7, .6, ""), ("l-h", 1.5, .55, ""))
    out += _specks([(rng.triangular(700, 1600, 1380), rng.triangular(60, 1000, 880), rng.triangular(.6, 3.4, 1),
                     "a" if rng.random() < .6 else "h", rng.uniform(.35, .95)) for _ in range(90)])   # embers
    return out


# --------------------------------------------------------------------------- TI12: a stained-glass window
def _arch(x: float, top: float, width: float, bottom: float) -> str:
    """A pointed (gothic) arch from (x - width/2, bottom) over the apex (x, top)."""
    half = width / 2
    spring = top + width * .72
    return (f"M{_n(x - half)} {_n(bottom)}V{_n(spring)}C{_n(x - half)} {_n(spring - width * .4)} {_n(x - half * .42)} "
            f"{_n(top + width * .1)} {_n(x)} {_n(top)}C{_n(x + half * .42)} {_n(top + width * .1)} {_n(x + half)} "
            f"{_n(spring - width * .4)} {_n(x + half)} {_n(spring)}V{_n(bottom)}Z")


def ti12(rng) -> list:
    cx = 1290.0
    out = [_dot(cx, 470, 270, "m-ah", .22, FAR), _path(_arch(cx, 50, 560, 1060), "m-e", .14)]
    fills = ("m-a", "m-e", "m-h", "m-e", "m-a")
    for i, cls in enumerate(fills):                           # the five tall lights
        x = cx + (i - 2) * 100
        top = 585 + abs(i - 2) * 26
        out.append(_path(_arch(x, top, 82, 1060), cls, .4))
        out.append(_stroke(_arch(x, top, 82, 1060), "l-ah", 2.2, .72))
        out.append(_stroke(_arch(x, top + 30, 56, 1060), "l-ah", 1, .42))
        for y in range(int(top) + 130, 1040, 84):
            out.append(_stroke(_line([(x - 41, y), (x, y - 26), (x + 41, y)]), "l-ah", 1.2, .5))
    wy, radius = 370.0, 172.0                                 # the rose window
    for k in range(12):
        a, b = math.tau * k / 12, math.tau * (k + 1) / 12
        wedge = (f"M{_n(cx + 52 * math.cos(a))} {_n(wy + 52 * math.sin(a))}"
                 f"L{_n(cx + radius * math.cos(a))} {_n(wy + radius * math.sin(a))}"
                 f"A{_n(radius)} {_n(radius)} 0 0 1 {_n(cx + radius * math.cos(b))} {_n(wy + radius * math.sin(b))}"
                 f"L{_n(cx + 52 * math.cos(b))} {_n(wy + 52 * math.sin(b))}Z")
        out.append(_path(wedge, ("m-a", "m-e", "m-h")[k % 3], .36 if k % 3 else .28))
        out.append(_stroke(wedge, "l-ah", 2, .7))
        mid = (a + b) / 2
        out.append(_dot(cx + 122 * math.cos(mid), wy + 122 * math.sin(mid), 23, "l-ah", .55, 'stroke-width="1.3"'))
    for r, width, opacity in ((52, 2.4, .75), (26, 1.6, .7), (188, 3, .66), (206, 1, .45)):
        out.append(_dot(cx, wy, r, "l-ah", opacity, f'stroke-width="{width}"'))
    out.append(_dot(cx, wy, 26, "m-ah", .5))
    for width, top, opacity in ((500, 90, .6), (560, 50, .8), (620, 14, .34)):
        out.append(_stroke(_arch(cx, top, width, 1060), "l-ah", 2.6 if width == 560 else 1.2, opacity))
    for x, y, spread, size, count, opacity in ((1000, 1030, 170, 62, 10, .2), (1560, 1000, 120, 76, 9, .18)):
        out.append(_cloud(rng, x, y, spread, size, count, "m-w", opacity))
    for x, y, r in ((1290, 50, 30), (1104, 236, 14), (1502, 300, 18), (1486, 640, 12)):
        out.append(_glint(x, y, r, "m-w", .8))
    return out


# --------------------------------------------------------------------------- TI13: exotic leaves
def _leaf(x, y, length, angle, cls, opacity, rng) -> list:
    bend = rng.uniform(-.16, .16) * length

    def at(u, v):
        v += bend * math.sin(math.pi * u / length)
        return x + u * math.cos(angle) - v * math.sin(angle), y + u * math.sin(angle) + v * math.cos(angle)
    width = length * rng.uniform(.17, .23)
    steps = [k / 10 for k in range(11)]
    upper = [at(length * t, -width * math.sin(math.pi * t ** .8)) for t in steps]
    lower = [at(length * t, width * math.sin(math.pi * t ** .8)) for t in steps]
    outline = _smooth(upper) + "L" + _smooth(lower[::-1])[1:] + "Z"
    veins = "".join(_line([at(length * t, 0), at(length * (t + .12), side * width * .8 * math.sin(math.pi * (t + .06) ** .8))])
                    for t in (.14, .28, .42, .56, .7) for side in (-1, 1))
    return [_path(outline, cls, opacity), _stroke(_smooth([at(length * t, 0) for t in steps]), "l-a", 1.8, .62),
            _stroke(veins, "l-a", .9, .34)]


def ti13(rng) -> list:
    out = []
    beams = "".join(_closed([(x, -20), (x + w, -20), (x + w - 470, 800), (x - 560, 800)])
                    for x, w in ((1080, 46), (1220, 90), (1420, 38), (1530, 70)))
    out.append(_path(beams, "m-h", .12, FAR))
    for x, y, length, angle, cls, opacity in (
            (1680, 180, 390, 2.62, "m-e", .8), (1660, 60, 300, 2.05, "m-h", .4), (1690, 420, 330, 3.3, "m-h", .42),
            (1660, 1060, 520, 3.78, "m-e", .86), (1600, 1080, 430, 4.3, "m-h", .46), (1700, 820, 400, 3.42, "m-e", .72),
            (1330, 1100, 330, 4.95, "m-e", .7), (1250, 1080, 300, 4.1, "m-h", .38), (1160, 1100, 230, 4.66, "m-e", .7),
            (640, 1090, 260, 5.1, "m-e", .6), (600, 1090, 210, 4.4, "m-h", .34), (1400, -60, 260, 1.9, "m-e", .65)):
        out.extend(_leaf(x, y, length, angle, cls, opacity, rng))
    for _ in range(48):
        x, y = rng.triangular(760, 1600, 1300), rng.uniform(80, 900)
        r = rng.uniform(.8, 2.6)
        out.append(_dot(x, y, r, "m-ah", rng.uniform(.3, .85)))
        if r > 2:
            out.append(_halo(x, y, r * 6))
    return out


# --------------------------------------------------------------------------- TI14: constellations
CONSTELLATIONS = (                                            # invented ones: points, then the lines between them
    ([(1120, 190), (1196, 236), (1276, 214), (1330, 292), (1424, 270), (1474, 180)], ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5))),
    ([(1386, 500), (1466, 452), (1544, 506), (1500, 598), (1406, 604)], ((0, 1), (1, 2), (2, 3), (3, 4), (4, 0), (1, 3))),
    ([(1020, 560), (1088, 640), (1186, 618), (1232, 700), (1186, 618), (1150, 530)], ((0, 1), (1, 2), (2, 3), (2, 5))),
    ([(1270, 850), (1352, 806), (1440, 872), (1522, 806), (1580, 882)], ((0, 1), (1, 2), (2, 3), (3, 4))),
    ([(700, 920), (776, 872), (862, 930), (944, 896)], ((0, 1), (1, 2), (2, 3))),
)


def ti14(rng) -> list:
    out = []
    for d, cls, width, opacity in (
            (_smooth([(560, 1040), (900, 830), (1220, 900), (1640, 620)]), "l-e", 120, .55),
            (_smooth([(720, 1040), (1040, 900), (1360, 940), (1640, 760)]), "l-h", 70, .34),
            (_smooth([(1040, -20), (1260, 120), (1420, 60), (1640, 190)]), "l-e", 90, .5)):
        out.append(_stroke(d, cls, width, opacity, FAR))
    out.append(_stroke(_smooth([(640, 1010), (980, 846), (1260, 884), (1620, 650)]), "l-a", 34, .2, FAR))
    wx, wy = 1300, 420                                        # a star chart's wheel
    for r, opacity, extra in ((322, .34, 'stroke-width="1.2"'), (286, .28, 'stroke-width="1"'),
                              (210, .2, 'stroke-width="1" stroke-dasharray="2 9"')):
        out.append(_dot(wx, wy, r, "l-ah", opacity, extra))
    ticks = ""
    for k in range(72):
        a = math.tau * k / 72
        inner = 286 if k % 6 == 0 else 308
        ticks += _line([(wx + inner * math.cos(a), wy + inner * math.sin(a)), (wx + 322 * math.cos(a), wy + 322 * math.sin(a))])
    out.append(_stroke(ticks, "l-ah", 1, .34))
    for points, links in CONSTELLATIONS:
        out.append(_stroke("".join(_line([points[a], points[b]]) for a, b in links), "l-a", 1.3, .6))
        for x, y in points:
            r = rng.uniform(2.2, 4.2)
            out.append(_halo(x, y, r * 6))
            out.append(_dot(x, y, r, "m-ah", .95))
    out += _specks([(rng.triangular(300, 1600, 1350), rng.uniform(0, 940), rng.triangular(.4, 2.2, .7), "w",
                     rng.uniform(.18, .8)) for _ in range(220)])
    for x, y, r in ((1474, 180, 40), (1120, 190, 20), (1544, 506, 24), (880, 320, 14)):
        out.append(_glint(x, y, r, "m-w", .85))
    return out


# --------------------------------------------------------------------------- TI15: gold-thread embroidery
def _thread(d: str, width: float, opacity: float = 1.0) -> list:
    """A line sewn in gold: a silk ground, the stitches and their shine."""
    return _layers(d, ("l-a", width * 2.9, .2 * opacity, ""),
                   ("l-a", width * 1.45, .92 * opacity, 'stroke-dasharray="13 2.5"'),
                   ("l-ah", width * .42, .75 * opacity, 'stroke-dasharray="7 8.5"'))


def _scroll(x: float, y: float, size: float, turn: float, mirror: int) -> str:
    """An auspicious-cloud curl: a spiral that runs out into a tail."""
    points = []
    for k in range(15):
        t = k / 14
        a = turn + mirror * t * 3.7 * math.pi
        r = size * (.08 + .92 * t)
        points.append((x + r * math.cos(a), y + r * .82 * math.sin(a)))
    ex, ey = points[-1]
    points += [(ex + mirror * size * .55, ey + size * .2), (ex + mirror * size * 1.25, ey - size * .04)]
    return _smooth(points)


def ti15(rng) -> list:
    out = []
    for x, y, size, turn, mirror, width in (
            (1440, 800, 118, 1.3, -1, 4.6), (1270, 900, 82, 2.6, 1, 3.8), (1540, 640, 66, .2, 1, 3.4),
            (1130, 960, 56, .9, -1, 3), (1470, 150, 92, 2.2, -1, 4), (1330, 80, 54, 4.0, 1, 3),
            (760, 990, 66, 2.0, 1, 3), (1558, 940, 70, 3.6, -1, 3.4)):
        out.extend(_thread(_scroll(x, y, size, turn, mirror), width))
    mx, my = 1292, 420                                        # a sewn medallion
    for r, width in ((226, 4.6), (196, 2.6), (94, 3.6)):
        ring = f"M{mx - r} {my}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0Z"
        out.extend(_thread(ring, width, .86))
    satin = ""
    for k in range(120):                                      # satin stitch between the two outer rings
        a = math.tau * k / 120
        satin += _line([(mx + 201 * math.cos(a), my + 201 * math.sin(a)), (mx + 218 * math.cos(a + .05), my + 218 * math.sin(a + .05))])
    out.append(_stroke(satin, "l-a", 2.2, .5))
    for k in range(8):                                        # eight petals in the middle
        a = math.tau * k / 8
        petal = [(mx + 104 * math.cos(a - .3), my + 104 * math.sin(a - .3)), (mx + 146 * math.cos(a - .2), my + 146 * math.sin(a - .2)),
                 (mx + 180 * math.cos(a), my + 180 * math.sin(a)), (mx + 146 * math.cos(a + .2), my + 146 * math.sin(a + .2)),
                 (mx + 104 * math.cos(a + .3), my + 104 * math.sin(a + .3))]
        out.extend(_thread(_smooth(petal), 2.4, .76))
    for offset, width in ((0, 2.6), (20, 1.4)):
        out.extend(_thread(_smooth([(380, 1000 - offset), (700, 962 - offset), (960, 1002 - offset),
                                                  (1220, 1020 - offset), (1620, 900 - offset * 2)]), width, .7))
    knots = []
    for _ in range(70):                                       # French knots and loose light
        x, y = rng.triangular(760, 1600, 1360), rng.uniform(60, 960)
        r = rng.triangular(.8, 3.2, 1.2)
        knots.append((x, y, r, "a", rng.uniform(.3, .8)))
        if r > 2.3:
            out.append(_halo(x, y, r * 5))
    return out + _specks(knots)


MOTIFS = {"ti2": ti2, "ti3": ti3, "ti4": ti4, "ti5": ti5, "ti8": ti8, "ti9": ti9, "ti10": ti10, "ti11": ti11,
          "ti12": ti12, "ti13": ti13, "ti14": ti14, "ti15": ti15}


def groups(seed: int) -> list:
    """The lines of every theme's group, ready to go into the SVG."""
    out = []
    for theme, draw in MOTIFS.items():
        out.append(f'<g class="sc-{theme}">')
        out.extend(draw(random.Random(f"{seed}:{theme}")))
        out.append("</g>")
    return out
