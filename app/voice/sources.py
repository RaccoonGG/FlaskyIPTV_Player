"""Which program the voice feature listens to.

Dota 2 is the default and the only choice that is ever remembered. "Developer debug" in Settings can point
the listener at another program that makes sound (Discord, Steam voice chat...) for testing; that choice lives in
memory only and is Dota 2 again at every start.
"""
from __future__ import annotations

import re

DOTA_EXE = "dota2.exe"
MAX_EXE_LENGTH = 64

# (name shown, executable). Steam voice chat is played by Steam's browser helper, not by steam.exe: the tree of
# steam.exe also contains Dota itself.
PRESETS: tuple[tuple[str, str], ...] = (
    ("Dota 2", DOTA_EXE),
    ("Discord", "Discord.exe"),
    ("Discord PTB", "DiscordPTB.exe"),
    ("Discord Canary", "DiscordCanary.exe"),
    ("Steam voice chat", "steamwebhelper.exe"),
    ("TeamSpeak", "TeamSpeak.exe"),
    ("TeamSpeak 3", "ts3client_win64.exe"),
    ("Mumble", "mumble.exe"),
)
_EXE = re.compile(r"^[\w][\w .+()-]*\.exe$", re.IGNORECASE)


def valid_exe(text) -> bool:
    """A plain program file name (no folders): the only thing ever looked for."""
    return isinstance(text, str) and len(text) <= MAX_EXE_LENGTH and bool(_EXE.match(text.strip())) \
        and text.strip() == text


# Friendly names for common programs that are not presets (shown as "Microsoft Edge (msedge.exe)").
FRIENDLY: dict[str, str] = {
    "msedge.exe": "Microsoft Edge", "chrome.exe": "Google Chrome", "firefox.exe": "Firefox", "brave.exe": "Brave",
    "opera.exe": "Opera", "vivaldi.exe": "Vivaldi", "spotify.exe": "Spotify", "vlc.exe": "VLC",
    "mpv.exe": "mpv",
}
PLAYING_MARK = " \u266a"  # a note: the program is making sound now
RUNNING_MARK = " *"  # the program is open (or has an audio session) but is quiet now
_MARKS = (PLAYING_MARK, RUNNING_MARK)


def app_name(exe: str) -> str:
    """The name to show for a program."""
    for name, known in PRESETS:
        if known.lower() == exe.lower():
            return name
    return exe


def _label_name(exe: str) -> str:
    friendly = FRIENDLY.get(exe.lower())
    return f"{friendly} ({exe})" if friendly else app_name(exe)


def parse_choice(text) -> str | None:
    """The executable behind what was chosen or typed: a preset's name, a ``name.exe``, or ``Name (name.exe)`` as
    the list shows it (with or without the marker); None if it is none of those."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    for mark in _MARKS:  # a running or playing program is marked in the list
        if text.endswith(mark.strip()) and text[:-len(mark.strip())].endswith(" "):
            return parse_choice(text[:-len(mark.strip())])
    for name, exe in PRESETS:
        if text.casefold() in (name.casefold(), exe.casefold()):
            return exe
    if text.endswith(")") and " (" in text:  # "Microsoft Edge (msedge.exe)"
        inner = text[text.rindex(" (") + 2:-1]
        if valid_exe(inner):
            return inner
    return text if valid_exe(text) else None


def choice_label(exe: str, running: set[str] | frozenset[str] = frozenset(),
                 playing: set[str] | frozenset[str] = frozenset()) -> str:
    name = _label_name(exe)
    low = exe.lower()
    if low in {p.lower() for p in playing}:
        return name + PLAYING_MARK
    return name + RUNNING_MARK if low in {r.lower() for r in running} else name


def build_choices(programs=(), running: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """What the "Listen to" box offers: Dota 2, then the programs that have sound (playing ones first), then the
    other presets. ``programs`` is [(exe, playing)] from the audio sessions; ``running`` the open programs' names."""
    programs = [(exe, bool(playing)) for exe, playing in programs if valid_exe(exe)]
    playing = {exe for exe, on in programs if on}
    open_now = set(running) | {exe for exe, _on in programs}
    ordered = [DOTA_EXE] + [exe for exe, _on in programs if exe.lower() != DOTA_EXE]
    seen = {exe.lower() for exe in ordered}
    for _name, exe in PRESETS:
        if exe.lower() not in seen:
            ordered.append(exe)
            seen.add(exe.lower())
    return [choice_label(exe, open_now, playing) for exe in ordered]
