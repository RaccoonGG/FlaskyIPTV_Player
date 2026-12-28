# Security and game-integration boundaries

## Approved game-state source

Incoming game-state information must come from Dota 2's Game State Integration
(GSI) feed. The application installs a small GSI configuration file asking
Dota to POST JSON to `http://127.0.0.1:<port>/`. The Python HTTP server binds
only to `127.0.0.1` and owns its port (no `SO_REUSEADDR`; exclusive bind on
Windows), accepts only the root POST endpoint, requires a bounded
`Content-Length`, limits the body size, and parses JSON before processing it.

Every payload must also carry the per-install token that the app writes into the
GSI cfg (`"auth" { "token" "..." }`, generated with `secrets.token_urlsafe`). The
check is constant-time and applies to the malformed-body recovery path as well.
Requests that include an `Origin` header (browsers always do on cross-origin
POSTs) or a `Host` other than the loopback listener are refused before the body
is read. The token is not a defence against malware running as the same user
(it can read the cfg file); it stops web pages, DNS rebinding and other
programs from injecting fake chat, names or match changes.

The GSI configuration requests only these sections:

- `provider`
- `map`
- `player`
- `hero`
- `events`

The application consumes chat events and optional player/hero metadata from
those payload sections. Player names and hero identifiers are only used for
local display; translation providers receive message text only. Steam IDs are
not read, stored, or transmitted by the GSI parser.

## Strictly prohibited implementation techniques

Do not add or port any of the following:

- `OpenProcess` for inspecting the Dota process;
- `ReadProcessMemory`, `WriteProcessMemory`, or their native equivalents;
- memory scanning, pointer scanning, offsets, signatures, or process dumps;
- DLL injection, remote-thread creation, APC injection, or code injection;
- debugger attachment or any memory-based fallback for missing GSI fields.

The master repository's memory-source files and offsets are not source material
for this project. They must not be copied, adapted, or used to guide a feature.
The system-tray icon uses the `pystray` package (the standard Windows notification-area API); it neither reads nor
inspects any other process. `tests/test_win32_allowlist.py` only covers native calls made by this repository's own
code, so new third-party packages need the same review as any other dependency.
The local language detectors run in-process behind a deadline guard (`app/langdetect/guard.py`), make no network,
process or file-write calls, and are covered by `tests/test_safety_inventory.py`, which also pins the reviewed list of
process-start sites, network hosts and socket/server modules; see `docs/SAFETY_AUDIT.md`.
The CI test `tests/test_security_boundary.py` scans application code, build
tools, `.github/` workflows and root-level scripts across the supported
source-file types for known prohibited APIs and modules. The stronger
`tests/test_win32_allowlist.py` inventories every native function the code resolves from a Windows DLL and fails
on anything that has not been reviewed and added to its allow-list. This is a guardrail, not a proof
that all possible malicious behavior is absent; review changes and dependencies
too. It cannot detect every indirect, dynamically loaded, aliased, or obfuscated
implementation, so code review remains mandatory.

## Other optional desktop features

The app retains separate optional features from the original Python project:

- The overlay is a separate Windows window; it does not draw into Dota's
  process.
- Hero portrait calibration uses Windows screen capture of visible pixels.
  It is not process-memory access. This functionality should remain optional
  and should never be replaced by reading the game process.
- Voice transcription uses Windows process-loopback audio. Process selection
  enumerates the process list to obtain a PID; it does not open a Dota process
  handle, read memory, inspect modules, or write to the process. Voice capture
  remains disabled by default.
- **Dota's files are never read or changed (rule, pinned by `tests/test_no_game_files.py`).** The only thing this
  app does inside Dota's folder is write, and later remove, its one GSI cfg file. No `pak01_*.vpk`, fonts, textures,
  panorama files or replays are opened, and no game file is copied or registered (an early 1.2.18 draft that read
  hero portraits and the chat font from the install was removed before release).
- **Speaker names (1.2.18, optional, off by default)** read only pixels of the visible Dota window while Dota is in
  front: the coloured name strip of the newest chat line. Areas covered by our own overlay are not captured. The crop
  is read by the Windows OCR engine of the OS (optional `winrt-*` packages) and discarded; nothing is saved or sent.
  Without the packages, or when unsure, the speaker is shown by hero name from GSI or seat colour. It never touches
  the game process. The hero icon is still the top-bar crop of "Show hero icons" (unchanged since 1.2.3).
- **Speaker pictures (2.0.3):** "Show hero icons" also copies the portrait in the newest chat line (visible pixels,
  Dota in front, not under our overlay). Copies may be compared with the pictures this app downloaded into its own
  folder (`app/heromatch.py`); they are never compared with, or filled in from, Dota's files or memory.
- **Dota look (1.2.18, optional, off by default)** only changes how *our* overlay window is drawn (system font
  Segoe UI, position above the game's chat from the window geometry we already read). The fade time is a fixed timer.
- **Voice "Listen to" (1.2.18, developer debug)** can point the same process-loopback capture at another program's
  audio (Discord, Steam voice chat, ...). The process is found by *name* in the process list; a user-typed name must
  be a plain `*.exe` file name. The choice lives in memory only, is never written to the config, and every start
  returns to `dota2.exe`. Phrases from other programs are translated but not stored in the history.
- **Audio session list (1.2.20, developer debug)**: the "Listen to" box lists programs that have an audio session, like
  Windows' volume mixer, through Windows' audio session manager (COM). It reads process ids and a playing/quiet state
  only, never opens a process, never reads memory, modules or files of any program, and gives names only from the
  process-name list. Failure or timeout falls back to the built-in presets.
- **Inline overlay (1.2.20, experimental, off by default)** draws the translation in our own window next to where the
  game's chat line is estimated to be, from text the app already has. It does not read the game's screen, memory or
  files to find the line.
- Outgoing chat automation, when explicitly used, pastes clipboard text by
  simulated Windows keyboard events after checking that Dota is foreground.
  It is not a GSI receive path and must remain separately guarded.
- **Hotkeys (2.0.0)** are held only while Dota is in front; the focus is polled, no event hook is installed.
- **The window (2.0.0)** is a local page in Microsoft Edge WebView2 with `connect-src 'none'` and no local server. It
  reaches the program only through the fixed functions of `app/uiapi.py`; chat text in it is data, never markup.
  `GetSystemMetrics` is read once per close to tell a Windows sign-out from a click on X.
- **The window frame (2.0.2, `app/winframe.py`)** works only on the HWND of our own window. It hides it until the page
  is drawn (`DwmSetWindowAttribute` cloak), raises it once (`SetWindowPos` topmost and back, then the existing focus
  call; skipped while Dota is in front) and, unless "Use the Windows title bar" is on, replaces Windows' title bar with
  one drawn by the page: a window *subclass* (`SetWindowSubclass`) of that one window. This is not a hook: it receives
  only that window's messages. Drags read the left/right mouse button state and pointer position
  (`GetAsyncKeyState`, `GetCursorPos`) at the moment our title bar is pressed. Nothing else is read, and no other
  window is touched.

## Network and privacy boundaries

- GSI ingestion is local-only and must not bind to a LAN or public interface.
- Chat text is sent to the translation provider selected by the user. This is
  expected application behavior and must be clearly documented.
- Adaptive pacing normally counts wrapped translation operations, not every
  raw HTTP request. Initial model discovery may issue an additional request;
  therefore the learned operation budget must never be presented as an exact
  provider quota or contractual API request limit.
- Where documented response headers are available, only Anthropic's
  `anthropic-ratelimit-requests-*` and OpenAI's `x-ratelimit-*-requests`
  headers are interpreted as request-count quota hints. Token quota values are
  not converted into request counts. Gemini and arbitrary OpenAI-compatible
  services continue to use observed rate-limit feedback; no undocumented quota
  contract is assumed.
- When GSI player-mode metadata lacks `team_name` / `team_slot`, a valid
  `player_slot` fallback is visibly marked as an estimate in the live UI and
  overlay. Confidence metadata remains local, is not sent to translators, and
  is not persisted in the history database.
- Player names and hero identifiers must not be added to translation prompts.
- Since 1.2.21 the History database has one `player_name` column (the speaker's display name, shown next to the colour). It is written only while the switch `save_player_names` is on (default on), never sent anywhere, and removed with "Clear history". Hero ids/names and the metadata confidence are still never stored (`tests/test_batching.py` pins the column list).
- Do not introduce an undocumented hosted relay or analytics endpoint.
- The only host besides the translation providers, GitHub and the voice-model download is Valve's public image server for hero pictures (`app/heroart.py`): hero names from our own list (plus, since 1.2.23, a hero GSI names in its exact `npc_dota_hero_<name>` form that our list does not know yet: strict name pattern, at most 24 per run), nothing about the user, no redirects, stored in our own folder. Since 1.2.23 one background pass at every start fetches the pictures that are missing (stops after 3 failing pictures in a row or when the switch is turned off; since 1.2.24 one cookie-free connection is reused, paced 0.4 s apart with a retry per picture, and a picture saved by hand into our own folder is accepted). Never read Dota's files instead.
- Update downloads must require HTTPS and a valid matching SHA-256 checksum.

## Review rule

A change that needs information not present in GSI must first be evaluated for
whether the feature can work without additional game access. If it cannot,
leave the feature unavailable or ask the user before proposing another source.
Do not add process-memory inspection as a workaround.
