"""Locates Dota 2 and installs/removes the Game State Integration config."""
import re
import winreg
from pathlib import Path

CFG_NAME = "gamestate_integration_dota_chat_translator.cfg"


def _steam_path() -> Path | None:
    for hive, key in [(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")]:
        try:
            with winreg.OpenKey(hive, key) as k:
                for val in ("SteamPath", "InstallPath"):
                    try:
                        return Path(winreg.QueryValueEx(k, val)[0])
                    except OSError:
                        pass
        except OSError:
            pass
    return None


def normalize(folder: str | Path) -> Path | None:
    """Accepts the 'dota 2 beta' root folder or '.../game/dota' and returns '.../game/dota'."""
    if not folder:
        return None
    p = Path(folder)
    for cand in (p, p / "game" / "dota", p / "dota"):
        if (cand / "cfg").is_dir() and cand.name.lower() == "dota":
            return cand
    return None


def find_dota_dir() -> Path | None:
    steam = _steam_path()
    if not steam:
        return None
    libs = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
            libs.append(Path(m.group(1).replace("\\\\", "\\")))
    for lib in libs:
        d = normalize(lib / "steamapps" / "common" / "dota 2 beta")
        if d:
            return d
    return None


def cfg_path(dota_dir: Path) -> Path:
    return dota_dir / "cfg" / "gamestate_integration" / CFG_NAME


def is_valid_token(token: str) -> bool:
    """Only URL-safe token characters may enter the VDF file (no quotes/newlines)."""
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,128}", token) is not None


def _valid_token(token: str) -> str:
    token = str(token or "")
    if token and not is_valid_token(token):
        raise ValueError("invalid GSI token")
    return token


def cfg_content(port: int, token: str = "") -> str:
    """GSI cfg text. With a token Dota echoes it back in an ``auth`` section of
    every payload, which the local receiver requires (see app/gsi.py)."""
    token = _valid_token(token)
    auth = f'''    "auth"
    {{
        "token"  "{token}"
    }}
''' if token else ""
    return f'''"Dota Chat Translator"
{{
    "uri"        "http://127.0.0.1:{port}/"
    "timeout"    "5.0"
    "buffer"     "0.1"
    "throttle"   "0.1"
    "heartbeat"  "10.0"
{auth}    "data"
    {{
        "provider"  "1"
        "map"       "1"
        "player"    "1"
        "hero"      "1"
        "events"    "1"
    }}
}}
'''


def is_installed(dota_dir: Path | None, port: int, token: str = "") -> bool:
    if not dota_dir:
        return False
    p = cfg_path(dota_dir)
    try:
        return p.read_text(encoding="utf-8") == cfg_content(port, token)
    except OSError:
        return False


LEGACY_NAMES = ["gamestate_integration_free_translator.cfg"]


def install(dota_dir: Path, port: int, token: str = "") -> Path:
    for old in LEGACY_NAMES:  # earlier development versions
        try:
            (dota_dir / "cfg" / "gamestate_integration" / old).unlink()
        except OSError:
            pass
    p = cfg_path(dota_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(cfg_content(port, token), encoding="utf-8")
    return p


def uninstall(dota_dir: Path) -> bool:
    p = cfg_path(dota_dir)
    if p.exists():
        p.unlink()
        return True
    return False
