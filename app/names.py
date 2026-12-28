"""The coloured player name in a picture of the game's newest chat line (pure picture work, no Windows calls).

Dota draws each name in the player's colour. That tells two things: whether the newest chat line belongs to the
speaker of the message at hand, and where their name is, so that Windows' text recognition can read only that.

While the chat box is closed the line has no background: the game world shows through, and grass or lava are close
to some player colours. The letters have a black shadow, the world mostly does not, so deciding whose line it is
counts only pixels that are very close to a player colour AND touch a near-black pixel.
"""
from __future__ import annotations

import re
import unicodedata

from PIL import Image, ImageChops, ImageFilter

from .gsi import SLOT_COLORS

SLOT_RGB = [tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5)) for _key, colour in SLOT_COLORS]
MAX_DISTANCE = 45.0      # how far a pixel may be from the colour (or a darker, anti-aliased shade of it)
MIN_NAME_PIXELS = 20     # at 1080p; a name of two letters has about twice this
TEXT_DISTANCE = 20.0     # the closer match that decides whose line it is (the game's text is drawn in the exact colour)
TEXT_DARKEST = 0.85
SHADOW = 45              # a pixel whose brightest channel is below this is the text's shadow (or the chat box)
MAX_NAME_GAP = 10        # units: a space inside a name is narrower, the colon and the message are not coloured
MIN_NAME_WIDTH = 6       # units
MAX_NAME_CHARS = 32
MARKER_SHARE = 0.6       # of a top-bar tile's colour strip that must show the player's colour
READ_SCALES = (3, 4)     # the name is read twice, at two sizes; both readings must agree


def pixel_slot(red: int, green: int, blue: int, max_distance: float = MAX_DISTANCE,
               darkest: float = 0.72) -> int | None:
    """Which player colour a pixel shows, or None."""
    if max(red, green, blue) - min(red, green, blue) < 40:  # grey, white, black: no player colour is that pale
        return None
    best, best_distance = None, max_distance * max_distance
    for slot, (r, g, b) in enumerate(SLOT_RGB):
        shade = (red * r + green * g + blue * b) / (r * r + g * g + b * b)
        shade = min(1.05, max(darkest, shade))
        distance = (red - shade * r) ** 2 + (green - shade * g) ** 2 + (blue - shade * b) ** 2
        if distance <= best_distance:
            best, best_distance = slot, distance
    return best


def beside_shadow(image: Image.Image) -> Image.Image:
    """``image`` (RGB) with every pixel that does not touch a near-black one painted black."""
    red, green, blue = image.split()
    brightest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    near = brightest.point(lambda value: 255 if value < SHADOW else 0).filter(ImageFilter.MaxFilter(3))
    return Image.composite(image, Image.new("RGB", image.size), near)


def colour_counts(strip: Image.Image, scale: float = 1.0) -> list[int]:
    """Text pixels of each player colour in ``strip``; ``scale`` (window height / 1080) makes counts comparable."""
    image = strip.convert("RGB")
    if scale > 1.05:
        image = image.resize((max(1, round(image.width / scale)), max(1, round(image.height / scale))), Image.NEAREST)
    image = beside_shadow(image)
    counts = [0] * len(SLOT_RGB)
    for number, colour in image.getcolors(image.width * image.height) or []:
        slot = pixel_slot(*colour, max_distance=TEXT_DISTANCE, darkest=TEXT_DARKEST)
        if slot is not None:
            counts[slot] += number
    return counts


def belongs_to(counts: list[int], player_id: int) -> bool:
    """Is the line in this strip the one of ``player_id``? Their colour must be there, and lead."""
    return 0 <= player_id < len(counts) and counts[player_id] >= MIN_NAME_PIXELS and counts[player_id] == max(counts)


def has_player_colour(image: Image.Image, player_id: int) -> bool:
    """Is ``image`` (the strip above a top-bar tile) mostly this player's colour?"""
    image = image.convert("RGB")
    total = image.width * image.height
    if not total or not 0 <= player_id < len(SLOT_RGB):
        return False
    hits = sum(number for number, colour in image.getcolors(total)
               if pixel_slot(*colour, darkest=TEXT_DARKEST) == player_id)
    return hits >= MARKER_SHARE * total


def _pixels(image: Image.Image) -> list[tuple]:
    raw = image.tobytes()
    return list(zip(raw[0::3], raw[1::3], raw[2::3]))


def name_mask(strip: Image.Image, player_id: int, scale: float = 1.0) -> Image.Image | None:
    """The name alone as black text on white (mode "L"), or None when there is no name to read."""
    if not 0 <= player_id < len(SLOT_RGB):
        return None
    image = strip.convert("RGB")
    colours = [colour for _n, colour in image.getcolors(image.width * image.height) or []]
    wanted = {colour for colour in colours if pixel_slot(*colour) == player_id}
    if not wanted:
        return None
    width, height = image.size
    data = image.load()
    # A pixel of that colour counts when it is part of, or next to, real text (see beside_shadow): the soft edges of
    # the letters stay, loose pixels of a similar colour in the game world do not.
    text = beside_shadow(image)
    core = {colour for _n, colour in text.getcolors(width * height) or []
            if pixel_slot(*colour, max_distance=TEXT_DISTANCE, darkest=TEXT_DARKEST) == player_id}
    if not core:
        return None
    lit = Image.new("L", image.size)
    lit.putdata([255 if colour in core else 0 for colour in _pixels(text)])
    near = lit.filter(ImageFilter.MaxFilter(5)).load()
    mask = [[bool(near[x, y]) and data[x, y] in wanted for x in range(width)] for y in range(height)]
    columns = [x for x in range(width) if any(mask[y][x] for y in range(height))]
    gap, narrow = max(2, round(MAX_NAME_GAP * scale)), max(2, round(MIN_NAME_WIDTH * scale))
    clusters: list[list[int]] = []
    for x in columns:
        if clusters and x - clusters[-1][1] <= gap:
            clusters[-1][1] = x
        else:
            clusters.append([x, x])
    for left, right in clusters:
        if right - left + 1 < narrow:
            continue  # a stray pixel of the same colour in the background
        rows = [y for y in range(height) if any(mask[y][left:right + 1])]
        top, bottom = rows[0], rows[-1]
        out = Image.new("L", (right - left + 1, bottom - top + 1), 255)
        pixels = out.load()
        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                if mask[y][x]:
                    pixels[x - left, y - top] = 0
        return out
    return None


def for_reading(mask: Image.Image, factor: int) -> Image.Image:
    """The mask enlarged, with a white margin: what text recognition reads best."""
    big = mask.resize((mask.width * factor, mask.height * factor), Image.BICUBIC)
    out = Image.new("L", (big.width + 40, max(48, big.height + 40)), 255)
    out.paste(big, (20, (out.height - big.height) // 2))
    return out


def clean_name(text: str) -> str:
    """The name in what was read, or "" when it does not look like one."""
    name = " ".join(str(text or "").split()).rstrip(":").strip()
    name = "".join(ch for ch in name if ch.isprintable())
    if not 2 <= len(name) <= MAX_NAME_CHARS or not any(ch.isalnum() for ch in name):
        return ""
    if re.match(r"\[(all|allies)\]", name, re.IGNORECASE):
        return ""  # a chat tag: not the game's line but an overlay line in the way
    return name


def _scripts(name: str) -> set[str]:
    """The scripts of the letters in a name: {'LATIN'}, {'CYRILLIC', 'LATIN'} ..."""
    found = set()
    for ch in name:
        if ch.isalpha():
            try:
                found.add(unicodedata.name(ch).split()[0])
            except ValueError:
                found.add("?")
    return found


def _mixed_word(name: str) -> bool:
    """A word that mixes scripts (a Latin 'p' inside a Cyrillic word) is what a wrong language's reading looks like."""
    return any(len(_scripts(word)) > 1 for word in name.split())


def _readings(ocr, image) -> list[tuple[str, str]]:
    each = getattr(ocr, "read_each", None)
    return list(each(image)) if each is not None else [("", ocr.read(image))]


def read_name(strip: Image.Image, player_id: int, ocr, scale: float = 1.0) -> str:
    """The speaker's name, or "" when unsure. It is read at two sizes by every installed recognition language, and a
    language's reading counts only when both sizes give the same text. Several languages may agree on a name; when
    they disagree, the reading most languages agree on wins, then one without mixed scripts, then one in a script
    other than Latin (a Cyrillic name read as Latin look-alikes is the usual wrong answer), then the user's own
    language."""
    mask = name_mask(strip, player_id, scale)
    if mask is None:
        return ""
    by_engine: dict[int, list[str]] = {}
    for factor in READ_SCALES:
        for index, (_tag, text) in enumerate(_readings(ocr, for_reading(mask, factor))):
            by_engine.setdefault(index, []).append(clean_name(text))
    agreed = []  # (engine index, name)
    for index, seen in by_engine.items():
        if len(seen) == len(READ_SCALES) and seen[0] and len({r.casefold() for r in seen}) == 1:
            agreed.append((index, seen[0]))
    if not agreed:
        return ""
    votes: dict[str, int] = {}
    for _index, name in agreed:
        votes[name.casefold()] = votes.get(name.casefold(), 0) + 1
    index, name = max(agreed, key=lambda item: (votes[item[1].casefold()], not _mixed_word(item[1]),
                                                _scripts(item[1]) != {"LATIN"}, -item[0]))
    return name
