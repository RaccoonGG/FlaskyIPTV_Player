"""Draws the background of the window page: the surface of the app icon, as vector art inside app/webui/index.html.

  gloss    the two curved highlights of a glass surface
  fissure  one clean, angular crack from the upper right to the lower left (sharp tips, a few short branches), with a
           dark inside, a lit red edge and a soft glow
  sparks   a few gold specks and red flecks

That is the default ("dota") theme. Each theme of The International has a drawing of its own instead
(tools/scene_motifs.py); ui.css shows the one that belongs to the chosen theme.

The smooth black-to-red surface under it is plain CSS (ui.css, ".scene"). There are no textures and no noise. All
colours come from the theme (CSS classes in ui.css), so every theme colours the same drawing. The geometry is original,
with a fixed seed. Standard library only.

    python tools/gen_scene.py            rewrite the drawing inside index.html
    python tools/gen_scene.py --check    exit 1 if index.html is out of date
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scene_motifs  # noqa: E402

PAGE = Path(__file__).resolve().parent.parent / "app" / "webui" / "index.html"
START, END = "<!-- scene:start (written by tools/gen_scene.py) -->", "<!-- scene:end -->"
W, H = 1600, 1000
SEED = 11

# the main crack: (x, y, half width). Both ends are sharp.
SPINE = [(1548, 46, 0), (1474, 112, 4), (1424, 180, 8), (1356, 208, 12), (1324, 288, 17), (1244, 330, 20),
         (1214, 424, 25), (1148, 456, 24), (1116, 544, 29), (1044, 590, 25), (1028, 668, 22), (954, 704, 21),
         (918, 786, 16), (846, 822, 13), (812, 882, 9), (740, 922, 5), (664, 990, 0)]
# side cracks: (x, y) points from the main crack outwards, and the half width where they start
BRANCHES = [
    ([(1356, 208), (1376, 150), (1362, 110), (1374, 62)], 7),
    ([(1244, 330), (1322, 368), (1398, 364), (1446, 394), (1500, 396)], 9),
    ([(1148, 456), (1070, 430), (1026, 360), (976, 340), (940, 300)], 9),
    ([(1116, 544), (1188, 600), (1208, 668), (1272, 716), (1288, 772)], 11),
    ([(954, 704), (870, 664), (812, 686), (760, 668)], 8),
    ([(846, 822), (886, 892), (870, 948), (892, 1000)], 7),
    ([(1028, 668), (1076, 716), (1070, 758)], 5),
    ([(1214, 424), (1262, 452), (1310, 446)], 5),
]
# faint cracks that do not reach the main one
HAIRS = [[(1322, 930), (1392, 866), (1424, 806), (1496, 772), (1520, 716)], [(1430, 806), (1474, 842), (1540, 846)],
         [(742, 560), (800, 548), (846, 566), (884, 548)], [(1490, 250), (1536, 290), (1600, 296)]]
SPARKS = [(1452, 96, 3.2), (1506, 204, 2.0), (1376, 262, 1.6), (1300, 176, 1.3), (1286, 480, 2.6), (1372, 558, 1.5),
          (1070, 500, 1.4), (1158, 748, 2.2), (986, 812, 1.6), (786, 772, 1.3), (712, 868, 2.0), (1466, 668, 1.2),
          (914, 438, 1.1)]
FLECKS = [(1300, 112, 5, 2, -52), (1252, 250, 3.5, 1.5, -34), (1180, 380, 4, 1.6, -58), (1244, 566, 3, 1.3, 40),
          (996, 560, 4.5, 1.8, -40), (900, 640, 2.6, 1.2, 28), (1092, 826, 3.5, 1.4, -62), (760, 838, 3, 1.2, -30)]


def _n(value: float) -> str:
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


def _line(points) -> str:
    return "M" + "L".join(f"{_n(x)} {_n(y)}" for x, y in points)


def _normal(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    return -dy / length, dx / length


def walls(spine, rng: random.Random, kink: float, rough: float):
    """The two walls of a crack. One extra, displaced vertex per segment makes the edges faceted like broken glass."""
    fine = []
    for (ax, ay, aw), (bx, by, bw) in zip(spine, spine[1:]):
        nx, ny = _normal((ax, ay), (bx, by))
        shift = rng.uniform(-kink, kink)
        t = rng.uniform(.38, .62)
        fine.append((ax, ay, aw))
        fine.append((ax + (bx - ax) * t + nx * shift, ay + (by - ay) * t + ny * shift, aw + (bw - aw) * t))
    fine.append(spine[-1])
    upper, lower = [], []
    for i, (x, y, w) in enumerate(fine):
        nx, ny = _normal(fine[max(0, i - 1)][:2], fine[min(len(fine) - 1, i + 1)][:2])
        up, down = w * (1 + rng.uniform(-rough, rough)), w * (1 + rng.uniform(-rough, rough))
        upper.append((x + nx * up, y + ny * up))
        lower.append((x - nx * down, y - ny * down))
    return upper, lower


def outline(upper, lower) -> str:
    return _line(upper + lower[::-1]) + "Z"


def branch_spine(points, width: float):
    last = len(points) - 1
    return [(x, y, width * (1 - i / last) ** 1.15) for i, (x, y) in enumerate(points)]


def build() -> str:
    rng = random.Random(SEED)
    upper, lower = walls([(x, y, w * 1.18) for x, y, w in SPINE], rng, 9.0, .3)
    main = outline(upper, lower)
    sides = [outline(*walls(branch_spine(points, width), rng, 5.0, .25)) for points, width in BRANCHES]
    crack = "".join([main] + sides)
    deep = outline(*walls([(x, y, w * .34) for x, y, w in SPINE[3:-3]], rng, 3.0, .4))
    # the lit facets: short runs of both walls, mostly of the lower one (it faces the light in the icon)
    facets = [lower[5:9], lower[11:14], lower[15:19], lower[22:25], upper[8:11], upper[17:21], upper[26:28]]
    tips = 'x1="1548" y1="46" x2="664" y2="990"'

    out = [f'<svg class="scene-art" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">',
           "<defs>",
           '<filter id="sc-far" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="24"/></filter>',
           '<filter id="sc-near" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="6"/></filter>',
           f'<linearGradient id="sc-lip" gradientUnits="userSpaceOnUse" {tips}><stop offset="0" class="s-ember"/>'
           '<stop offset=".3" class="s-hot"/><stop offset=".7" class="s-hot"/><stop offset="1" class="s-ember"/></linearGradient>',
           f'<linearGradient id="sc-void" gradientUnits="userSpaceOnUse" {tips}><stop offset="0" class="s-void"/>'
           '<stop offset=".48" class="s-deep"/><stop offset="1" class="s-void"/></linearGradient>',
           '<linearGradient id="sc-gloss" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="s-gloss"/>'
           '<stop offset="1" class="s-gloss-end"/></linearGradient>',
           '<radialGradient id="sc-halo"><stop offset="0" class="s-halo"/><stop offset="1" class="s-halo-end"/></radialGradient>',
           '<radialGradient id="sc-bubble"><stop offset=".5" class="s-bubble-in"/><stop offset=".86" class="s-bubble"/>'
           '<stop offset="1" class="s-bubble-in"/></radialGradient>',
           "</defs>",
           '<path fill="url(#sc-gloss)" d="M0 0H1060C900 262 556 430 0 498Z"/>',
           '<path fill="url(#sc-gloss)" opacity=".5" d="M1600 604C1430 790 1180 912 824 1000H1600Z"/>',
           '<g class="sc-dota">',
           f'<path class="f-ember" filter="url(#sc-far)" opacity=".48" d="{crack}"/>',
           f'<path class="f-hot" filter="url(#sc-near)" opacity=".36" d="{main}"/>',
           f'<path fill="url(#sc-lip)" transform="translate(1.7 2.2)" opacity=".86" d="{crack}"/>',
           f'<path class="f-ember" transform="translate(-1 -1.3)" opacity=".48" d="{crack}"/>',
           f'<path fill="url(#sc-void)" d="{crack}"/>',
           f'<path class="f-ember" filter="url(#sc-near)" opacity=".3" d="{deep}"/>',
           '<path class="s-facet" d="' + "".join(_line(f) for f in facets) + '"/>',
           '<path class="s-hair" d="' + "".join(_line(h) for h in HAIRS) + '"/>']
    for x, y, rx, ry, angle in FLECKS:
        out.append(f'<ellipse class="f-hot" cx="{x}" cy="{y}" rx="{_n(rx)}" ry="{_n(ry)}" transform="rotate({angle} {x} {y})" opacity=".75"/>')
    for x, y, r in SPARKS:
        out.append(f'<circle fill="url(#sc-halo)" cx="{x}" cy="{y}" r="{_n(r * 5.5)}"/><circle class="f-spark" cx="{x}" cy="{y}" r="{_n(r)}"/>')
    out.append("</g>")
    out += scene_motifs.groups(SEED)
    out.append("</svg>")
    return "\n".join(out)


def render(page: str) -> str:
    head, start, rest = page.partition(START)
    _, end, tail = rest.partition(END)
    if not start or not end:
        raise SystemExit("index.html has no scene markers")
    return f"{head}{START}\n{build()}\n{END}{tail}"


def main(argv) -> int:
    old = PAGE.read_text(encoding="utf-8")
    new = render(old)
    if "--check" in argv:
        return 0 if new == old else 1
    PAGE.write_text(new, encoding="utf-8", newline="\n")
    print(f"index.html: scene {len(build()) // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
