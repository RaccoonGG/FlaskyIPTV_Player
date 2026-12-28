"""Which hero a portrait copied from the screen shows, by comparing it with the pictures this app downloaded.

In a game you play, GSI names only your own hero, so for everyone else the app has a small picture copied from
the screen and no name. That copy is compared here with every saved hero picture (app/heroart.py). A clear match
means the sharper downloaded picture can be shown; anything unclear keeps the copy. Pure picture work: no Windows
calls, no network, no Dota files, and the answer is used to choose a picture only (never shown as text or stored).

The comparison is the normalised cross-correlation of both pictures at 38x21 (the size of the portrait in the chat
line at 1080p), so a brighter or darker copy still matches.
"""
from __future__ import annotations

import io
import logging
import math
import operator
import threading
from itertools import compress

from PIL import Image

log = logging.getLogger(__name__)

SIZE = (38, 21)
MIN_SCORE = 0.78     # measured: the right hero scores 0.85-1.00; the two most alike saved pictures 0.70
MIN_MARGIN = 0.15    # ... and it must be clearly ahead of the second best
KEEP_SCORE = 0.72    # an unclear copy that still resembles the hero found before (faded line) keeps that picture
FLAT = 1.0           # a picture with (almost) no contrast cannot be compared
SAME_SCORE = 0.97    # two copies of one portrait from the same place (0.70 is the closest two heroes get)
SAME_LIGHT = 12.0    # ... and about as bright, per colour channel
COLOURED = 32        # a pixel whose strongest and weakest channel differ more than this has colour
MIN_COLOURED = 0.10  # ... so many of them make a colour picture (every hero picture: 0.13 or more; grey: none)

CHAT, TOPBAR = "chat", "topbar"
# The part of the 16:9 hero picture that a top-bar tile shows, as fractions (left, top, right, bottom).
_TOPBAR_PART = (2 / 66, 1 / 36, 58 / 66, 35 / 36)


def _keep(kind: str, x: int, y: int) -> bool:
    """Whether a pixel takes part. A top-bar tile has a colour strip along the top, slanted sides and, on some
    seats, a badge over the lower left corner: none of that is in the hero picture."""
    if kind == CHAT:
        return True
    return y >= 2 and 0 < x < SIZE[0] - 1 and not (x < 19 and y >= 10)


_MASKS = {kind: [_keep(kind, x, y) for y in range(SIZE[1]) for x in range(SIZE[0])] for kind in (CHAT, TOPBAR)}


def vector(picture: Image.Image, kind: str, box: tuple | None = None) -> list[float] | None:
    """``picture`` (or its part ``box``) as a unit vector with each colour's mean removed; None when it is flat."""
    data = picture.convert("RGB").resize(SIZE, Image.LANCZOS, box=box).tobytes()
    mask = _MASKS[kind]
    values: list[float] = []
    for channel in range(3):
        part = list(compress(data[channel::3], mask))
        mean = sum(part) / len(part)
        values.extend(v - mean for v in part)
    length = math.sqrt(sum(map(operator.mul, values, values)))
    if length < FLAT * math.sqrt(len(values)):
        return None
    return [v / length for v in values]


def similarity(a: list[float], b: list[float]) -> float:
    return sum(map(operator.mul, a, b))


def fingerprint(picture: Image.Image, kind: str) -> tuple[list[float], list[float]] | None:
    """What ``same_picture`` compares, or None for a picture without colour (a dead hero) or contrast."""
    data = picture.convert("RGB").resize(SIZE, Image.LANCZOS).tobytes()
    mask = _MASKS[kind]
    pixels = list(compress(zip(data[0::3], data[1::3], data[2::3]), mask))
    if sum(max(p) - min(p) > COLOURED for p in pixels) < MIN_COLOURED * len(pixels):
        return None
    shape = vector(picture, kind)
    if shape is None:
        return None
    return shape, [sum(channel) / len(pixels) for channel in zip(*pixels)]


def same_picture(a: tuple, b: tuple) -> bool:
    """Two fingerprints: the same portrait, equally bright?"""
    return similarity(a[0], b[0]) >= SAME_SCORE and all(abs(x - y) <= SAME_LIGHT for x, y in zip(a[1], b[1]))


class HeroMatcher:
    """``art`` offers ``saved()`` -> [(hero, stamp)] and ``picture(hero)`` -> PNG bytes (app/heroart.py)."""

    def __init__(self, art):
        self.art = art
        self._lock = threading.Lock()
        self._templates: dict[tuple[str, str], tuple] = {}   # (kind, hero) -> (stamp, vector or None)

    def _template(self, kind: str, hero: str, stamp) -> list[float] | None:
        cached = self._templates.get((kind, hero))
        if cached is not None and cached[0] == stamp:
            return cached[1]
        made = None
        try:
            data = self.art.picture(hero)
            if data:
                with Image.open(io.BytesIO(data)) as picture:
                    box = None
                    if kind == TOPBAR:
                        width, height = picture.size
                        left, top, right, bottom = _TOPBAR_PART
                        box = (left * width, top * height, right * width, bottom * height)
                    made = vector(picture, kind, box)
        except Exception:
            log.debug("a saved hero picture cannot be compared", exc_info=True)
        self._templates[(kind, hero)] = (stamp, made)
        return made

    def identify(self, picture: Image.Image, kind: str) -> tuple[str, float]:
        """(hero, score) of the clear match, or ("", best score) when no saved picture is clearly it."""
        query = vector(picture, kind)
        if query is None:
            return "", 0.0
        best, second, found = 0.0, 0.0, ""
        with self._lock:
            for hero, stamp in self.art.saved():
                template = self._template(kind, hero, stamp)
                if template is None:
                    continue
                score = similarity(query, template)
                if score > best:
                    best, second, found = score, best, hero
                elif score > second:
                    second = score
        if best < MIN_SCORE or best - second < MIN_MARGIN:
            return "", best
        return found, best

    def resembles(self, picture: Image.Image, kind: str, hero: str) -> bool:
        query = vector(picture, kind)
        if query is None:
            return False
        with self._lock:
            stamp = dict(self.art.saved()).get(hero)
            template = self._template(kind, hero, stamp) if stamp is not None else None
        return template is not None and similarity(query, template) >= KEEP_SCORE
