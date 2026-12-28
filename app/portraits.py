"""Portrait of the speaking hero, cropped from Dota 2's top bar.

GSI only gives the player_id (0-9) of whoever writes, not their hero. But the HUD's top bar
shows the 10 portraits in player_id order: Radiant 0-4 left of the clock and Dire 5-9
right of it. That portrait is cropped from the Dota window at the time of the message.

Measurements are taken at 1080 px height and scale with the window height
(Dota's HUD scales with height and is centred horizontally).
"""
import ctypes
import ctypes.wintypes as wt
import io
import logging
import math
import threading

from PIL import Image, ImageGrab, ImageStat

log = logging.getLogger(__name__)
user32 = ctypes.windll.user32

# Measurements at 1080 px height, relative to the window's horizontal centre
DEFAULT_TOPBAR = {
    "radiant_first_center": -386,  # centre of player 0's portrait
    "dire_first_center": 137,      # centre of player 5's portrait
    "pitch": 62,                   # distance between portraits
    "half_width": 28,
    "top": 5,
    "bottom": 39,
}


def _dota_hwnd(require_foreground: bool) -> int | None:
    if require_foreground:
        hwnd = user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        return hwnd if buf.value.strip().lower() == "dota 2" else None
    return user32.FindWindowW(None, "Dota 2") or None


def _client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    rect = wt.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, rect.right - rect.left, rect.bottom - rect.top


def tile_box(player_id: int, client: tuple[int, int, int, int], cfg: dict) -> tuple[int, int, int, int]:
    x0, y0, w, h = client
    s = h / 1080.0
    if player_id < 5:
        cx = cfg["radiant_first_center"] + cfg["pitch"] * player_id
    else:
        cx = cfg["dire_first_center"] + cfg["pitch"] * (player_id - 5)
    cx = x0 + w / 2 + cx * s
    hw = cfg["half_width"] * s
    return int(cx - hw), int(y0 + cfg["top"] * s), int(cx + hw), int(y0 + cfg["bottom"] * s)


def marker_box(player_id: int, client: tuple[int, int, int, int], cfg: dict) -> tuple[int, int, int, int] | None:
    """The strip in the player's colour just above a top-bar tile, or None when the tiles start at the very top."""
    x0, _, x1, _ = tile_box(player_id, client, cfg)
    s = client[3] / 1080.0
    inset = (x1 - x0) // 5                                      # the tiles have slanted sides
    top = client[1] + round(max(0, cfg["top"] - 4) * s)
    bottom = client[1] + round((cfg["top"] - 2) * s)
    return (x0 + inset, top, x1 - inset, bottom) if bottom > top else None


def capture_marker(player_id: int, client: tuple[int, int, int, int], cfg: dict | None = None) -> Image.Image | None:
    box = marker_box(player_id, client, {**DEFAULT_TOPBAR, **(cfg or {})})
    if box is None:
        return None
    try:
        return ImageGrab.grab(box, all_screens=True).convert("RGB")
    except OSError:
        log.debug("could not capture the screen", exc_info=True)
        return None


def _looks_valid(img: Image.Image) -> bool:
    """Rejects black or flat captures (menu, loading screen, covered window)."""
    stat = ImageStat.Stat(img.convert("L"))
    return stat.mean[0] > 18 and stat.stddev[0] > 14


def capture(player_id: int, cfg: dict | None = None, require_foreground: bool = True,
            validate: bool = True) -> Image.Image | None:
    if not (isinstance(player_id, int) and 0 <= player_id < 10):
        return None
    hwnd = _dota_hwnd(require_foreground)
    if not hwnd:
        return None
    client = _client_rect(hwnd)
    if not client or client[3] < 400:
        return None
    try:
        img = ImageGrab.grab(tile_box(player_id, client, {**DEFAULT_TOPBAR, **(cfg or {})}), all_screens=True)
    except OSError:
        log.exception("could not capture the screen")
        return None
    return img if (not validate or _looks_valid(img)) else None


# ---------------------------------------------------------------- the game's newest chat line and its top bar
# 1080-high units from the window's centre line (x) and from its top (y). Measured on 16:9 and ultrawide.
CHAT_PORTRAIT = (-362.25, 735.75, 39.75, 24.0)  # left, top, width, height of the portrait in the newest chat line
NAME_STRIP_WIDTH = 330.0                         # right of that portrait: tag, coloured name, message
CHAT_ART = (-362.0, 737.0, 38.0, 21.0)           # the 16:9 hero picture inside that portrait's dark frame


def units_box(client: tuple[int, int, int, int], left: float, top: float, width: float,
              height: float) -> tuple[float, float, float, float]:
    x0, y0, w, h = client
    s = h / 1080.0
    x, y = x0 + w / 2 + left * s, y0 + top * s
    return x, y, x + width * s, y + height * s


def name_strip_box(client) -> tuple[float, float, float, float]:
    left, top, width, height = CHAT_PORTRAIT
    return units_box(client, left + width, top, NAME_STRIP_WIDTH, height)


def chat_portrait_box(client) -> tuple[float, float, float, float]:
    return units_box(client, *CHAT_PORTRAIT)


def chat_line_box(client) -> tuple[float, float, float, float]:
    """The portrait and the name strip of the newest chat line together."""
    portrait, strip = chat_portrait_box(client), name_strip_box(client)
    return portrait[0], portrait[1], strip[2], portrait[3]


def grab_chat_line(client) -> tuple[Image.Image, Image.Image] | None:
    """(portrait, name strip) of the newest chat line, both from ONE picture: the line cannot move between them."""
    line = chat_line_box(client)
    grabbed = grab(line)
    if not grabbed:
        return None
    picture, inside = grabbed
    dx, dy = inside[0] - line[0], inside[1] - line[1]

    def inside_picture(box):
        return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy
    # the hero picture alone, without the frame, sampled at its exact (sub-pixel) place
    art = units_box(client, *CHAT_ART)
    size = (max(38, round(art[2] - art[0])), max(21, round(art[3] - art[1])))
    portrait = picture.resize(size, Image.BICUBIC, box=inside_picture(art))
    strip = picture.crop(tuple(round(v) for v in inside_picture(name_strip_box(client))))
    return portrait, strip


def looks_like_a_picture(img: Image.Image) -> bool:
    return _looks_valid(img)


def foreground_client() -> tuple[int, int, int, int] | None:
    """Dota's picture on the screen, only while Dota is the window in front."""
    hwnd = _dota_hwnd(require_foreground=True)
    client = _client_rect(hwnd) if hwnd else None
    return client if client and client[2] >= 640 and client[3] >= 480 else None


def grab(box: tuple[float, float, float, float], slack: int = 0):
    """(picture, where ``box`` is in it) with ``slack`` pixels of room around, or None. The picture is used at
    once and dropped; nothing is written anywhere."""
    x0, y0, x1, y1 = box
    area = (math.floor(x0) - slack, math.floor(y0) - slack, math.ceil(x1) + slack + 1, math.ceil(y1) + slack + 1)
    try:
        picture = ImageGrab.grab(area, all_screens=True)
    except OSError:
        log.debug("could not capture the screen", exc_info=True)
        return None
    return picture.convert("RGB"), (x0 - area[0], y0 - area[1], x1 - area[0], y1 - area[1])


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


class PortraitCache:
    """Last valid portrait of each player in the current match."""

    def __init__(self):
        self._cache: dict[tuple[str, int], bytes] = {}
        self._lock = threading.Lock()

    def get(self, match_id: str, player_id: int | None, cfg: dict | None = None,
            fresh_only: bool = False) -> bytes | None:
        """A copy made now; else, unless ``fresh_only``, the last one that could be made."""
        if player_id is None:
            return None
        key = (match_id or "", player_id)
        img = capture(player_id, cfg)  # with Dota in the foreground: fresh capture (grey if dead)
        if img is not None:
            png = to_png(img)
            with self._lock:
                if len(self._cache) > 200:
                    self._cache.clear()
                self._cache[key] = png
            return png
        if fresh_only:
            return None
        with self._lock:  # Dota in the background or invalid capture: the last known one
            return self._cache.get(key)


STRIP_HEIGHT = 80  # height of the top strip captured for calibration (at 1080 px)

# Ranges of the calibrator sliders (units at 1080 px height)
CALIBRATION_RANGES = {
    "radiant_first_center": (-700, -150),
    "dire_first_center": (50, 600),
    "pitch": (35, 110),
    "half_width": (12, 55),
    "top": (0, 40),
    "bottom": (15, 79),
}


def capture_strip() -> tuple[Image.Image, tuple[int, int, int, int]] | None:
    """Captures the top strip of the Dota window (for the calibrator).
    Returns (image, (0, 0, window width, height)): tile_box() with that 'client'
    gives coordinates directly inside the image."""
    hwnd = _dota_hwnd(require_foreground=False)
    if not hwnd:
        return None
    client = _client_rect(hwnd)
    if not client or client[3] < 400:
        return None
    x0, y0, w, h = client
    try:
        img = ImageGrab.grab((x0, y0, x0 + w, y0 + int(STRIP_HEIGHT * h / 1080)), all_screens=True)
    except OSError:
        log.exception("could not capture the screen")
        return None
    return img, (0, 0, w, h)
