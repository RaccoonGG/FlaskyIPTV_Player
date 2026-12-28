"""Transparent overlay over the game: always on top and click-through."""
import ctypes
import ctypes.wintypes as wt
import io
import logging
import queue
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import NamedTuple

from PIL import Image, ImageOps, ImageTk

from . import inline_layout
from .overlay_layouts import (DOTA_CHAT_BOTTOM, DOTA_INLINE_BOTTOM, DOTA_INLINE_HEIGHT, DOTA_INLINE_LINE_WIDTH,
                              DOTA_INLINE_ROW_UNITS, DOTA_INLINE_TEXT_LEFT, DOTA_INLINE_UNTAGGED_INDENT, dota_bounds,
                              dota_inline_bounds, effective_layout, inline_active, inline_nudge, resolution_key)

log = logging.getLogger(__name__)

user32 = ctypes.windll.user32
GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = (
    0x80000, 0x20, 0x80, 0x08000000, 0x8)
HWND_TOPMOST, SWP_FLAGS = -1, 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE

TRANSPARENT = "#010203"
GRAY = "#9AA0A6"

# Placeholders are off by default (a row is drawn only when its translation has arrived). With "show_pending" on, a
# grey placeholder with the original text is drawn only when the translation is still outstanding after this delay,
# so fast translations (and, mostly, lines that turn out to need none) never flash an untranslated row.
PENDING_DELAY_MS_DEFAULT = 1000
PENDING_DELAY_MS_MAX = 10000
# Safety net for the row list (rows normally expire after ``line_seconds`` and the queue upstream is bounded).
MAX_ROWS = 200
# A row whose translation is still running is kept this long even when rows fade sooner, so a slow result is
# still shown instead of being dropped.
PENDING_KEEP_SECONDS = 60.0

# ---------------------------------------------------------------- the look of the rows: that of the game's chat
# Sizes in 1080-high units, measured against the game's chat lines. With overlay.dota_style on they scale with the
# game's height and the rows sit above its chat; off, they scale with the font size of the settings and the rows are
# placed and sized by the overlay settings.
DOTA_FONT_UNITS = 17.4
DOTA_NAME_SCALE = 1.017      # names are drawn a touch larger than the message
DOTA_ROW_UNITS = 25.0        # one chat line (measured on 1080p and 4K screenshots; the master project says 25.5)
DOTA_ICON = (40.0, 24.0)     # hero portrait
DOTA_FACE_LEFT = 6.25        # portrait, from the left edge of the line
DOTA_TEXT_AFTER_FACE = 44.6  # text, from the left edge of the portrait
DOTA_TAG_GAP, DOTA_COLON_GAP = 3.7, 4.3
DOTA_BODY, DOTA_TAG, DOTA_ORIGINAL, SHADOW = "#FAEAC9", "#FBE6B9", "#C8BBA1", "#000001"
DOTA_INLINE = "#CFE8FA"      # the translation drawn after the game's own line (experimental mode)
MAX_GAME_LINES = 40          # chat lines of the game that the experimental mode keeps track of
# With "fade like the game's chat" a line goes when the game's own line does, counted from when it was said.
DOTA_FONT = "Segoe UI"      # a system font; the game's own typeface is not read from its files
GAME_LINE_SECONDS = 7.0
LATE_MIN_SECONDS = 2.5       # ...but a translation that arrives late stays long enough to be read


class Row(list):
    """Overlay segments ``[(text, colour), ...]`` that also carry the parts the game-like look draws separately:
    ``tag``, ``name``, ``color``, ``text``, ``original``, ``note``, ``pending``, ``own_time``."""

    def __init__(self, segments, parts: dict | None = None):
        super().__init__(segments)
        self.parts = parts


class _Look(NamedTuple):
    scale: float
    name: object     # tkinter fonts
    text: object
    pending: object
    light: object


def pending_delay_seconds(cfg: dict) -> float | None:
    """Seconds a pending row stays hidden; ``None`` = never draw pending rows (only finished translations)."""
    if not cfg.get("show_pending", False):
        return None
    try:
        ms = float(cfg.get("pending_show_delay_ms", PENDING_DELAY_MS_DEFAULT))
    except (TypeError, ValueError):
        ms = float(PENDING_DELAY_MS_DEFAULT)
    if ms != ms:  # NaN
        ms = float(PENDING_DELAY_MS_DEFAULT)
    return max(0.0, min(float(PENDING_DELAY_MS_MAX), ms)) / 1000.0


PENDING_DELAY_CHOICES_MS = (0, 300, 600, 1000, 2000)  # the Settings menu entries


def nearest_pending_delay(value, choices=PENDING_DELAY_CHOICES_MS, default: int = PENDING_DELAY_MS_DEFAULT) -> int:
    """The menu entry closest to a stored delay (a hand-edited config value never breaks the menu)."""
    try:
        ms = float(value)
    except (TypeError, ValueError):
        ms = float(default)
    if ms != ms:  # NaN
        ms = float(default)
    return min(choices, key=lambda choice: abs(choice - ms))


def row_is_drawn(row: dict) -> bool:
    """A finished row is always drawn; a pending one only after its delay elapsed (``revealed``)."""
    return (not row.get("pending")) or bool(row.get("revealed"))


def overlay_bounds(client: tuple[int, int, int, int], cfg: dict) -> tuple[int, int, int, int]:
    """Return (x, y, width, height) for an overlay inside a Dota client rect.

    x_frac/y_frac retain their original meaning: x is measured from the left
    edge and y_frac is the bottom edge, both relative to the game client.
    Bounds are clamped so the overlay cannot extend outside a smaller window.
    """
    left, top, client_width, client_height = map(int, client)
    if client_width <= 0 or client_height <= 0:
        raise ValueError("Dota client rectangle must have positive dimensions")
    width = max(1, min(client_width, int(client_width * float(cfg["width_frac"]))))
    height = max(1, min(client_height, int(client_height * 0.30)))
    x = left + int(client_width * float(cfg["x_frac"]))
    bottom = top + int(client_height * float(cfg["y_frac"]))
    x = min(max(left, x), left + client_width - width)
    y = min(max(top, bottom - height), top + client_height - height)
    return x, y, width, height


def geometry_string(bounds: tuple[int, int, int, int]) -> str:
    """Tk geometry including signed desktop coordinates (for secondary monitors)."""
    x, y, width, height = bounds
    return f"{width}x{height}{x:+d}{y:+d}"


def overlay_should_be_visible(enabled: bool, hide_when_unfocused: bool, focused: bool,
                              preview_active: bool = False) -> bool:
    """Keep the settings preview usable without weakening normal focus behavior."""
    return bool(enabled and (preview_active or not hide_when_unfocused or focused))


def _dota_client_window(api) -> tuple[int, tuple[int, int, int, int], bool] | None:
    """Read only the Dota top-level window's client bounds and foreground state."""
    hwnd = api.FindWindowW(None, "Dota 2")
    if not hwnd:
        return None
    rect = wt.RECT()
    if not api.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    point = wt.POINT(0, 0)
    if not api.ClientToScreen(hwnd, ctypes.byref(point)):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None
    return int(hwnd), (int(point.x), int(point.y), int(width), int(height)), (
        int(api.GetForegroundWindow() or 0) == int(hwnd))


class Overlay:
    _look: _Look | None = None     # fonts and scale of the rows; set by the first layout
    _rows_top: int | None = None   # top of the drawn rows inside the window (None = nothing drawn)
    # experimental inline mode (see __init__); class-level defaults so a bare Overlay behaves as "off"
    game: list = []
    _inline = False
    _inline_sig: tuple = ()

    def __init__(self, master: tk.Misc, cfg: dict, enabled: bool = True):
        self.cfg = dict(cfg)
        self.q: queue.Queue = queue.Queue()
        # Each row has a stable id so a pending line can be replaced in place
        # when its translation arrives, even if later lines finish first.
        self.lines: list[dict] = []
        # Experimental "translation after the game's own line": every chat line of the game (translated or not),
        # oldest first, so each translation lands on the row of its own line.
        self.game: list[dict] = []
        self._inline = False
        self._inline_sig: tuple = ()
        self._rows_bottom = 0
        self._inline_bottom = 0
        self.enabled = enabled
        self._visible = False
        self._preview_until = 0.0
        self._last_bounds: tuple[int, int, int, int] | None = None
        self._last_client_rect: tuple[int, int, int, int] | None = None
        self._active_resolution_key: str | None = None
        self._effective_cfg = dict(self.cfg)
        self._look_key = None
        self._dirty = False

        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.config(bg=TRANSPARENT)
        self.win.attributes("-transparentcolor", TRANSPARENT)
        self.canvas = tk.Canvas(self.win, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self._layout()
        self.win.update_idletasks()
        self.hwnd = self._make_click_through()
        # Start hidden until focus policy confirms Dota is actually foreground.
        self.win.withdraw()
        self.win.after(100, self._tick)
        self.win.after(2000, self._keep_on_top)

    # ---------- settings and position ----------
    @property
    def active_resolution_key(self) -> str | None:
        return self._active_resolution_key

    def effective_config(self) -> dict:
        """Return the active resolution layout for synchronizing settings controls."""
        if self._last_client_rect and self.cfg.get("follow_dota_window", True):
            _left, _top, width, height = self._last_client_rect
            return effective_layout(self.cfg, width, height)
        return dict(self._effective_cfg)

    def _layout(self, client: tuple[int, int, int, int] | None = None):
        if client is not None and self.cfg.get("follow_dota_window", True):
            area = client
            c = effective_layout(self.cfg, client[2], client[3])
        else:
            area = (0, 0, self.win.winfo_screenwidth(), self.win.winfo_screenheight())
            c = dict(self.cfg)
        self._effective_cfg = c
        game_look = bool(self.cfg.get("dota_style", False))
        inline = game_look and inline_active(self.cfg)
        # Snapped to the game's chat: position, width and font settings do not apply.
        # In the experimental inline mode the window also covers the game's lines box.
        bounds = (dota_inline_bounds(area) if inline else dota_bounds(area)) if game_look else overlay_bounds(area, c)
        x, y, self.w, self.h = bounds
        self._inline = inline
        self._rows_bottom, self._inline_bottom = self.h, self.h
        if inline:
            unit = area[3] / 1080.0
            self._rows_bottom = max(1, min(self.h, area[1] + round(DOTA_CHAT_BOTTOM * unit) - y))
            self._inline_bottom = area[1] + round(DOTA_INLINE_BOTTOM * unit) - y
        geometry = geometry_string(bounds)
        if bounds != self._last_bounds:
            self.win.geometry(geometry)
            self.canvas.config(width=self.w, height=self.h)
            self._last_bounds = bounds
            self._dirty = True
        fonts_key = (c["font_family"], int(c["font_size"]))
        if fonts_key != getattr(self, "_fonts_key", None):  # this runs every tick: new Tk fonts only when they change
            self.font = tkfont.Font(family=c["font_family"], size=int(c["font_size"]), weight="bold")
            self.small = tkfont.Font(family=c["font_family"], size=max(8, int(c["font_size"]) - 3))
            self._fonts_key = fonts_key
        if game_look:
            self._set_look(area[3] / 1080.0)
        else:  # the same look, at the size of the settings
            self._set_look(self._font_pixels(int(c["font_size"])) / DOTA_FONT_UNITS, c["font_family"])

    def _font_pixels(self, points: int) -> float:
        """A font size of the settings (points) in pixels, as Tk sizes it on this screen."""
        try:
            pixels = float(self.win.winfo_fpixels(f"{points}p"))
        except Exception:
            pixels = 0.0
        return pixels if pixels > 0 else points * 96.0 / 72.0

    def _set_look(self, scale: float | None, family: str = DOTA_FONT):
        """Fonts of the rows for this scale (1 = the game's chat at 1080p); portraits are resized with it."""
        key = None
        if scale is not None:
            key = (round(scale, 4), family)
        if key == self._look_key:
            return
        self._look_key = key
        if key is None:
            self._look = None
        else:
            size = -max(9, round(DOTA_FONT_UNITS * scale))
            self._look = _Look(
                scale,
                tkfont.Font(family=family, size=-max(9, round(DOTA_FONT_UNITS * DOTA_NAME_SCALE * scale)),
                            weight="bold"),
                tkfont.Font(family=family, size=size, weight="bold"),
                tkfont.Font(family=family, size=size, weight="bold", slant="italic"),
                tkfont.Font(family=family, size=size, weight="normal"))
        for line in self.lines:
            line["photo"] = self._photo(line["icon"])
        self._dirty = True

    def _make_click_through(self) -> int:
        hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT
                              | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST)
        return hwnd

    def _sync_window_state(self):
        """Track Dota's current client rect and apply the configured focus policy."""
        dota = _dota_client_window(user32)
        client = dota[1] if dota else None
        focused = bool(dota and dota[2])
        self._last_client_rect = client
        self._active_resolution_key = (resolution_key(client[2], client[3]) if client else None)
        if self.cfg.get("follow_dota_window", True) and client is not None:
            self._layout(client)
        elif self.cfg.get("follow_dota_window", True) or self._last_bounds is None:
            self._layout()

        preview_active = time.monotonic() < self._preview_until
        should_show = overlay_should_be_visible(
            self.enabled, bool(self.cfg.get("hide_when_unfocused", True)), focused, preview_active)
        if should_show and not self._visible:
            self.win.deiconify()
            self._make_click_through()
            self._visible = True
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        elif not should_show and self._visible:
            self.win.withdraw()
            self._visible = False

    def _keep_on_top(self):
        if self._visible:
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        self.win.after(2000, self._keep_on_top)

    def release(self):
        """Lets go of every Tk object (on the Tk thread, after its main loop ended). The engine, the speaker reader
        and their threads keep this object a little longer, and a Tk object freed on another thread makes Tcl abort
        the process. Later calls from those threads stay harmless: they only queue or read plain values."""
        self._visible, self._rows_top, self._look, self._look_key, self._fonts_key = False, None, None, None, None
        self.lines, self.game = [], []          # their portraits are Tk images
        self.win = self.canvas = self.font = self.small = None

    # ---------- API thread-safe ----------
    def covers(self, box: tuple[float, float, float, float]) -> bool:
        """Is anything of the overlay drawn over this part of the screen? (Safe to call from any thread.)"""
        bounds, top = getattr(self, "_last_bounds", None), self._rows_top
        if top is None or not bounds or not getattr(self, "_visible", False):
            return False
        x, y, width, height = bounds
        return box[0] < x + width and x < box[2] and box[1] < y + height and y + top < box[3]

    def push(self, segments: list[tuple[str, str]], icon: bytes | None = None):
        """segments = [(text, color), ...]; color GRAY = small secondary line.
        icon = PNG of the hero portrait (optional)."""
        self.q.put(("line", (None, segments, icon, False, time.time())))

    def push_pending(self, identifier: int, segments: list[tuple[str, str]], icon: bytes | None = None):
        """Register a line whose translation is running. Its grey placeholder (original text) is drawn only if
        the translation is still outstanding after ``overlay.pending_show_delay_ms`` (and ``show_pending`` is on);
        a fast ``complete_pending`` or a ``remove_pending`` before that means it is never drawn at all."""
        # The time is stamped here (not when the 100 ms tick picks the item up): the placeholder delay counts
        # from the moment the line was accepted.
        self.q.put(("line", (identifier, segments, icon, True, time.time())))

    def complete_pending(self, identifier: int, segments: list[tuple[str, str]], icon: bytes | None = None):
        """Replace a pending line in place; never append a duplicate if it expired."""
        self.q.put(("complete", (identifier, segments, icon)))

    def remove_pending(self, identifier: int):
        """Remove a pending line when it does not need translation."""
        self.q.put(("remove", identifier))

    def note_game_line(self, identifier: int, parts: dict):
        """A line of the game's chat (experimental inline mode): ``parts`` = tag, name, color, text as the game
        shows it. Every chat line is noted, translated or not, because each takes room in the game's box."""
        self.q.put(("game", (identifier, dict(parts), time.time())))

    def set_game_translation(self, identifier: int, text: str, name: str | None = None):
        """The translation that is drawn in brackets after that line of the game. ``name`` is the speaker's name
        when it became known after the line was noted (it decides where the line's text ends)."""
        self.q.put(("gtrans", (identifier, text, name)))

    def _photo(self, icon: bytes | None):
        if not icon:
            return None
        try:
            img = Image.open(io.BytesIO(icon))
            look = self._look
            if look:  # the game's portrait shape: cropped to it, not squeezed
                size = tuple(max(1, round(side * look.scale)) for side in DOTA_ICON)
                img = ImageOps.fit(img.convert("RGB"), size, Image.LANCZOS)
            else:
                h = int(self.font.metrics("linespace") * 1.75)
                img = img.resize((max(1, round(img.width * h / img.height)), h), Image.LANCZOS)
            return ImageTk.PhotoImage(img, master=self.win)
        except Exception:
            return None

    def set_enabled(self, enabled: bool):
        self.q.put(("enabled", enabled))

    def toggle(self):
        self.q.put(("enabled", None))

    def preview(self, seconds: float = 6.0):
        """Temporarily show the overlay preview while the settings window is focused."""
        self.q.put(("preview", max(1.0, min(15.0, float(seconds)))))

    def apply_cfg(self, cfg: dict):
        self.q.put(("cfg", dict(cfg)))

    # ---------- bucle ----------
    def _tick(self):
        changed = False
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "line":
                    identifier, segs, icon, pending, *stamp = data  # older producers sent no timestamp
                    now = time.time()
                    delay = pending_delay_seconds(self.cfg) if pending else 0.0
                    said = stamp[0] if stamp else now
                    parts = getattr(segs, "parts", None) or {}
                    self.lines.append({"id": identifier, "time": now, "segments": segs,
                                       "icon": icon, "photo": self._photo(icon), "pending": pending,
                                       # None = never revealed while pending (show_pending off)
                                       "visible_after": None if delay is None else said + delay,
                                       "revealed": False, "said": said,
                                       # not a line of the game's chat (voice, preview): it keeps its own time
                                       "own_time": bool(parts.get("own_time"))})
                elif kind == "complete":
                    identifier, segs, icon = data
                    for line in reversed(self.lines):
                        if line["id"] == identifier and line["pending"]:
                            line["segments"] = segs
                            line["pending"] = False
                            line["time"] = time.time()
                            if icon is not None:
                                line["icon"] = icon
                                line["photo"] = self._photo(icon)
                            break
                elif kind == "remove":
                    for line in self.lines:
                        if line["id"] == data and line["pending"] and line.get("revealed"):
                            # The only way a line that needed no translation can show up on the overlay.
                            log.info("overlay: a placeholder was drawn for %.1f s and taken back (the line needed "
                                     "no translation)", max(0.0, time.time() - (line.get("visible_after") or 0.0)))
                    self.lines = [line for line in self.lines
                                  if not (line["id"] == data and line["pending"])]
                elif kind == "game":
                    identifier, parts, said = data
                    self.game = (self.game + [{"id": identifier, "parts": parts, "said": said,
                                               "translation": None, "time": said}])[-MAX_GAME_LINES:]
                elif kind == "gtrans":
                    identifier, text, name = data
                    for entry in reversed(self.game):
                        if entry["id"] == identifier:
                            entry["translation"], entry["time"] = text, time.time()
                            if name:
                                entry["parts"] = {**entry["parts"], "name": name}
                            break
                elif kind == "enabled":
                    self.enabled = (not self.enabled) if data is None else bool(data)
                elif kind == "preview":
                    self._preview_until = max(self._preview_until, time.monotonic() + data)
                elif kind == "cfg":
                    self.cfg = data
                    self._layout()  # the font changed: rescale icons
                    for line in self.lines:
                        line["photo"] = self._photo(line["icon"])
                changed = True
        except queue.Empty:
            pass
        now = time.time()
        alive = [line for line in self.lines if not self._expired(line, now)]
        if len(alive) != len(self.lines):
            self.lines, changed = alive, True
        # A placeholder whose delay just elapsed becomes visible (no timers: this tick is the clock).
        for line in self.lines:
            if not line["pending"]:
                continue
            if self._game_timed(line) and now - line.get("said", line["time"]) >= GAME_LINE_SECONDS:
                # The game's line is gone, so the placeholder goes too; the translation is still awaited.
                changed = changed or bool(line.get("revealed"))
                line["revealed"], line["visible_after"] = False, None
            elif not line.get("revealed") and line.get("visible_after") is not None and now >= line["visible_after"]:
                line["revealed"] = True
                changed = True
        if self._trim_rows():
            changed = True
        signature = self._inline_signature(now)
        if signature != self._inline_sig:  # a translation appeared, or its time ran out
            self._inline_sig, changed = signature, True
        if changed or getattr(self, "_dirty", False):
            self._dirty = False
            try:
                self._redraw()
            except Exception:  # a drawing problem must not stop the clock (rows would never expire)
                log.exception("overlay: could not draw the rows")
        self._sync_window_state()
        self.win.after(100, self._tick)

    def _game_timed(self, line: dict) -> bool:
        return bool(self.cfg.get("dota_style", False) and self.cfg.get("dota_fade", True)
                    and not line.get("own_time"))

    def _expired(self, line: dict, now: float) -> bool:
        if self._game_timed(line):
            said = line.get("said", line["time"])
            if line["pending"]:
                return now - said >= PENDING_KEEP_SECONDS
            # ``time`` is when the translation arrived.
            return now >= max(said + GAME_LINE_SECONDS, line["time"] + LATE_MIN_SECONDS)
        limit = float(self.cfg["line_seconds"])
        if line["pending"] and not line.get("revealed"):
            limit = max(limit, PENDING_KEEP_SECONDS)
        return now - line["time"] >= limit

    def drawn_lines(self) -> list[dict]:
        """The rows currently visible, oldest first (hidden placeholders are not drawn)."""
        return [line for line in self.lines if row_is_drawn(line)]

    def _trim_rows(self) -> bool:
        """Keep at most ``max_lines`` VISIBLE rows. A hidden placeholder never evicts a visible row: if it
        ends up removed or unchanged, nothing was pushed out for it."""
        changed = False
        limit = max(1, int(self.cfg.get("max_lines", 8)))
        excess = len(self.drawn_lines()) - limit
        if excess > 0:
            kept = []
            for line in self.lines:
                if excess > 0 and row_is_drawn(line):
                    excess -= 1
                    continue
                kept.append(line)
            self.lines, changed = kept, True
        if len(self.lines) > MAX_ROWS:
            self.lines, changed = self.lines[-MAX_ROWS:], True
        return changed

    def _text(self, x, y, txt, color, font, tag):
        width = max(50, self.w - x - 6)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):  # outline so the text reads over any background
            self.canvas.create_text(x + dx, y + dy, text=txt, fill="#000001", font=font,
                                    anchor="nw", width=width, tags=tag)
        return self.canvas.create_text(x, y, text=txt, fill=color, font=font, anchor="nw", width=width, tags=tag)

    def _draw_line(self, segs, tag, photo=None):
        x0 = 4
        if photo is not None:
            pw, ph = photo.width(), photo.height()
            self.canvas.create_rectangle(3, 0, 4 + pw, 1 + ph, outline="#000001", tags=tag)
            self.canvas.create_image(4, 1, image=photo, anchor="nw", tags=tag)
            x0 = 4 + pw + 8
        x, y = x0, 0
        for txt, color in segs:
            small = color == GRAY
            f = self.small if small else self.font
            if small:
                text_bbox = [self.canvas.bbox(i) for i in self.canvas.find_withtag(tag)
                             if self.canvas.type(i) == "text"]
                bottom = max((b[3] for b in text_bbox if b), default=0)
                x, y = x0 + 4, bottom
            item = self._text(x, y, txt, color, f, tag)
            bb = self.canvas.bbox(item)
            if not small and bb:
                x = bb[2] + 4
                if x > self.w * 0.6:
                    x, y = x0, bb[3]

    def _shadowed(self, x, y, txt, color, font, tag, width=None):
        """Text the way the game draws it: a hard drop shadow, no outline."""
        scale = self._look.scale
        options = {"text": txt, "font": font, "anchor": "nw", "tags": tag}
        if width:
            options["width"] = width
        for dx, dy in ((1.5, 2.0), (1.0, 1.5)):
            self.canvas.create_text(x + max(1, round(dx * scale)), y + max(1, round(dy * scale)),
                                    fill=SHADOW, **options)
        return self.canvas.create_text(x, y, fill=color, **options)

    @staticmethod
    def _fitted(text: str, font, room: float) -> str:
        """``text`` cut short with … if it is wider than ``room`` (a long name on a narrow overlay)."""
        if font.measure(text) <= room:
            return text
        while len(text) > 1 and font.measure(text + "…") > room:
            text = text[:-1]
        return text + "…"

    def _draw_dota_row(self, parts: dict, tag: str, photo, look: _Look):
        """One line laid out like the game's chat: portrait, [tag] name: message (original) note."""
        s = look.scale
        pitch = round(DOTA_ROW_UNITS * s)
        x = round(DOTA_FACE_LEFT * s)
        if photo is not None:
            top = max(1, (pitch - photo.height()) // 2)
            self.canvas.create_rectangle(x - 1, top - 1, x + photo.width(), top + photo.height(),
                                         outline=SHADOW, tags=tag)
            self.canvas.create_image(x, top, image=photo, anchor="nw", tags=tag)
            x += round(DOTA_TEXT_AFTER_FACE * s)
        start = x
        linespace = look.text.metrics("linespace")
        y = max(0, (pitch - linespace) // 2)

        def piece(txt, color, font, left, top, wrap=False):
            width = max(50, self.w - left - 6) if wrap else None
            item = self._shadowed(left, top, txt, color, font, tag, width)
            return self.canvas.bbox(item) or (left, top, left, top)

        if parts.get("tag"):
            x = piece(parts["tag"], DOTA_TAG, look.name, x, y)[2] + round(DOTA_TAG_GAP * s)
        if parts.get("name"):
            colon = look.name.measure(":")
            if x > start and x + look.name.measure(parts["name"]) + colon > self.w - 6:  # narrow overlay
                x, y = start, y + linespace
            name = self._fitted(parts["name"], look.name, self.w - 6 - x - colon)
            x = piece(name, parts.get("color") or DOTA_BODY, look.name, x, y)[2] + round(0.5 * s)
            x = piece(":", DOTA_BODY, look.name, x, y)[2] + round(DOTA_COLON_GAP * s)
        if x > self.w * 0.6:  # a very long name: the message starts on the next line
            x, y = start, y + linespace
        box = piece(parts.get("text") or "", DOTA_BODY, look.pending if parts.get("pending") else look.text,
                    x, y, wrap=True)
        end, bottom, one_line = box[2], box[3], box[3] - box[1] < 1.6 * linespace
        for value, color in ((f"({parts['original']})" if parts.get("original") else "", DOTA_ORIGINAL),
                             (parts.get("note") or "", GRAY)):
            if not value:
                continue
            gap = round(4 * s)
            if one_line and end + gap + look.light.measure(value) <= self.w - 6:
                end = piece(value, color, look.light, end + gap, y)[2]
            else:
                box = piece(value, color, look.light, start, bottom, wrap=True)
                y, end, bottom, one_line = box[1], box[2], box[3], box[3] - box[1] < 1.6 * linespace

    def _inline_visible(self, entry: dict, now: float) -> bool:
        """Is this line's translation on screen now? It goes when the game's line does (about the same timer)."""
        if not entry.get("translation"):
            return False
        if self.cfg.get("dota_fade", True):
            return now < max(entry["said"] + GAME_LINE_SECONDS, entry["time"] + LATE_MIN_SECONDS)
        return now - entry["time"] < float(self.cfg.get("line_seconds", 12))

    def _inline_signature(self, now: float) -> tuple:
        if not (self._inline and self._look):
            return ()
        return tuple(entry["id"] for entry in self.game if self._inline_visible(entry, now))

    def _draw_inline(self, now: float):
        """The bracketed translations, each on the row of the game's line it belongs to."""
        look = self._look
        s = look.scale
        base = round(DOTA_INLINE_TEXT_LEFT * s)  # the game always draws a portrait before the tag
        entries = []
        for entry in self.game:
            parts = entry["parts"]
            x = base
            if parts.get("tag"):
                x += look.name.measure(parts["tag"]) + round(DOTA_TAG_GAP * s)
            else:  # all chat: the game draws no tag, its name starts a little right of where the tag would
                x += round(DOTA_INLINE_UNTAGGED_INDENT * s)
            if parts.get("name"):
                x += look.name.measure(parts["name"]) + round(0.5 * s) + look.name.measure(":") \
                    + round(DOTA_COLON_GAP * s)
            shown = entry["translation"] if self._inline_visible(entry, now) else None
            entries.append(inline_layout.Entry(x, parts.get("text") or "", shown))
        dx, dy = inline_nudge(self.cfg)
        pitch = round(DOTA_INLINE_ROW_UNITS * s)
        placed = inline_layout.place(
            entries, look.text.measure, pitch=pitch, linespace=look.text.metrics("linespace"),
            line_width=DOTA_INLINE_LINE_WIDTH * s, right=self.w - 6 - dx * s,
            bottom=self._inline_bottom + dy * s, height=DOTA_INLINE_HEIGHT * s, gap=round(4 * s))
        for item in placed:
            self._shadowed(round(item.x + dx * s), round(item.y), item.text, DOTA_INLINE, look.text, "inline")

    def _redraw(self):
        self.canvas.delete("all")
        look = self._look
        y, top = (self._rows_bottom if self._inline else self.h), None
        for i, line in enumerate(reversed(self.drawn_lines())):
            tag = f"L{i}"
            parts = getattr(line["segments"], "parts", None) if look else None
            if parts:
                self._draw_dota_row(parts, tag, line["photo"], look)
            else:
                self._draw_line(line["segments"], tag, line["photo"])
            bbox = self.canvas.bbox(tag)
            if parts:  # the game's line pitch; a wrapped row takes what it needs
                pitch = round(DOTA_ROW_UNITS * look.scale)
                y -= pitch if not bbox or bbox[3] <= pitch * 1.25 else bbox[3] + round(2 * look.scale)
            else:
                y -= ((bbox[3] - bbox[1]) if bbox else 20) + 4
            if y < 0:
                self.canvas.delete(tag)
                break
            self.canvas.move(tag, 0, y)
            top = y
        if self._inline and look:
            self._draw_inline(time.time())
            box = self.canvas.bbox("inline")
            if box:
                top = box[1] if top is None else min(top, box[1])
        self._rows_top = top
