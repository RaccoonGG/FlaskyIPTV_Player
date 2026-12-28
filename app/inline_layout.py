"""Where the translation goes in the experimental "translation after the game's own line" mode (pure: no tkinter).

The game draws its chat lines itself, newest at the bottom of its lines box, older ones pushed up. This module works
out, for the lines the app has seen, how many rows each one takes (using the overlay's own font measurements as a
stand-in for the game's typeface) and where the end of its last row is, so a bracketed translation can be drawn right
after it. Everything here is an estimate made from the text the app already has; nothing is read from the game.

``measure`` is a function ``text -> width`` in the same unit as every other number here (pixels in the overlay).
"""
from __future__ import annotations

from typing import Callable, NamedTuple, Sequence

Measure = Callable[[str], float]

ELLIPSIS = "\u2026"


class Entry(NamedTuple):
    """One chat line of the game: where its text starts (from the left edge of the line) and what it says."""
    prefix: float
    text: str
    translation: str | None = None


class Placed(NamedTuple):
    index: int        # position in the list given to ``place``
    top: float        # top of the line's first row
    rows: int         # rows the game's text needs
    x: float          # where the bracketed translation starts
    y: float          # top of the row it is drawn on (the line's last row)
    text: str         # what to draw, already shortened to fit


def wrap_lines(text: str, measure: Measure, width: float) -> list[str]:
    """Greedy word wrap of ``text`` into lines no wider than ``width`` (a word wider than a line is split)."""
    width = max(1.0, float(width))
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if measure(candidate) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        while measure(word) > width and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and measure(word[:cut]) > width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    lines.append(current)
    return lines


def fit(text: str, measure: Measure, room: float, tail: str = "") -> str:
    """``text + tail`` if it fits in ``room``; otherwise the text cut short with an ellipsis (the tail is kept).
    Empty when not even the ellipsis fits."""
    if measure(text + tail) <= room:
        return text + tail
    if measure(ELLIPSIS + tail) > room:
        return ""
    low, high = 0, len(text)  # the longest prefix that fits
    while low < high:
        mid = (low + high + 1) // 2
        if measure(text[:mid].rstrip() + ELLIPSIS + tail) <= room:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + ELLIPSIS + tail


def place(entries: Sequence[Entry], measure: Measure, *, pitch: float, linespace: float, line_width: float,
          right: float, bottom: float, height: float, gap: float = 4.0) -> list[Placed]:
    """Positions for the translations of ``entries`` (oldest first), stacked up from ``bottom``.

    ``pitch`` is one row of the game's chat, ``linespace`` the extra height of a wrapped row, ``line_width`` how wide
    the game lets a line get (from its left edge), ``right`` the furthest x the translation may reach, ``height`` the
    height of the game's lines box: lines that no longer fit in it are not placed. Only lines with a translation are
    returned, but every line takes its room so the ones below it land where the game draws them.
    """
    placed: list[Placed] = []
    floor = bottom - height
    y_bottom = float(bottom)
    for index in range(len(entries) - 1, -1, -1):
        entry = entries[index]
        room = max(50.0, line_width - entry.prefix)  # the text is one block that starts after the name
        lines = wrap_lines(entry.text, measure, room)
        rows = len(lines)
        top = y_bottom - (pitch + (rows - 1) * linespace)
        if top < floor - 1:
            break  # this one and everything older has scrolled out of the box
        if entry.translation and entry.translation.strip():
            x = entry.prefix + measure(lines[-1]) + gap
            shown = fit("(" + entry.translation.strip(), measure, right - x, tail=")")
            if shown:
                y = top + max(0.0, (pitch - linespace) / 2) + (rows - 1) * linespace
                placed.append(Placed(index, top, rows, x, y, shown))
        y_bottom = top
    placed.reverse()
    return placed
