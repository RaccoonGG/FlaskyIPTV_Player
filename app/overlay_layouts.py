"""Pure helpers for safe, per-resolution overlay placement.

All coordinates are relative to the Dota client rectangle; no process inspection
or memory access is involved.
"""
from __future__ import annotations

import math

LAYOUT_FIELDS = ("x_frac", "y_frac", "width_frac", "position_preset")

# y_frac is the overlay's bottom edge as a fraction of the client height.
PRESETS = {
    "custom": None,
    "top_left": {"x_anchor": "left", "y_bottom": 0.32},
    "top_right": {"x_anchor": "right", "y_bottom": 0.32},
    "middle_left": {"x_anchor": "left", "y_bottom": 0.65},
    "middle_right": {"x_anchor": "right", "y_bottom": 0.65},
    "bottom_left": {"x_anchor": "left", "y_bottom": 0.98},
    "bottom_right": {"x_anchor": "right", "y_bottom": 0.98},
}


def _number(value, default: float, low: float, high: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(parsed):
        return default
    return min(high, max(low, parsed))


def resolution_key(client_width: int, client_height: int) -> str | None:
    """Stable key for a Dota client resolution, excluding desktop monitor offsets."""
    try:
        width, height = int(client_width), int(client_height)
    except (TypeError, ValueError, OverflowError):
        return None
    if width <= 0 or height <= 0:
        return None
    return f"{width}x{height}"


def preset_values(preset: str, width_frac: float) -> dict:
    """Return x/y fractions for a known preset, retaining the selected width."""
    preset = preset if preset in PRESETS else "custom"
    width = _number(width_frac, 0.38, 0.05, 1.0)
    definition = PRESETS[preset]
    if definition is None:
        return {"position_preset": "custom", "width_frac": width}
    x = 0.01 if definition["x_anchor"] == "left" else 1.0 - width
    return {
        "position_preset": preset,
        "x_frac": _number(x, 0.01, 0.0, 1.0),
        "y_frac": _number(definition["y_bottom"], 0.98, 0.0, 1.0),
        "width_frac": width,
    }


def layout_snapshot(cfg: dict) -> dict:
    """Return only layout data safe to persist per resolution."""
    preset = cfg.get("position_preset", "custom")
    if preset not in PRESETS:
        preset = "custom"
    snapshot = {
        "position_preset": preset,
        "width_frac": _number(cfg.get("width_frac"), 0.38, 0.05, 1.0),
    }
    if preset == "custom":
        snapshot["x_frac"] = _number(cfg.get("x_frac"), 0.01, 0.0, 1.0)
        snapshot["y_frac"] = _number(cfg.get("y_frac"), 0.52, 0.0, 1.0)
    return snapshot


def promote_to_custom(overlay_cfg: dict, effective: dict) -> dict:
    """Leave a preset without moving the overlay.

    A preset's x/y/width are computed, not stored. Before the user edits one
    coordinate manually, the *effective* values become the stored custom ones;
    otherwise the untouched coordinates would revert to stale numbers from an
    older custom layout and the overlay would jump.
    """
    overlay_cfg["x_frac"] = _number(effective.get("x_frac"), overlay_cfg.get("x_frac", 0.01), 0.0, 1.0)
    overlay_cfg["y_frac"] = _number(effective.get("y_frac"), overlay_cfg.get("y_frac", 0.52), 0.0, 1.0)
    overlay_cfg["width_frac"] = _number(effective.get("width_frac"), overlay_cfg.get("width_frac", 0.38), 0.05, 1.0)
    overlay_cfg["position_preset"] = "custom"
    return overlay_cfg


def effective_layout(cfg: dict, client_width: int, client_height: int) -> dict:
    """Merge a resolution-specific layout, then resolve a preset if selected."""
    result = dict(cfg)
    key = resolution_key(client_width, client_height)
    layouts = cfg.get("layouts")
    saved = layouts.get(key) if key and isinstance(layouts, dict) else None
    if isinstance(saved, dict):
        for field in LAYOUT_FIELDS:
            if field in saved:
                result[field] = saved[field]

    preset = result.get("position_preset", "custom")
    if preset not in PRESETS:
        preset = "custom"
    if preset != "custom":
        result.update(preset_values(preset, result.get("width_frac", 0.38)))
    else:
        result["x_frac"] = _number(result.get("x_frac"), 0.01, 0.0, 1.0)
        result["y_frac"] = _number(result.get("y_frac"), 0.52, 0.0, 1.0)
        result["width_frac"] = _number(result.get("width_frac"), 0.38, 0.05, 1.0)
        result["position_preset"] = "custom"
    return result


# ---------------------------------------------------------------- "looks like Dota": lined up with the game's chat
# 1080-high units; x from the window's centre line, y from its top. The game's chat window begins at y 620.
DOTA_CHAT_LEFT = -369.0   # left edge of the box the game draws one chat line in
DOTA_CHAT_BOTTOM = 616.0  # just above the game's chat window, so the two never overlap
DOTA_CHAT_WIDTH = 1000.0
DOTA_CHAT_HEIGHT = 340.0


def dota_bounds(client: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """(x, y, width, height) of the overlay above the game's chat, inside the client rectangle."""
    left, top, client_width, client_height = map(int, client)
    if client_width <= 0 or client_height <= 0:
        raise ValueError("Dota client rectangle must have positive dimensions")
    scale = client_height / 1080.0
    width = max(1, min(client_width, round(DOTA_CHAT_WIDTH * scale)))
    height = max(1, min(client_height, round(DOTA_CHAT_HEIGHT * scale)))
    x = left + round(client_width / 2 + DOTA_CHAT_LEFT * scale)
    x = min(max(left, x), left + client_width - width)
    bottom = top + round(DOTA_CHAT_BOTTOM * scale)
    return x, min(max(top, bottom - height), top + client_height - height), width, height


# ---------------------------------------------------------------- experimental: translation after the game's own line
# The window also covers the game's chat lines box (it ends about 162 units under the top of the chat window), so
# the translation can be drawn on the same row as the line it belongs to. Estimated, never measured from the game.
# Measured on two screenshots of the game (units of a 1080-high screen, from the screen centre): portrait left edge
# -363, portrait width 39.7, tag text starts at -317.5 (51.5 right of the line's left edge -369), rows 25.0 apart, the
# newest row's portrait top at 737 (the master project's numbers: -362.25, 39.75, 735.75, 25.5, about -320).
# The row is 25 high and the portrait 24, so the newest row ends at about 736.4 + 0.5 + 25 = 761.
DOTA_INLINE_BOTTOM = 761.0        # bottom of the newest chat line
DOTA_INLINE_ROW_UNITS = 25.0      # one chat line, as measured (the look above keeps the master's 25.5)
DOTA_INLINE_TEXT_LEFT = 51.5      # where the tag/name text starts, from the left edge of the line
# Three more screenshots (1920x1080, 1 unit = 1 px, 2026-12-18) confirm all of the above: portrait box x 597..636 (-363,
# 40 wide), newest row's portrait top 736, rows 25 apart, the "[Allies]" bracket at x 642 (-318). They also show that a
# line of ALL chat has no tag at all and its name starts 4 units right of where the tag would start (x 646 vs 642).
DOTA_INLINE_UNTAGGED_INDENT = 4.0
DOTA_INLINE_HEIGHT = 162.0                          # the game's lines box
DOTA_INLINE_WIDTH = 1600.0                          # room to the right of the line for the translation
DOTA_INLINE_LINE_WIDTH = 750.0                      # how wide the game lets one line get
INLINE_NUDGE_MAX = 200                              # settings: furthest the translation can be moved (units)


def dota_inline_bounds(client: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """(x, y, width, height) of the overlay when it also covers the game's chat lines, inside the client rectangle."""
    left, top, client_width, client_height = map(int, client)
    if client_width <= 0 or client_height <= 0:
        raise ValueError("Dota client rectangle must have positive dimensions")
    scale = client_height / 1080.0
    x = left + round(client_width / 2 + DOTA_CHAT_LEFT * scale)
    x = min(max(left, x), left + client_width - 1)
    width = max(1, min(left + client_width - x, round(DOTA_INLINE_WIDTH * scale)))
    y_top = round((DOTA_CHAT_BOTTOM - DOTA_CHAT_HEIGHT) * scale)
    y_bottom = round((DOTA_INLINE_BOTTOM + 40.0) * scale)
    height = max(1, min(client_height, y_bottom - y_top))
    return x, top + min(max(0, y_top), client_height - height), width, height


def inline_nudge(cfg: dict) -> tuple[int, int]:
    """The saved x/y nudge of the translation (units), kept in range whatever the file holds."""
    def one(key):
        try:
            value = int(round(float((cfg or {}).get(key, 0))))
        except (TypeError, ValueError, OverflowError):
            return 0
        return max(-INLINE_NUDGE_MAX, min(INLINE_NUDGE_MAX, value))
    return one("dota_inline_dx"), one("dota_inline_dy")


def inline_active(cfg: dict) -> bool:
    """Is the experimental mode on? It needs the game-like look."""
    return bool((cfg or {}).get("dota_style", False) and (cfg or {}).get("dota_inline", False))
