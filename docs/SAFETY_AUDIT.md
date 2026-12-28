# Safety audit — v1.2.9 (2026-12-01)

Scope: everything added since the original port (v1.2.3) — GSI authentication, single-instance guard, tray icon, the
AI-provider changes, and especially the **local language detectors** (fastText, CLD3) — checked for (1) any effect on
Dota 2, (2) whether anything runs or reaches outside our exe, (3) what happens when a detector hangs or crashes.
Method: static inventory (AST) of v1.2.3 vs now, runtime tracing, native-binary inspection (Linux **and** the Windows
wheels), fault injection, fuzzing, and new regression tests. Everything below was executed, not assumed.

## 1. Short answers

| Your question | Answer |
|---|---|
| Do the new updates interfere with Dota? | **No.** Compared with v1.2.3 the only new native call is `SetEvent` on **our own** named event (single-instance guard). No new process is started, no new network host is contacted, nothing new touches Dota's window, files or memory. |
| Do they only work inside our exe? | **Yes.** The detectors run in-process on a helper thread (no child process), perform no network, process-start or file-write operations, and the native libraries import nothing capable of it (checked in the actual Windows binaries). |
| Does the exe still only pull GSI for translation? | **Incoming chat: yes — GSI only** (`GSIServer → Engine.on_message` is the single entry; a test enforces it). Other text that gets translated: what *you* type in our compose box, and optional voice transcripts (**off by default**). |
| Is the overlay only drawn after translation? | **No — and this is the cause of the overlay finding in §6.** Since the port, every accepted line is drawn at once as a grey placeholder with the *original* text, then replaced by the translation. |
| Detector hangs? | **Was a real problem, now fixed.** A hung detector blocked the GSI handler thread (no HTTP answer to Dota, every later chat line stuck) — reproduced. Now: 0.3 s deadline, instant fail-open afterwards, automatic recovery. |
| Detector crashes? | Python exceptions: contained (translate normally). **A native crash (segfault) would take our exe down, because the detectors are in-process** — Dota is not affected. 160,000 fuzzed inputs produced no crash in either detector. |

## 2. What the exe does to/with Dota (complete surface)

All of this existed in the base app/port; nothing was added by the recent updates.

| Surface | What exactly | Default | Control in Settings |
|---|---|---|---|
| **GSI** (the data source) | Dota POSTs JSON to **our** receiver on `127.0.0.1:<port>`; payload limited to `provider, map, player, hero, events`; requests need our token, no `Origin`/foreign `Host` | on | port |
| **Dota's `cfg` folder** | Writes **one** file `gamestate_integration_dota_chat_translator.cfg` (and deletes one older name of *this* app). Never touches other tools' cfg files (test: `DotaFolderFootprintTests`). Finds Dota via the Steam registry key + `libraryfolders.vdf` (read-only) | auto-install on | install/remove button |
| **Overlay** | Our own transparent, click-through, top-most window. Reads Dota's window **geometry/focus only** (`FindWindowW`, `GetClientRect`, `ClientToScreen`, `GetForegroundWindow`); moves *only our* window | on | overlay section |
| **Hero portraits** | Screen-captures a small strip of Dota's top bar and, since 2.0.3, the portrait in the newest chat line (`ImageGrab` — visible pixels, no memory access) to show the speaker's hero icon | **on** | **"Show hero icons" switch** |
| **Hero pictures (1.2.19, new network host)** | One HTTPS GET per hero to Valve's public web image server `cdn.cloudflare.steamstatic.com` (the same pictures Valve's web pages show), from `app/heroart.py` only. Hero name from our own list; no token, cookie or user data; no redirects; size-capped, decoded and re-encoded with Pillow, stored in `%APPDATA%\DotaChatTranslator\hero_art\`. Nothing from Dota's folder. Worker threads are one-shot, max 3 at once, failures retried after 10 min | **on** | "Download clean hero pictures" |
| **Dota's files (rule, 1.2.18)** | **Never read or changed** beyond the one GSI cfg file above. Pinned by `tests/test_no_game_files.py` (no module may name a game asset or open anything from the game folder, only `dota.py` handles it). An early 1.2.18 draft read hero portraits (`pak01_dir.vpk`) and the chat font; that was removed | always | none needed |
| **Speaker names (1.2.18, new screen-capture surface)** | Only while Dota is foreground: captures the coloured name strip of the newest chat line (`ImageGrab`, visible pixels, same class as the top-bar crop), skips areas under our own overlay, reads it with the OS OCR (`winrt`, optional), discards the picture. No file, process or memory access | **off** | "Read speaker names" |
| **Audio session list (1.2.20)** | Debug-only "Listen to" list: asks Windows' audio session manager (COM through comtypes: `IMMDeviceEnumerator` → `IAudioSessionManager2` → `IAudioSessionEnumerator` → `IAudioSessionControl2`) for the sessions of every active playback device and reads **only the process id and the playing/quiet state**. Program names come from the same Toolhelp process-name list as the voice feature (no handle). One short-lived thread with a 3 s deadline; never raises. No `ctypes` DLL function is added (the allow-list test cannot see COM calls, so this row and a text pin in `tests/test_v1_2_20.py` are the guard: `sessions.py` may not name OpenProcess/ReadProcessMemory/WinDLL/...). Other programs' names are never logged. | off | "Developer debug" |
| **Voice source (1.2.18)** | Debug-only "Listen to": the capture is pointed at another program's audio found by name in the process list. Memory-only, resets to `dota2.exe` on every start, other-source phrases are not saved in History | Dota 2 | "Developer debug (experimental)" |
| **Typing into Dota chat** | Only when *you* press the compose hotkey (`Ctrl+Enter` / `Ctrl+Shift+Enter`): translated text is pasted and Enter pressed with simulated keys, **only if Dota is still the foreground window**. Uses `AttachThreadInput`/`SetForegroundWindow` to hand focus back to Dota. This is the only feature that sends input to Dota | on | hotkeys + "auto-send" switch |
| **Voice chat** | WASAPI *process loopback* of `dota2.exe`'s audio; finds the PID from the process list — **no process handle is opened** | **off** | voice switch |
| **Open folder buttons** (1.2.15, 1.2.20) | `os.startfile` on one of three **fixed** folders: `%APPDATA%\DotaChatTranslator` (config, history, log), its `voice\` subfolder or its `hero_art\` subfolder. It only opens Explorer; no path comes from the user or from the network, and nothing is sent anywhere. One call site (`App._open_app_folder`), pinned by a test | on (button) | the two buttons |
| **Voice files** (1.2.15) | Installing and removing voice components (Whisper engine, NVIDIA libraries, each model) only touches `%APPDATA%\DotaChatTranslator\voice\`. A file this process has loaded (a DLL) is renamed to `*.stale` in the same folder and deleted at the next start. No new native call, process start or network host | on (buttons) | the Install / Uninstall buttons |
| **Memory / injection** | **None.** No `OpenProcess`, `Read/WriteProcessMemory`, hooks, injection or debugger APIs (CI guard: deny-list + native-call allow-list) | — | — |

## 3. What changed since v1.2.3 (static diff, v1.2.3 vs 1.2.9)

| Capability | Added | Removed |
|---|---|---|
| Native (ctypes) calls | `kernel32.SetEvent` (own event only) | none |
| Process start / open | none | none |
| Network hosts referenced | none | none |
| Modules importing `socket` | `app/gsi.py` (exclusive port bind; was already serving) | — |

Third-party code added to the exe: `fasttext-predict`, `cld3-py` (offline detectors), `pystray` (tray). `pystray`'s Windows
backend (inspected) only creates its **own** hidden window and `Shell_NotifyIcon`; no process or other-window access.

## 4. Local language detectors — runtime behaviour

**Where they run:** inside our exe, in-process. Each detector gets a dedicated helper thread (`dct-langdetect-worker`) so
the GSI thread can enforce a deadline. No child process, no pipe, no service. (Test: the detector sees our own PID.)

**What they do at runtime** (Python audit-hook trace over 4,410 decisions with both detectors): the only I/O is
*reading* `assets/lid.176.ftz` once. **0** network events, **0** process starts, **0** file writes/deletions.

**What the native libraries can do** (import tables):

| Binary | Imports |
|---|---|
| `fasttext_pybind` (Linux build) | libc, libm, libstdc++, libpthread. No `socket/connect/exec/fork/system/dlopen`. |
| `gcld3 pybind_ext` (Linux build) | same set; the only I/O symbol is `write` (C++ runtime logging). |
| **Windows `fasttext_pybind…cp313-win_amd64.pyd`** (fasttext-predict 0.9.2.4) | `python313.dll`, `KERNEL32`, `MSVCP140`, `VCRUNTIME140(_1)`, and the C-runtime API sets *convert/filesystem/heap/math/runtime/stdio/string*. **No** ws2_32/wininet/winhttp/advapi32/user32/shell32 — no network, registry, window or process-enumeration APIs. (`filesystem` = reading the model file.) |
| **Windows `gcld3 pybind_ext…cp313-win_amd64.pyd`** (cld3-py 3.1.0) | `python313.dll`, `KERNEL32`, `VCRUNTIME140(_1)`, a bundled copy of the C++ runtime (`msvcp140-<hash>.dll`) and the C-runtime API sets *convert/heap/math/runtime/stdio/string*. No network, registry, window or process APIs, and **no filesystem API** at all. Note: it ships one extra DLL inside the wheel (the renamed MSVC C++ runtime), which PyInstaller bundles. |
| Process-related KERNEL32 imports | only the standard C-runtime ones that act on **our own** process (`GetCurrentProcess`, `TerminateProcess` on itself for fail-fast, `IsDebuggerPresent`, `SetUnhandledExceptionFilter`). No `OpenProcess`. |

(A regex flagged `_execute_onexit_table`; that is the MSVC static-destructor table, not process execution.)

**Failure behaviour (tested):**

| Failure | Before | Now |
|---|---|---|
| Python exception inside a detector (e.g. lone surrogate in text → `TypeError`) | contained → translate | unchanged ✔ |
| Library missing/model hash wrong at start | status "unavailable", translate everything | unchanged ✔ |
| **Detector hangs** | **Reproduced:** the GSI request got no answer for as long as the hang lasted; every later payload queued behind it → no new chat lines at all | **Fixed:** 0.3 s deadline → that line is translated normally; further calls fail instantly while stuck (no queueing, no repeated waits); detection resumes by itself if the call ever returns; Settings shows "stopped responding". Verified with a real GSI HTTP request: 5 chat lines → all answered < 0.4 s, all 5 translated, detector entered once |
| **Native crash (segfault) in the library** | exe dies | **exe still dies** (in-process by design) — demonstrated in a child process by a genuine fault (`faulthandler._sigsegv()`: exit code -11 on Linux, 0xC0000005 on Windows). Dota is not affected; our app would have to be restarted. *Windows CI finding:* `ctypes.string_at(0)` is **not** a reliable crash simulation there — ctypes turns the access violation into an `OSError`, which the guard contains as an ordinary detector error |
| Absurd input (very long, NULs, surrogates, RTL controls, emoji floods) | uncapped | capped: text > 1000 chars is never given to the library (chat lines are ≤ ~250) |

**Fuzzing:** 4 runs × 40,000 inputs (each run in its own process, both detectors; lengths up to 200,000 chars; NUL floods,
lone surrogates, RTL/zero-width controls, 4-byte emoji, mutated real chat): **0 native crashes** (exit code 0), only
ordinary Python exceptions (≈8 %, the lone-surrogate cases). A smaller fuzz run is part of the test suite.

## 5. New safeguards added in this version

- `app/langdetect/guard.py` — deadline + circuit breaker + auto-recovery for every detector (`GuardedDetector`).
- `MAX_CHARS = 1000` input cap in the rules.
- `tests/test_langdetect_safety.py` (hang/recovery/fail-open/in-process/no-network/no-subprocess/fuzz/real-GSI-request/simulated crash).
- `tests/test_safety_inventory.py` — **reviewed lists** of process-start sites and network hosts, modules allowed to open sockets or servers (loopback only), the single entry point for incoming chat, the exact footprint inside Dota's folder, and a rule that the new components (`langdetect`, `tray`, `single_instance`) import no network/process modules.
- Existing: deny-list + native-call allow-list (`test_security_boundary`, `test_win32_allowlist`).

## 6. Finding: why untranslated lines appear on the overlay (see also HANDOFF §10)

Reproduced with a recording overlay (`/tmp` harness, cases below). Seven cases:

| # | Case | What the player sees |
|---|---|---|
| 1 | Line already in my language (provider decides) | grey `… original` for the whole provider latency, then it **disappears** |
| 2 | Same, with "hide messages already in my language" off | `original` only (nothing to translate) |
| 3 | Provider returns the text unchanged (slang, names, unknown language) | `original` only |
| 4 | Translation fails (offline, bad key, provider error) | `original` only — looks like a normal line, no failure marker |
| 5 | Translation arrives after the "max wait" (10 s default) | `original` only |
| 6 | Line in "messages that are not translated" | nothing (correct) |
| 7 | Normal foreign line | translation + grey `ru: original` (correct) |

Root causes: (a) the **placeholder is drawn before anyone knows whether a translation is needed**; (b) rows whose translation
equals the original are shown like any other; (c) **failure fallbacks are indistinguishable** from "nothing to translate".
Local detection now removes most of case 1/2/3 *before* a placeholder exists, but uncertain lines still flash.
Proposed fixes are tasks O1–O4 in `TASKS.md`; they need your preference (see the reply).

### 6b. Resolution (v1.2.10, 2026-12-04)

> Update v1.2.13: the grey placeholder is now **off by default** (`overlay.show_pending` false) and, when switched on, its delay
> defaults to 1 s; "600 ms" below describes 1.2.10-1.2.12. With the default, rows 1-3 and 6 never draw anything on the overlay at all.

| # | Case | What the player sees now |
|---|---|---|
| 1 | Already in my language (provider decides) | nothing: the placeholder is delayed (600 ms) and the row is removed before it is ever drawn |
| 2 | Same, "hide messages already in my language" off | nothing (the unchanged "translation" is not drawn); History/Live keep the line |
| 3 | Provider returns the text unchanged | nothing on the overlay (switch "Show lines that need no translation" brings it back); History/Live keep the line |
| 4 | Translation fails (offline, bad key, provider error) | original + grey "(not translated)" |
| 5 | Translation arrives after the maximum wait | original + grey "(not translated)" |
| 6 | "Messages that are not translated" list / local detection | nothing (unchanged) |
| 7 | Normal foreign line | translation + grey `ru: original`; a placeholder only if it took longer than 600 ms |

While fixing it, two failure paths were found that reported no error and therefore looked like success: a single-line
translation whose providers all failed (`Engine._process_incoming` swallowed the exception) and a Gemini batch row that
Google could not translate either (`translate_chat_batch` returned `(text, "?")`). Both now report `translation failed`.
Tests: `tests/test_phase_o.py` (Engine -> real Overlay scenarios for every row above, plus queue full, worker queue full,
dispatch failure and too old).

## 7. Residual risks and recommendations

1. **Native crash is not contained.** Probability is very low (mature libraries, 160k fuzz inputs, input cap) and the effect is
   limited to restarting our app. If you want it contained anyway: run detectors in a child process (task L10; costs
   ~30 MB RAM, ~100 ms startup, and needs care with PyInstaller/`multiprocessing`). I do not recommend it unless you see a crash.
2. **Third-party code (pystray, fasttext-predict, cld3-py) is not covered by our native-call allow-list**, only by import
   inspection above and by dependency audit in CI. Re-run §4's import check when upgrading them.
3. **Hero icons are on by default** (screen capture of visible pixels). Turn off if you want the app to read nothing from
   Dota's window besides its position.
4. **`AttachThreadInput`** (compose focus hand-back) is the most "invasive-sounding" call; it only shares input state between
   our thread and the foreground thread so focus can return to Dota. No memory access.
5. Windows-only behaviour (tray, single instance, port binding, the Windows binaries running) is **not exercised in my
   Linux sandbox**; the binary inspection used the real Windows wheels, but behaviour must be confirmed on Windows.

### 7b. Update v1.2.18

No new native call (`gdi32.AddFontResourceExW` from an early draft was removed), no new process start, network host,
socket module or file write, and **nothing in Dota's folder is read** (`tests/test_no_game_files.py`). New screen
region (opt-in): the chat line's name strip, visible pixels only. New optional Windows packages: `winrt-*` for the OS OCR
engine (inspect with §8 before upgrading). The master project's memory-reading modules were not used as a source.

### 7d. Update v1.2.20

No new native (ctypes DLL) call, process start, network host or write inside Dota's folder; nothing in Dota's folder is
read. New: WASAPI audio-session enumeration through COM (ids and state only, §2); OCR of the same name-strip crop by
every installed Windows OCR language (up to 6, 6 s deadline; only language tags are logged); the experimental inline
overlay (memory only; chat text and names are not logged and never reach translation prompts or the history DB; it
only draws in our own window); the voice-engine "same pinned packages" check (stats files in the app's own `voice\lib`,
writes only its `.complete` marker). Known and accepted: that check does not verify unpinned helper packages (the
previous same-id branch did not either).

### 7e. Update v1.2.21

**Deliberate rule change (requested by the user, 2026-12-17): the History may store the speaker's NAME.** Before, names
were display-only and never in the history DB. Now `messages.player_name` (SQLite, local file in the app's own data
folder) holds the name the overlay shows (GSI's, or the one read from the chat line by OCR). Limits that stay: the name
is still never in a translation prompt or sent to any host; hero ids/names and the metadata confidence are still not
stored (the column list is pinned by `tests/test_batching.py` and `tests/test_v1_2_21.py`); the switch
`save_player_names` (Settings → General, default on) turns the storage off (the name is still shown live); "Clear
history" removes it; Voice rows from other programs are still not saved. Search and CSV export include the column.
No new native call, process start, network host, socket or write inside Dota's folder; nothing in Dota's folder is
read. The name cache (`SpeakerReader`) is memory only: a learned name is reused for that seat of that match without
reading the screen again; failed reads are retried at most 24 times, 30 s apart; another hero in the seat resets it.
Inline look: only constants changed (measured on screenshots).

### 7f. Update v1.2.23

Hero pictures (`app/heroart.py`) are now also fetched by **one background pass at every start** (about 3 s after the
window opens; switch `download_hero_art`, default on): the heroes of our own list whose file is missing or damaged,
one at a time, 0.15 s apart, at most 3 failures in a row, stopped at once when the switch goes off, never two passes
together. Same single host (`cdn.cloudflare.steamstatic.com`), same fixed path pattern, no redirects, same size
limit, same Pillow re-encode and atomic write; nothing about the user is sent. **Small relaxation (stated plainly):**
a hero that GSI names in its exact `npc_dota_hero_<name>` form but our list does not know may be fetched as well
(`learnable_name`: lower case, `[a-z][a-z0-9_]{1,39}`, persona suffix cut, at most 24 per run, never a name already in
the list). Only that plain file name goes into the URL path; the host and the rest of the path are constants. Before,
only names from our own list were requested. Not changed: no redirects, no other host, no read or write in Dota's
folder, hero names still never stored or sent to translation providers.
`app/uifast.py` (scroll pacing, change gate) is pure Python on top of customtkinter: no native call, file, socket or
process. `tools/gui_scroll_probe.py` only opens a window. Calibration of the inline look changed constants only.

### 7r. Update v2.0.5 (kept pictures, themes)

- **Game access: unchanged.** GSI on loopback only; no hook, no memory access, no injection; no Dota file read or changed beyond our one GSI cfg.
- **One new small screen capture:** the strip of the player's colour just above a top-bar tile (`portraits.capture_marker`), from the same visible-window capture as the tile and only while Dota is in front. It is checked for the colour in memory and dropped; it is not saved or sent. A tile under our own overlay is not captured.
- **Kept copies:** a small in-memory fingerprint of a player's copy is compared with a later one. Nothing about it is written to disk, logged or sent. The log line says only the player number and why the top bar gave no picture.
- **Themes:** colours and SVG drawings made for this project (`tools/scene_motifs.py`); no Valve art, font, logo or image is shipped, and the page still makes no network request.
- No new host, socket, process start, native call or file write.

### 7q. Update v2.0.4 (picture order, mute buttons, themes)

- **Game access: unchanged.** GSI on loopback only; no hook, no memory access, no injection; no Dota file read or changed beyond our one GSI cfg.
- **One more GSI field:** `map.game_state` (already in the `map` section the cfg asks for) tells whether heroes can still change. The cfg is unchanged.
- **Screen capture, less often:** the chat line (7p) is copied only when the top bar gave nothing. A matched picture is kept in memory for the rest of the game and the screen is not read for it again. A top-bar tile under our own overlay is not copied. Comparison stays in memory, against our own `hero_art` folder only.
- **Mute (`app/players.py`, new):** player numbers muted and names seen, in memory only, per match. A muted player's lines are not sent to any translator, drawn or saved. It does not mute anyone in Dota and writes nothing anywhere. The log records "player N muted" (the number only).
- **Page:** new action `mute` (seat 0-9 and true/false; anything else is refused). Player names are escaped, shown on this PC only and never sent.
- **Themes:** CSS colours of our own; no Valve art, font or image is shipped.
- No new host, socket, process start or native call.

### 7p. Update v2.0.3 (speaker pictures, sent messages, Show key)

- **Game access: unchanged.** GSI on loopback only; no hook, no memory access, no injection; no Dota file read or changed beyond our one GSI cfg.
- **Screen capture, wider use:** with "Show hero icons" on and no picture from GSI, the app copies the portrait and the name strip of the newest chat line in one `ImageGrab`, only while Dota is in front, skipping parts under our own overlay. This happens even with "Read speaker names" off: the strip is then used only to check, by colour, that the line is this player's (no text recognition). The strip is dropped; the portrait is kept in memory for that player of that match.
- **Comparison (`app/heromatch.py`, new):** copied portraits are compared in memory with the files in the app's own `hero_art` folder, never with anything of Dota's. The result only chooses which picture is drawn. No hero is named, logged, stored or sent because of it.
- **Sent messages:** a translation is no longer recorded when it is made. It is recorded when the app pressed Enter, or when GSI's chat events echo it. To tell your line from another player's same words, your seat number from GSI's `player` section is kept in memory.
- **Show key:** new page action `ai_key_reveal` returns the saved key of the selected service (never sign-in tokens) on a click. It is not part of the settings or status the page reads and is not logged. The page's policy stays closed (`connect-src 'none'`). This replaces "keys never leave Python" in 7j and 7n.
- No new host, socket, process start or native call.

### 7o. Update v2.0.2 (window frame and start-up appearance)

- **Game access: unchanged.** GSI on loopback only; no hook, no memory access, no injection; nothing new in Dota's folder.
- **New module `app/winframe.py`**, ctypes calls on the HWND of our own window only (reviewed list in `tests/test_win32_allowlist.py`):
  - `dwmapi.DwmSetWindowAttribute` (hide the window until the page is drawn);
  - `comctl32.SetWindowSubclass` / `DefSubclassProc` / `RemoveWindowSubclass` (remove the Windows title bar). This subclasses our one window inside our own process. It is not a Windows hook and it sees no other program's messages;
  - `user32`: `SetWindowPos`, `IsWindowVisible`, `IsZoomed`, `PostMessageW`, `SendMessageW`, `ReleaseCapture`, `PeekMessageW`, `GetDpiForWindow`, `GetSystemMetricsForDpi`, `GetSystemMetrics`.
- **Mouse reads:** `GetAsyncKeyState` (the left button, or the right one when buttons are swapped) and `GetCursorPos` are read only at the moment our own title bar or top edge is pressed, to start Windows' move/resize loop. Nothing is stored or polled.
- **Focus:** the window asks to come to the front when it first appears and when opened from the tray; not while Dota 2 is in front.
- **The page** may ask for five fixed window operations (move, resize from the top, minimise, maximise, close) and report that it is drawn (`app/uiapi.py`); anything else is refused.
- **Marker file** `titlebar.pending` in the app data folder (holds the version number) records a start that changed the frame and did not finish drawing.
- No new host, socket or process start.
- **Not verified on Windows:** tested with fakes on Linux and with real windows under Wine; WebView2 itself was not run.

### 7n. Update v2.0.0 (the new window replaces the 1.x window)

- **Game access: unchanged.** Incoming game state is still GSI on loopback only; the only file in Dota's folder is our GSI cfg; no hook, no memory access, no injection.
- **Native calls:** one added, `user32.GetSystemMetrics(SM_SHUTTINGDOWN)` (is Windows signing out?), on the reviewed list.
- **Hotkeys:** registered with `RegisterHotKey` only while Dota is in front. The focus is found by polling every 0.2 s with the calls the overlay already used (no `SetWinEventHook`).
- **New process-open sites** (reviewed list): `app/program.py` `webbrowser.open` (release page, key pages; `https://` only) and `os.startfile` (our own `data`/`voice`/`art` folders by name); `app/webwindow.py` `webbrowser.open` of one fixed Microsoft address, only after the user answers yes to "open the WebView2 download page?" (new host on the list: `developer.microsoft.com`; the app itself never requests it).
- **The window:** a local file in WebView2 with the closed Content-Security-Policy (`connect-src 'none'`), no HTTP server, no port. WebView2 is a Microsoft component with its own process tree and its own profile in `%APPDATA%\DotaChatTranslator\webview`; like other Windows components it may contact Microsoft (updates, diagnostics) according to Windows' settings. That traffic is not made by our code and is not covered by our tests.
- **Third-party code added to the exe:** `pywebview`, `pythonnet`, `clr_loader`, `bottle`, `proxy_tools`, `cffi`. Their internals were not audited here; `pip-audit` runs on them in CI. **Removed:** `customtkinter`.
- **Not verified:** nothing above was run on Windows in this work; see the checklist in `docs/UI_PARITY.md`.

**Start-up pass (same version):** `app/startup.py` writes step times to `app.log`; for the .exe it also reads the creation time of its own temporary folder (`os.path.getctime`). No new native call, host, socket or process start. The build leaves out unused Tcl/Tk data (`tools/pyi_hooks`) and two Pillow parts; the slang glossary is compiled on first use and a hand-edited glossary can no longer break translation.

### 7m. Update v1.2.30 (prototype round 4: parity with the classic window, approved look)

- No new host, socket, process start, native call or Dota file. The pinned lists in `tests/test_safety_inventory.py`, `test_win32_allowlist.py`, `test_security_boundary.py` and `test_no_game_files.py` are unchanged and pass.
- New page actions call what the classic window already calls: integration install/remove (the one GSI cfg file), Dota folder detection (`dota.find_dota_dir`), provider key / sign-in / test (same providers and hosts), voice install/uninstall (`app/voicejobs.py` over `voice.engine`), hero picture retry, History filter/export/delete. Actions that need the running program (folder dialogs, quit, hotkeys, calibration, updates) are functions handed in by the launcher.
- Sending from the page is still copy-only: nothing is typed into Dota from the window.
- History rows now include the portrait that the classic window already stores, as an inline `data:image/png` address (size capped, shape checked by the page). History rows carry no hero id or name (pinned).
- `translate="no"` on the page: a browser must not send chat shown in the window to its own translation service.
- `tools/gen_scene.py` and `tools/gen_webui_data.py` are developer scripts that only write files under `app/webui/`.
- Keys and tokens are written under `config.LOCK`; the page still receives only a mask.
- **Changed from 7j and 7l:** a *live* line on the page now names the speaker as the classic live list does, with the hero name and the "slot estimate" note. It is text for display on this PC: not stored, not sent to a translation service or any other host.
- An emptied key field removes the saved key; text mixed with the mask is refused; the trial page never writes a typed key to browser storage.
- Turning "write from the game" on or off registers or releases the hotkeys through the launcher's function (the classic behaviour).

### 7l. Update v1.2.29 (prototype round 3: theme, Quit, History, spacing)

- Assets: `app/webui/img/logo.png` and `fissure.svg` are static local pictures (CSP unchanged: `img-src 'self' data: file:`); the icon files in `assets/` are the owner's art, replaced in place; the build script still reads `assets/icon.ico`/`icon.png`. No new host, socket, process start or native call.
- `quit`: the page can only ask; the function that ends the program is handed in by the launcher (like `open_folder` and `copy`), the page cannot pass it arguments, and a missing or failing handler is reported as `ok:false`.
- `history`: a read-only query of the app's own SQLite file through `Engine.history.query` with a hard cap (500 rows, 100-character search, bound parameters); rows go through `chat_line`, so hero ids, hero names and pictures never reach the page (pinned by a test). Nothing is written, nothing leaves the PC.
- `density` is one more validated choice setting; no new capture, no game file.

### 7k. Update v1.2.28 (prototype round 2: gold glass, brand assets, launcher fix)

- New static files only: `app/webui/img/*.svg` (plain pictures: no script, no `<use>`/`<image>`/`foreignObject`, no outside reference; tests parse them), `assets/brand/*`. `ui.css` loads only `img/*.svg` and one inline `data:image/svg+xml` arrow; the page's Content-Security-Policy is unchanged (`img-src 'self' data: file:`).
- Launcher: the page is still loaded from the local file with no port. `--serve` is a developer-only diagnostic: pywebview serves the folder on a random 127.0.0.1 port for as long as the window is open; it is not the default, not used by the app, and `tools/` is not shipped. The real app will use the file address (TASKS AF7).
- The page flag moved from a query string to the fragment `#app`; it only decides whether the page waits for the Python object.

### 7j. Update v1.2.27 (window interface prototype)

New files: `app/webui/*` (one HTML, one CSS, three scripts), `app/uiapi.py`, `tools/webui_prototype.py`. Not wired into the running app yet.
- No new host, socket, process start, file or Dota access. `app/uiapi.py` imports no network, process, `os`, `ctypes` or window module (pinned by test); folders are opened through a function the launcher hands in and only by the names `art`/`data`.
- The page loads from the local file with a closed Content-Security-Policy (`default-src 'none'`, `connect-src 'none'`, scripts/styles/images from the page's own files only, no `unsafe-inline`/`unsafe-eval`); no remote font, script or image; no `fetch`, WebSocket, `eval`, `window.open`; no inline script, style or event attribute. Tests fail if any of that appears.
- The bridge is pywebview's own in-process channel (`window.pywebview.api`). The launcher passes `http_server=False`, so no local port is opened for it (a loopback server would have been a new socket and a new reviewed entry).
- The page cannot read or change anything outside `SETTINGS` (a fixed list with validators); keys never leave Python (mask only); the GSI token is not in the state; Live-chat sending is copy-only, so the "Write from the game" switch and the hotkeys stay the only way text reaches Dota.
- Hero ids/names are not in the chat lines handed to the page (display of the player name only); nothing new is stored.
- `app/uiapi.py` was added to the reviewed list of modules that may name the game folder (`tests/test_no_game_files.py`): it only passes the typed folder text to `Engine.set_dota_dir` (one place) and never opens, lists or reads a path (pinned by test). Our footprint inside Dota's folder is still exactly the one GSI cfg file.
- Planned (TASKS AF): when the page is wired into the app, `webview` becomes a new import in ONE module; it needs a reviewed list entry in `tests/test_safety_inventory.py`, not a test edit.

### 7i. Update v1.2.26

`app/checkgrid.py` draws check boxes on a tkinter canvas inside our own Settings window; pure drawing and input
handling of our own window, no I/O, network, process or file access. Nothing is read from Dota or its folder.

### 7h. Update v1.2.25

Voice (`app/voice/service.py`): the language probabilities Whisper already returned are added up per family of
near-identical languages before the 0.50 limit. Pure arithmetic on a list the model returned; no new input, audio,
process, file or network use. What is heard is still only translated through the already reviewed providers.
`app/lazyreq.py`: defers `import requests` / `requests.Session()` until first use; the hosts, paths, calls and limits are
unchanged (the same call sites, now behind a stand-in). Nothing is read from Dota or its folder.

### 7g. Update v1.2.24

Hero-picture pass (`app/heroart.py`) made gentler and easier to recover: one `requests.Session` is reused (same single
host `cdn.cloudflare.steamstatic.com`, same fixed path, no redirects, same size limit and re-encode) with a cookie
policy that refuses every cookie, so nothing is kept between requests; 0.4 s between pictures, two tries per picture
with a wait, 404/410 skipped, stop after 3 failing pictures in a row; start 8 s after the window opens. Retry button
and "Copy missing list" only start the same pass or copy the fixed picture addresses to the clipboard. A picture the
user saves by hand into our own pictures folder is read from that folder only (at most 2 MB, signature and Pillow
checked, shrunk to 128x72 PNG; anything unusable is deleted from our folder). Not changed: no new host, native call,
process, socket or write; nothing in Dota's folder is read; names and hero ids are still never stored or sent.
Other changes (TTL cache, lazy `anthropic` import, overlay font cache) are pure Python with no I/O.

### 7c. Update v1.2.19

One new reviewed network host (`cdn.cloudflare.steamstatic.com`, hero pictures, `app/heroart.py` only, see §2). No new
native call, process start, socket module or write inside Dota's folder; nothing in Dota's folder is read. The font
(Radiance) is not bundled and not read: Valve's licence allows fan art only.

## 8. Re-running the checks

```
python -m unittest discover -s tests            # includes the safety, inventory, allow-list and fuzz-smoke tests
python tools/bench_langdetect.py --history "%APPDATA%\DotaChatTranslator\history.db" --model assets\lid.176.ftz --only fastText
```
Native-import check of a new detector wheel: download the Windows wheel (`pip download <pkg> --platform win_amd64
--python-version 3.13 --only-binary=:all: --no-deps`), then list the `.pyd` import table with `pefile` and look for
network/process/registry/window APIs.
