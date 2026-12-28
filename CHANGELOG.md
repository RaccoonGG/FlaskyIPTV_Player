# Changelog

## [2.0.5] - 2026-12-28

### Fixed
- **Overlay over a top-bar tile** (Snap to Dota's chat off, overlay at the top of the screen): a player could show no picture although a good copy had been taken earlier in the game. That copy is now used.

### Changed
- **A plain copy is kept too.** After the horn, once two colour copies of a player made at least 5 seconds apart look the same, the picture is kept for that game (a top-bar copy only with the player's colour above the tile; a chat copy only from a line in their colour). Until then the app carries on as before, so the first message still has a picture.
- **Colour themes redrawn:** each of the twelve themes from The International now has two clearly different accent colours and its own background drawing; themes that looked alike no longer do. TI10 is prestige gold. The default Dota theme is unchanged.
- **READMEs rewritten** (English and Spanish) with a layout of their own.

### Diagnostics
- `app.log` now says why the top bar gave no picture for a player (once per reason).

## [2.0.4] - 2026-12-27

### Added
- **Mute players in the app.** The Live page shows the ten players by their colour (Radiant, then Dire), each with a mute button. A muted player's lines are not translated, shown or saved. A mute lasts until the next match and does not change anything in Dota.
- **Colour themes from The International.** Settings → General → *Colour theme*: the default Dota theme (unchanged) plus TI2, TI3, TI4, TI5, TI8, TI9, TI10, TI11, TI12, TI13, TI14 and TI15, each with its own accent and background colours. A saved Gold, Crimson or Teal becomes TI5, TI11 or TI12.

### Changed
- **Speaker pictures, new order:** your own hero's downloaded picture; else the top bar (the player's own tile), matched with the downloaded pictures; else the newest chat line (with the name-colour check); else the plain copy. The chat line is copied only for what the top bar did not give.
- **Confirmed once:** after the game starts, a player's matched picture is kept for that game and the screen is not read for it again.
- **Overlay with "Snap to Dota's chat" off** draws the same chat style as with it on; position, width, font and font size follow the overlay settings. The switch was called *Draw translations like Dota's chat*.
- A player name too long for a narrow overlay is cut with "…".

## [2.0.3] - 2026-12-27

### Fixed
- **Settings → Translation, API key → Show** showed the row of dots. It now shows the saved key (fetched only on that click); Hide, leaving the page or picking another service hides it again.
- **History and Live chat** listed your message as sent as soon as it was translated, even if it was only copied. It is now listed when the app pressed Enter itself, or when Dota reports it in its chat events (a message you pasted by hand).
- **Speaker pictures** were missing in games you play, because Dota's game feed names only your own hero and the top-bar copy did not always succeed. The portrait in the newest chat line is now copied too (only when the name colour there is that player's).
- With *Download clean hero pictures* on, a copied portrait is compared with the saved pictures and, on a clear match, the downloaded picture is shown.
- The check "is the newest chat line this player's?" could be fooled by grass or lava of a similar colour behind the closed chat; it now looks for the letters' black shadow.
- Clicking an empty part of the window re-saved the accent colour and showed "Saved".

### Added
- Bex & Bogg (hero list and glossary).
- The log says once why a player has no picture.

## [2.0.2] - 2026-12-26

### Added
- **The app's own title bar** (Dota look) instead of the Windows one, with minimise, maximise/restore and close, drag to move, double-click to maximise and resizing from the top edge. Settings → General → *Use the Windows title bar* brings the old one back (next start). If a start with the new bar never gets as far as a drawn window, the next start uses the Windows bar by itself.

### Changed
- **Start-up:** the window stays hidden until the page is drawn (at most 8 s), so there is no black window or background-only moment, and it opens in front of other programs. The app does not ask for the focus while Dota 2 is in front.
- **Scroll bars:** on Live and History the list scrolls inside its own panel; all scroll bars have a dark track and a visible gold thumb.
- **Spacing:** compact is a little tighter; comfortable is smaller and easier to read (about six messages instead of four at the default size).
- History's search, match filter and buttons fit on one row.

## [2.0.1] - 2026-12-25

### Fixed
- Avoid touching the WinForms window's `TopMost` property and native handle from pywebview's `shown` event callback. That event is dispatched on a worker thread; the old calls crossed into WinForms UI state without marshaling. Initial display and restore now rely on pywebview's `show()`, `restore()` and `maximize()` methods, which marshal to the GUI thread and activate the form.

### Diagnostics
- Add `startup: page navigation completed` at WebView2's `before_load` event. This separates successful page navigation from pywebview's later `loaded` event, which follows its JavaScript-bridge injection attempt.

## [2.0.0] - 2026-12-25

The new window is the program's window now. The 1.x CustomTkinter window and `customtkinter` are removed. There is no fallback: the app needs the Microsoft Edge WebView2 Runtime (part of Windows 11, already on most Windows 10 PCs) and offers Microsoft's download page when it is missing.

### Changed
- **New window** (pywebview + WebView2): Home, Live chat, History, Settings (six tabs) and About; compact (default) or comfortable chat spacing and a choice of accent colour; English and Spanish.
- **Threads:** the page runs on the main thread; Tk runs on its own thread and keeps the overlay, the typing box and the portrait calibrator.
- **Hotkeys** (Ctrl+Enter, Ctrl+Shift+Enter) are registered only while Dota 2 is the focused window. Settings still reports a key another program uses. (Behaviour as in rucerdo's 1.2.2, written here independently.)
- A voice install, uninstall or cancel asked for while another is running now says so.
- New dependencies: `pywebview`, `pythonnet`. Removed: `customtkinter`. The developer prototype tool is removed.
- README (English and Spanish) rewritten for the new window, with new screenshots.
- **Less to do at each start:** the .exe no longer carries Tcl/Tk time zones and translations (most of its small files) or Pillow's AVIF and text-drawing parts (about 10 MB); the slang glossary is compiled when the first line needs it.
- `app.log` now has `startup:` lines (unpacking, window library, engine, window shown, page loaded) with their times.

### Fixed
- Quitting no longer aborts with `Tcl_AsyncDelete` (the overlay releases its Tk objects on the Tk thread).
- A taken GSI port no longer leaves the program hanging for 15 s after its message is closed.
- Quitting while a voice model is still loading no longer leaves the tray icon behind; a new launch in that time is not ignored.
- A failed update install keeps the app receiving chat and answering a second launch.

## [1.2.30] - 2026-12-23

Fourth prototype round of the new window: the approved look, and everything the classic window offers is now on the page. Still additive: the program opens the classic window. The next release wires the new window in and is **v2.0.0**.

### Changed (new window)
- **Look approved by the owner:** the icon's own surface (smooth black to maroon, gold-rimmed glass, two soft highlights) with one clean vector fissure and a few sparks. The drawing is written into `index.html` by `tools/gen_scene.py`; `img/fissure.svg` and `img/grain.svg` are removed.
- One description of all settings (`app/uischema.py`) drives both the Python checks and the page; classic texts are reused from `app/i18n.py` (`tools/gen_webui_data.py` writes `schema.js` and `classic.js`).

### Added (new window)
- **Parity with the classic window** (`docs/UI_PARITY.md`): a Home page (default), all settings in six tabs including the overlay sliders and layout presets, Russian preselected as the fallback language, service / key / sign-in / model / server test, voice components (install, uninstall, cancel), hero picture tools, Dota folder with Detect, updates and hotkeys, and History with a match filter, CSV export, delete all, line detail and the saved portraits. Live lines name the speaker as the classic window does, including the hero and the "slot estimate" note (shown only, never stored: History has neither).
- Actions that need the program around the page (open a folder, pick a file, quit, hotkeys, calibration, updates) are present but do nothing in the prototype.
- The message box and the History tools stay on screen while the lines scroll.
- The page asks browsers not to auto-translate it (`translate="no"`), so other players' chat is not sent to a translator by the browser.

### Fixed (new window, behaviour that differed from the classic window)
- A typed message shows as one line; its translation is copied (only copied when writing from the game is off), and a failed copy is reported.
- Speakers are named like in the classic window ("You" in the window's language, seat colours, voice lines with the program and the number of other speakers); voice and typed lines carry no chat channel.
- History takes only saved lines, none while a search is shown; loads 2000 lines and grows to 3000.
- Writing from the game on/off registers or releases the hotkeys at once; an emptied key field removes the key; a bad hotkey is named; integration messages stay until closed; an ignore list of up to 500 entries is accepted; the language setting says a restart is needed.
- One dialog at a time, with "No" focused on questions; redraws keep the focus, the caret and half-typed text and never save it; a History line can be opened from the keyboard.
- Live stopped following the newest line when several arrived together (since 1.2.29), and the view moved while older lines were read.

### Faster (new window)
- Long chat lists: a flat fill instead of a gradient tens of thousands of pixels tall, History rows off screen are not laid out, each portrait is sent once, and a new History line is appended without redrawing the list. Measured in headless Chrome without a graphics card, 2000 lines: adding a line about 160 ms before, 30 to 40 ms now.

### Changed (also affects the classic program)
- Settings are changed and saved under one lock (`config.LOCK`): several threads write them (window, translation workers, voice jobs). A renewed ChatGPT sign-in is saved outside the provider's own lock, so the two cannot block each other (pinned by a test).
- New `Engine.detect_dota_dir()`.

### Fixed (new window, found while reviewing it)
- Voice component sizes were measured (every file read) on each refresh; now remembered until a voice job moves on or ends, or half a minute passes.
- Status refresh asks only for the status, and nothing while the window is hidden.
- Only messages written in the window are copied to the clipboard, not ones typed through the in-game box.
- Changing the interface language also updates the service names.
- The voice tab showed `{turbo_vram}`-style placeholders instead of the figures.

### Tests
- `tests/test_ui_parity.py` fails when a setting or button is added to the classic window and not to the page; `tests/test_v1_2_30.py` and `tests/test_v1_2_30_parity.py` cover the fixes above. 1405 tests, 1 skipped.

## [1.2.29] - 2026-12-21

Third prototype round of the new window interface (still additive: the program opens the classic window; the release that makes the new window the real interface will be **v2.0.0**). The window now wears the colours of the new app icon, has a Quit button, a real History page, and a compact spacing mode.

### Changed
- **The logo is the icon supplied by the project owner** (the Cyrillic A / Я bubbles over a glowing fissure, black, gold and crimson). It replaces the classic icon everywhere the classic app uses one: `assets/icon.ico` (EXE, window, shortcut) and `assets/icon.png` (tray, README header); `assets/brand/icon_master.png` keeps the 1024 px master and `app/webui/img/logo.png` is the 256 px copy for the window. My earlier gold bubble drawing (1.2.28) is removed.
- **Dota theme** for the window: black glass with gold and Dota red. Two colours drive everything: `--accent` (gold, as before) and the new `--accent2` (crimson from the icon): red light behind the glass, a drawn fissure across the scene (`img/fissure.svg`, behind everything, never clickable), a red-tinted active menu item, gold-to-red lit panel edges, tab underline and progress bar. Accents are now **Dota** (default: gold + red), **Gold**, **Crimson** (red buttons, gold secondary) and **Teal**; "ember" and "violet" are gone. The empty-state drawing is in gold and crimson.

### Added
- **Quit button** (dark red like the classic one, bottom of the side bar). Two clicks: the first arms it ("Click again to quit", disarms after 3 s), the second sends the `quit` action. The API only calls the function the launcher hands in (the demo launcher closes its window); without one it answers `ok:false` and the page says it cannot quit from here.
- **Chat spacing: compact (default) or comfortable**, a new validated setting `density` (stored as `webui.density`). Compact puts the speaker and the translation on one line with the original under it and trims padding and avatar size (about twice as many lines per screen); comfortable is the roomy look of 1.2.27/28. A switch sits in the header of Live and History and in Settings > General.
- **History page** (it was an empty placeholder): `action("history", {limit, search})` returns the saved lines oldest first (default 300, at most 500, search text up to 100 characters, a failing database gives an empty list), shown with the same rows as Live, a date header per day and a search box (Enter). Lines carry a `date` besides `time`; still no hero ids or pictures. The page reads History again each time it is opened and ignores a slower, older answer.
- Tests: `tests/test_v1_2_29.py` (34 tests: theme colours and fissure, Quit in the page and the API, density, History API and page, one shared row builder); `tests/test_v1_2_27.py` adjusted for the new assets/accents/fields. 22 mutants of the new code, all killed.

## [1.2.28] - 2026-12-20

Second prototype round of the new window interface (still additive: the program opens the classic window; the release that makes the new window the real interface will be **v2.0.0**). Also fixes the failing test that broke the 1.2.27 build on Windows.

### Fixed
- **Windows build of 1.2.27 failed**: `tests/test_v1_2_27.py` ran `node` with `text=True`, so Windows decoded node's UTF-8 output (Spanish text) with cp1252 and the whole language test class errored. The tests now decode as UTF-8, and node flushes its output before exiting (on Windows pipes `process.exit()` right after `console.log` can cut a long answer).
- **`python tools/webui_prototype.py` showed "File not found"**: the launcher opened `file:///...index.html?app=1` after `Path.resolve()`. The address no longer carries a query string (the flag is now the fragment `#app`), the path is kept as typed instead of being resolved (a mapped or substituted drive resolves to a path the web view cannot open), the exact address is printed, a missing page is reported with its path, and `--serve` is available as a diagnostic fallback (pywebview then serves the folder on a random 127.0.0.1 port while the window is open; never the default).
- Settings pages could stay half faded in Chromium: a finished opacity animation on an ancestor of a frosted panel is no longer kept (`animation-fill-mode: backwards`); a test pins it.

### Changed (page look, `app/webui/`)
- **Gold glass.** Gold is the default accent (ember, violet, teal remain; the old "amber" is replaced by gold). Panels are frosted glass: translucent fill, background blur, a lit gradient edge and a thin specular line on top; glossy gold buttons and switches with a soft glow; glossy avatars; gold gradient tab underline, slider fill and progress bar; a scene behind the glass (gold light, a cool tint, fine grain). Falls back to flat panels when the system asks for less transparency or the engine cannot blur.
- The Live feed is one glass panel; History and Live have an illustrated empty state; About has the logo and a tagline.

### Added
- **Brand assets** (original work, MIT, nothing from Valve or the master): `app/webui/img/logo.svg` (a gold speech bubble and a glass bubble over it: a message and its translation), `empty.svg`, `grain.svg`; `assets/brand/` with `logo.svg`, `icon_gold.png` (512) and `icon_gold.ico` (16-256). The classic icons are unchanged; the gold icon replaces them with the new window (TASKS AF6/AF10).
- Tests: `tests/test_v1_2_27.py` grew to 64 tests (launcher address and flags, SVG safety, brand assets, CSS rules, app detection by fragment or http).

## [1.2.27] - 2026-12-20

Prototype of the new window interface (decision of 2026-12-19: swap only the UI layer, keep the Python core, the tests and the safety guards; the overlay stays as it is). **Additive: the program still opens the customtkinter window it had in 1.2.26.** Nothing in the running app changed except the version number.

### Added
- **`app/webui/`: the new interface as one HTML/CSS page** (no libraries, no network): near-black background with one soft glow, one accent colour (ember by default; amber, violet, teal in Settings), thin hairlines instead of filled cards, 10 px corners, a soft focus ring, Live / History / Settings / About, Settings split into six tabs (General, Translation, Overlay, Dota look, Voice, Advanced) so only one small section is on screen at a time. The 31 voice-language boxes are chips. English and Spanish for every string. The page opens by double-clicking `app/webui/index.html` (a small in-page mock replaces the program, so the look can be judged in any browser).
- **`app/uiapi.py`: what the page may call.** Exactly `get_state`, `set`, `action`, `poll`. Every setting is checked (type, range, allowed values) before it reaches the engine; an API key is never sent to the page (a mask is); the page can only translate-and-copy a message (`Engine.compose(..., mode="copy")`), never type into Dota; folders are opened by name (`art`, `data`), never by path. `EngineBackend` maps the page's settings to the real config; `DemoBackend` runs the page without an engine.
- **`tools/webui_prototype.py`**: opens the page in a WebView2 window with demo data (`pip install pywebview`, then `python tools/webui_prototype.py`). No engine, no network, no local server (`http_server=False`), nothing saved.
- TASKS Phase AF: the step-by-step migration plan (overlay in its own Tk thread, tray, packaging, fallback to the classic window, parity list).

### Known gaps of the prototype (listed in TASKS AF)
- History is an empty page; the overlay opacity and log level settings are stored but not used yet; ChatGPT sign-in, hotkeys, ignore list, voice install/uninstall and the other advanced switches are not in the page yet.

### Tests
- `tests/test_v1_2_27.py` (52): page safety (closed CSP, no remote address, no inline script/style/handlers, no network or dynamic-code API), EN/ES parity and every key/action/setting the page uses exists, the page's helper functions (run with node), the bridge in both modes, `UiApi` surface and validation, the engine adapter (keys, folders, copy-only send, inline mode, outgoing language), the chat feed, the launcher. Mutation-checked (33 mutants, 9 survivors found and killed; the Live feed no longer replays the animation of old lines when a new one arrives).

## [1.2.26] - 2026-12-19

Reported on 1.2.25: scrolling Settings is much better; half-drawn "double lines" remain only in the heavy part, the voice language check boxes.

### Fixed
- **The voice language check boxes are drawn on one canvas** (`app/checkgrid.py`) instead of 31 customtkinter check boxes. Each of those was three native windows (about 90 in total) repainted on every scroll step, which is where the half-drawn lines stayed on screen. Same 4 columns, size, colours (accent when checked), click, Space/Enter, arrow keys, focus ring and hand cursor; the stored setting (`voice_skip_langs`) is unchanged. Sizes follow the screen scale.

### Notes
- The bracketed word after a name in all-chat rows ("Glodar [Sirig]:") is the player's guild tag: only some players have one and GSI does not provide it, so its width cannot be known; the inline translation on such lines starts a little too far left. The overlay offset setting moves every line the same way, so it cannot fix both kinds at once (known limitation, TASKS AD6).
- Voice: passing the last detected language to skip detection stays OFF the roadmap (other players of the same game may speak other languages).

### Tests
- `tests/test_v1_2_26.py` (25): layout, hit-testing, drawing, clicking, keyboard, outside changes of the variable, callback failure, scale, and the wiring in Settings. Mutation-checked (27 mutants, 5 survivors found and killed).

## [1.2.25] - 2026-12-19

Reported on 1.2.24 (his log): Serbian speech was heard and transcribed by the experimental voice source but not translated ("language confidence 0.45 is below 0.50").

### Fixed
- **Serbian / Croatian / Bosnian voice is no longer dropped.** Whisper spread its language guess over near-identical languages ('sr' 0.41, 'hr' 0.45, 'bs' 0.43, 'hr' 0.33 ...), each under the 0.50 limit although together they were nearly all of the probability. The probabilities of such a family are now added up before the limit is applied (Serbo-Croatian sr/hr/bs, Norwegian no/nn, Indonesian/Malay id/ms). Only a family member is lifted: a phrase detected as another language keeps its own number, and a family that really is unsure (total under 0.50) is still dropped. The log and the "ignored" list show the merged number.
- **Serbian written in Cyrillic passes the alphabet check** (Whisper answers 'sr' in Cyrillic; before, only Latin text was accepted for it). Macedonian and Belarusian (Cyrillic) are accepted too; before they were always refused.

### Changed (start-up)
- `requests` (about 0.1-0.25 s to import) is no longer imported before the window is drawn: six modules now use a stand-in (`app/lazyreq.py`) that loads the real library on first use, which happens on a background thread. The translator's shared session and the providers' sessions are created on first use too. The stand-in keeps a plain `import requests` statement so the packager still bundles the library.

### Tests
- `tests/test_v1_2_25.py` (27): the family merge (log shapes, counted once, capped at 1, unsure family still rejected, other languages untouched, bad tables ignored), script check, `_transcribe` end to end, real `TranscriptionInfo` field, lazy `requests` (subprocess import check, stand-in = real module, patching, one session under a thread race, no top-level `import requests`). Mutation-checked: 22 mutants, 2 survivors found and killed, the last is equivalent.

## [1.2.24] - 2026-12-19

Reported on 1.2.23: the start-up picture pass stopped at "51 of 137" and kept failing there; start-up felt slower; the card did not say what the pictures are for.

### Fixed
- **The start-up pass survives a throttling server.** Most likely cause of the stop (cannot be confirmed from the build machine): a quick burst of requests, each on a new connection, answered with errors by the image server. Now the pass reuses one connection (a `requests.Session` that keeps no cookies, same single host), waits 0.4 s between pictures (was 0.15 s), tries each picture twice with a wait between the tries (3 s, 15 s when the server says "too many requests"), skips pictures the server does not have (404/410) without counting them, and gives up only after 3 different pictures failed in a row.
- **"137" was a wrong count.** It added 10 extra valid pictures in the folder (not in our list) to the 127 heroes of our list. The line now counts our list only ("51 of 127 hero pictures saved") and shows the extras apart ("+ 10 other").
- **The reason is shown**: the status line and `app.log` name why it stopped (offline / server limit / not on the server / HTTP code / unusable picture), with the hero and the HTTP code, e.g. `invoker: HTTP 429`.

### Added
- **Retry button** (forgets old failures and starts a new pass at once), **"Manual download..." guide** (what to save, under which file name, into which folder), **"Copy missing list"** (one picture address per line) and the existing "Open pictures folder". A picture you saved by hand (even the browser's bigger original, up to 2 MB) is accepted and shrunk to our size; unusable files are removed.
- The hero-pictures note says what they are for: the small hero icon next to the speaker's name on overlay lines (Dota look). Without a picture (or with the switch off) the icon is the crop of the top-bar portrait for that seat, taken while Dota is in front; the hero itself always comes from GSI (no hero matching on the screen).

### Changed (start-up and speed)
- The picture pass starts 8 s after the window opens (was 3 s) so it never competes with the first paint. It was always a background thread and never blocked the window.
- Work on the window thread was reduced: the folder count is cached for 4 s and PNG files are re-checked only when they change; the one-second status refresh reuses the GSI-config and Dota-window lookups (5 s / 3 s); present pictures are checked by size and signature at start instead of decoded.
- The `anthropic` SDK is imported when first used (about 1 s less at start when another provider is selected or no AI is used).
- The overlay creates its fonts only when the font or size changes (were two new fonts on every tick).

### Safety
- docs/SAFETY_AUDIT.md §7g: same single host, same path pattern, no redirects, same size limits; cookies are refused, no new host, native call, process or socket; pictures put in by hand are read from our own folder only; nothing in Dota's folder is read.

### Tests
- `tests/test_v1_2_24.py` (41): throttled-server sweep and backoff, skipped "missing" pictures, reasons and detail, cookie-free session (with a control jar), Retry, hand-placed pictures, missing list, engine and window buttons, the "what it is for" text and the speaker fallback to the crop, status cache, TTL cache, lazy SDK import (in a subprocess), overlay font cache. Older tests updated for the new semantics (404 = "missing", saved/total count our list only, 8 s hook, big hand-placed PNG shrunk). Mutation-checked (34 mutants; 2 survivors found and killed).

## [1.2.23] - 2026-12-19

### Added
- **Hero pictures are fetched at every start** (Settings → Dota look → "Download clean hero pictures (once)" must be on): about 3 s after the window opens, one background pass fetches every hero of our list whose picture is not saved yet, one at a time with a short pause, from the same single reviewed host. It stops after 3 failures in a row (offline: no 125 time-outs) or as soon as the switch is turned off, and a damaged file counts as missing. Turning the switch on starts the pass at once. The on-demand download when a hero speaks stays as the fallback. Status line: "Downloading..." while the pass runs.
- **A hero newer than our list**: if GSI names a hero our list does not know (`npc_dota_hero_<name>`, exact lower-case form only, at most 24 per run), its picture is fetched too, from the same fixed host and path, and kept; the next starts find it on disk. (Our list itself still needs an update to sweep a brand-new hero before it speaks.)
- `tools/gui_scroll_probe.py`: a small window to time scrolling on the Windows PC (stock customtkinter / paced / plain tkinter), to decide between fixing customtkinter and moving to another toolkit (see TASKS Phase AB).

### Changed
- **Settings scrolling is paced** (`app/uifast.py`): customtkinter moved the whole page on every mouse-wheel event (dozens a second on a touchpad), which starved the repaint and left half-drawn lines until the wheel stopped. Wheel steps are now added up and applied at most once per frame (about 60/s, same distance), and the page repaints after each step. Windows only; Shift/sideways and other systems keep customtkinter's own handler.
- **The one-second status refresh no longer redraws widgets that did not change** (customtkinter redraws on every `configure()`, even with the same value): it configures only what changed.
- **Inline look, calibrated on 1920×1080 screenshots from the gaming PC** (chat closed with Allies and all-chat lines, and chat open "To (Allies)"): portrait box x 597–636, newest row's portrait top 736, rows exactly 25 apart, `[Allies]` at x 642, an all-chat name at x 646. Row pitch is 25.0 (was 25.5 in the normal Dota look too), and **all-chat lines have no tag in the game**, so the inline estimate now has no `[All]` tag for them and starts the name 4 units to the right of a tag's start.
- Removed the duplicate "Open app data folder" button from the hero-pictures card (Settings → General already has it); the card keeps "Open pictures folder".

### Safety
- docs/SAFETY_AUDIT.md §7f: still one host (`cdn.cloudflare.steamstatic.com`), same fixed path pattern, no redirects, same limits; the hero name may now also come from GSI's exact `npc_dota_hero_` form (strict name pattern, capped), a small relaxation of "only names from our own list". No new native call, process start, socket or write in Dota's folder; nothing in it is read.

### Known limitations
- With the chat open the game shows older lines again (6 rows, darker backdrop); the inline mode has already expired its own rows and does not redraw them.
- Only "To (Allies)" was open in the screenshots; "To (All)" is still unmeasured.
- Scroll smoothness is untested on Windows (the sandbox has no display). Run `tools/gui_scroll_probe.py` and report the three timing lines.

### Tests
- `tests/test_v1_2_23.py` (61): the start-up pass and its limits, learning of new heroes, engine hook and window wiring, the single folder button, screenshot numbers and untagged all-chat drawing, the wheel coalescer and scroll frame (fake base class), the change gate and the status refresh, the benchmark tool. 1127 tests in the suite (1 Windows-only, skipped on Linux); mutation-checked (survivors found and killed: pass pause, learn cap and frame time pinned, a second start-up call pinned; one equivalent mutant accepted).

## [1.2.22] - 2026-12-18

### Fixed
- **Windows CI could not clean up the v1.2.21 History tests**: SQLite connections remained open when `TemporaryDirectory` tried to remove `history.db`, causing five `PermissionError: [WinError 32]` errors. Added `History.close()` and explicit test cleanup for every opened connection, including both connections in the migration test. Added a regression test that closes and deletes the database file.
- The same test/compile sequence is used by both GitHub Actions workflows; this fixes the shared failing test step without weakening or skipping tests.

### Tests
- Test discovery reports 1066 cases. Locally, compileall, the 31-test v1.2.21 module, the 64-test v1.2.14 module, and GSI replay pass. The full Linux stubbed suite did not complete in this session; the full Windows Actions run is still required.

## [1.2.21] - 2026-12-18

### Added
- **History shows the player's name** (new "Name" column after the colour, which stays) and **stores it** in a new `player_name` column (old databases are migrated in place). Search and CSV export include it. Switch: Settings → General → "Save the player's name in the history" (default on). With it off the name is still shown live, just not stored.
- **Names are remembered per player**: once a seat's name is known (read once, or sent by GSI), later lines of that seat in that match use it without reading the screen again, in the overlay, Live chat, History and the inline row width. Hardened: unreadable names are retried up to 24 times, 30 s apart (not only 4 times); a different hero in the seat resets the cached name; a name in a match without a number is kept 30 min (was 1 min). The inline row uses the learned name too, and updates it when it becomes known while the translation is pending.

### Changed
- **Inline look calibrated on real screenshots** (portrait left −363 units from the centre, portrait 39.7 wide, newest row's portrait top ≈737 units down, row pitch 25.0, `[Allies]` tag starts at −317.5): the inline rows now use bottom 761, pitch 25.0 and text start 51.5 units from the line's left edge. The normal Dota look keeps the master's numbers (25.5).

### Safety
- Rule change, documented in docs/SAFETY_AUDIT.md §7e and docs/SECURITY_BOUNDARIES.md: the player **name** may be stored in the History DB (switchable). Names/heroes never go to translation prompts or any host; hero ids/names and metadata confidence are still never stored. No new native call, process start, host or write in Dota's folder.

### Known limitation
- The game also shows system lines ("X paused the game", chat-wheel lines) that GSI does not report, so inline rows can drift from the game's; the nudge sliders only fix a constant offset.

### Tests
- `tests/test_v1_2_21.py` (30): name cache, engine use of the learned name, History column (store, migrate, search, CSV, switch), GUI row, calibration pins, inline name update. Old tests that asserted "name never saved" / 60 s memory / column positions were updated. 1065 tests in the suite (1 Windows-only, skipped on Linux); mutation-checked, survivors killed.
- Not verified (needs Windows): the real chat positions (user's own screenshots come later), OCR names on the gaming PC.

## [1.2.20] - 2026-12-17

### Added
- **Voice "Listen to" shows what makes sound, like Windows' volume mixer** (developer debug, experimental): the list now has Dota 2, then every program that has an audio session on any active playback device (Edge, Chrome, Firefox, Spotify, Discord, ...; `♪` = playing now, `*` = open but quiet), then the remaining built-in presets. A **Refresh** button asks again. If Edge has sound, Edge is in the list. The list is read through Windows' audio session manager (`app/voice/sessions.py`, COM): it yields process ids and a playing/quiet state only; names come from the same process-name list as before. No process handle is opened. The choice is still memory-only and starts as Dota 2.
- **Settings → "Dota chat look and speakers": "Open app data folder" button** and a **hero-pictures status**: the folder path, how many of the heroes are saved, and whether the last download worked (or why not: offline / server refused / too big / not a valid picture).
- **Experimental inline mode** (Settings → Dota look → "translation in brackets after each of the game's own lines", off, needs the Dota look): the original lines stay as Dota draws them; the translation is drawn after the end of the original, on the same row, in brackets, and moves up with its line as new ones arrive. Every chat line of the game (translated or not, also your own) takes its row, so rows line up. Wrapped lines are estimated with the overlay's font (the game's font is not available): two **nudge sliders** (horizontal/vertical) correct the estimate; too-long translations are cut with `…` (the full text is in Live chat/History). It disappears about when the game's line does (same unverified ~7 s timer). Voice and your own outgoing lines still use the normal rows above the game's chat.

### Fixed
- **Whisper engine asked for a reinstall after every app update** even though the installed one was the same. The identity of the bundled engine covered every file, including unpinned helper packages that drift between builds. Now an installed engine is kept when the pinned packages (ctranslate2, onnxruntime, tokenizers, huggingface-hub, numpy, faster-whisper) have the same versions and every one of their files is present with the right size; the marker is updated. A different pinned version or file still asks for a reinstall. (If it still happens, send the `voice engine: installed ... bundled ...` lines of app.log.)
- **Cyrillic and other non-Latin player names** (the overlay showed the seat colour, e.g. "Teal", instead of "Київський режим"): the cause was that Windows OCR read the name only in the user's profile language. The app now reads with every installed OCR language (up to 6, the user's own first, within a 6 s total deadline), each at both sizes, and picks the reading most languages agree on, then one without mixed scripts, then a non-Latin one. The language must exist on the PC: Windows Settings → Time & language → Language & region → add the language (e.g. Ukrainian) with "Optical character recognition". The settings note says so.

### Safety
- No new native (ctypes DLL) call, process start, network host, or write inside Dota's folder; nothing in Dota's folder is read. New in the audit: WASAPI audio-session enumeration through COM (pids and state only), the "art" folder in the fixed open-folder list (all three inside the app's own data folder), extra OCR engines over the same name-strip crop, the inline overlay (memory only, chat text and names never logged, names/heroes never in translation prompts or the history DB). Independent review of the new code: no blockers.

### Tests
- `tests/test_v1_2_20.py` (103): engine identity across builds, hero status, any-script names and OCR engines, audio-session grouping/list/COM loop (with fakes), choice list and parsing, the inline layout (wrap, fit, stacking, random invariants), overlay drawing and queue, engine integration, settings. 1035 tests in the suite (1 Windows-only, skipped on Linux). Mutation-checked (survivors found and killed: wait-for-service, last-row end, vote counts, engine order).
- Not verified (needs Windows): the COM session listing on a real PC, OCR with a Cyrillic language pack, inline alignment against the game's real chat, the hero download on a real connection, the settings layout.

## [1.2.19] - 2026-12-16

### Added
- **Clean hero pictures** (`app/heroart.py`, Settings → "Download clean hero pictures (once)", on by default): when GSI names the speaker's hero, its picture is fetched **once** from Valve's public web image server (`cdn.cloudflare.steamstatic.com`) and kept in the app's own folder (`%APPDATA%\DotaChatTranslator\hero_art\`). It shows in the overlay even when Dota is not in front; a hero that is not downloaded yet (or that GSI did not name) keeps the top-bar crop. Only a hero name from our own list is requested; nothing about the user is sent; no redirects are followed; the download is size-limited, decoded and re-encoded by Pillow before it is stored (a small PNG made here), written atomically; a failed hero is retried after 10 minutes. Off: nothing is fetched or used.

### Safety
- **One new network host**, reviewed and pinned (`tests/test_safety_inventory.py`, `docs/SAFETY_AUDIT.md`): `cdn.cloudflare.steamstatic.com`, only from `app/heroart.py`. Still nothing is read from or written to Dota's folder (`tests/test_no_game_files.py`). Valve's pictures are not bundled in the release.
- Font and sizes: checked against the game's stylesheet values (18 px lines, 20 px names, 40×23 portrait). The game's typeface (Radiance) is Valve's, licensed for fan art only, so it is **not** bundled; the overlay keeps the Windows system font Segoe UI with sizes within about 2% of the game's. The real chat-line lifetime is not in the stylesheet; the ~7 s timer stays a guess.

### Tests
- `tests/test_v1_2_19.py` (34): names and limits, download rules, normalising, cache behaviour, speaker icon choice, safety/wiring. The suite stubs the download (`tests/test_engine_phase_a.py`), so no test touches the network. Mutation-checked.

## [1.2.18] - 2026-12-15

### Added
- **Dota look for the overlay** (Settings → "Dota chat look and speakers", off by default): lines placed right above the game's chat in a chat-like style (system font Segoe UI), **[All]/[Allies] tags**, each player's colour on the name, rows that disappear after about 7 s as the game's own chat line does (a fixed timer: the app cannot see the game's line; a late translation stays at least 2.5 s), and nothing drawn while Dota is not in front. The position/size/font sliders are locked while it is on.
- **Speaker names by OCR** (`app/names.py`, `app/ocr.py`, "Read speaker names", off by default): the coloured name beside the newest chat line is read from the visible screen with Windows' OCR (optional `winrt-*` packages), only while Dota is in front, only when two readings agree and the colour belongs to that seat. Display only.
- **Voice "Listen to" (developer debug, experimental):** tick *Developer debug* in the voice card to pick another program (Discord, Steam voice chat, TeamSpeak, Mumble or any `*.exe`). Never saved: every start is Dota 2, with a note that Dota 2 is best. Phrases from other programs are translated but not stored in History. The process is found by name in the process list (no handle opened); the topmost process of that name is captured.
- Chat of both channels is shown with its tag; players without a known hero use their seat colour.
- `tests/test_no_game_files.py`: **Dota's files are never read or changed** (only the one GSI cfg file is written by `app/dota.py`); no module may name a game asset or open anything from the game folder.

### Fixed
- Overlay rows whose translation had not arrived yet could be dropped before the placeholder delay in classic mode; unrevealed pending rows are now kept at least 60 s.
- `voice_process` is no longer a saved setting; an old value in the config is dropped on load.

### Safety
- No new native call, process start, network host or write inside Dota's folder, and nothing in Dota's folder is read. (An early draft of this release read hero portraits from `pak01_dir.vpk` and the chat font from the install; that was removed before release and is now pinned by a test.) New opt-in screen region: the chat line's name strip (visible pixels). Nothing from the master project's memory-reading code was used; the master's licence (PolyForm Noncommercial) is not compatible with ours (MIT), so behaviour was re-implemented from its public description only (see `THIRD_PARTY_NOTICES.md`). Not implemented: hero recognition from game portraits (needs game files), reading "To (Allies)/(All)" from the chat input.

### Tests
- `tests/test_v1_2_18.py` (voice selector, `root_pid`, overlay look and timing, name reading, OCR wrapper, capture geometry, `SpeakerReader`, engine integration, settings) and `tests/test_no_game_files.py` (5): 898 tests in total (1 Windows-only, skipped on Linux). Mutation-checked.
- Not verified (needs Windows): alignment at 16:9/16:10, OCR, Discord/Steam capture.

## [1.2.17] - 2026-12-10

### Voice (from your 1.2.16 app.log and screenshots)
- **The encoder reuse of 1.2.15/1.2.16 never worked - now it does.** Those versions compared the two encoder inputs byte for byte; faster-whisper 1.2.1 drops the last mel frame of the window the second time, so the inputs are never identical and nothing was ever reused: no speed-up, and that is why the second half of every phrase in your log was as long as the first. Found by running the real faster-whisper 1.2.1 `transcribe()` code on top of a fake CTranslate2 model that counts calls (2 encodes per phrase before, 1 now, same text and language). The app now hands the output of the language detection to faster-whisper's own `encoder_output` parameter (`engine.reuse_encoder_output`). It could not have made anything worse - it never changed a result - so it is not the cause of the "regression"; between 1.2.14 and now `capture.py` and the audio segmentation are byte-identical and only the decode settings below and some bookkeeping changed.
- **No sampling retries** (`temperature=0.0`). faster-whisper retries a phrase whose score is below its limit up to 5 more times with random sampling (6 decoder passes in total; shown with the real code). On a slow CPU that was most of the time of a hard phrase and the retries do not turn noise into text.
- **Confidence limit -1.0 -> -1.3.** `Это какая жизнь!` scored -1.08 and was thrown away although it was right (1.2.16 log, Small on the CPU).
- **Switching models no longer waits for a model that is still loading** (Turbo takes 14-20 s to load; until it finished, the model you switched to did not start). The loading model drops itself when it is done and never starts a capture; turning voice off or removing a component still waits, because the files must be free. Also fixed: a stop that arrives while the capture is created could leave that capture running.
- **A model that is not installed is not selected.** Choosing it in the menu keeps the current model, asks to install the other one, and selects it when the install has finished.
- **No more reinstall of the Whisper engine after an app update.** The marker held the program version, so every update said "Whisper engine: not installed". It now holds an identity of the runtime's CONTENT (names, sizes, CRCs of the bundled archive: it does not depend on zip timestamps or compression), so an update with the same runtime keeps working. An engine installed by an older version is accepted when all its files are there with the right sizes (no reinstall needed after this update either).
- **You can see what voice is doing:** the status says "Transcribing a phrase…" while a phrase is processed, shows which model runs on CPU or GPU, and has a second line with the last phrase (`Last phrase (ru): …`) or why one was ignored (`Ignored (the text is not written in 'zh'): …`).
- **A load that fails because you changed a setting is no longer reported as an error.**
- **The hover note on the model buttons is gone** with all its code (`app/tooltip.py`, the texts, the tests); the requirements note under the status stays.

### What the log says about Turbo without a GPU
It works, but it is physically slow: one phrase = a whole 30 s Whisper window through a 32-layer encoder (about 15 s on your CPU even after this fix, 30 s before), and Turbo's output for the Chinese test phrase is often garbage that the language check rejects (`葫芦, а то ее ее маа?`, on GPU as well). Small gets that phrase right in about 5 s on the CPU. If you need results within seconds without a GPU, use Small.

### Tests
- `tests/test_v1_2_17.py` (68 tests): the encoder reuse against a fake with faster-whisper's structure and, when faster-whisper is installed, against the REAL `transcribe()` code (2 -> 1 encodes, same text, no leaks between phrases, decoder passes with and without `temperature=0.0`); the runtime identity (content only, legacy marker, an update, a changed runtime); the transcribe settings and the confidence limit; stopping while loading; the capture race; the `transcribing` status and its restore; ignored phrases reported; the supervisor's `wait_load`; Engine `voice_info` / `voice_last`; the model-menu guard and the settings applied after an install; the status line; no trace of the hover note. 792 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: 29 reversals, all caught (two tests were added after the first run showed gaps).
- Tests of earlier versions that pinned the exact-bytes cache, the hover note and the 6-thread logic were removed or updated.

## [1.2.16] - 2026-12-08

### Fixed / changed (from your app.log and screenshot)
- **Voice, Turbo on the CPU:** back to **2 CPU threads** for every model (6 threads made it 15 s instead of 28 s per phrase, not usable either). Your log shows that Turbo on the CPU does produce text, but every phrase takes 15-28 s (Small: about 5 s on the CPU, about 1 s on the GPU; Turbo on your GPU: 5-9 s). Whisper always encodes a padded 30 s window, however short the phrase is, so the cost per phrase is the same for 1 s and 15 s of speech - and **faster-whisper 1.2.1 encoded that window twice** when the language is auto-detected (once inside the language detection, once for the text: the two equal phases in the log). The app now keeps the result of the last encoder call and reuses it when the next call gets exactly the same features (`engine.reuse_encoder_output`): about **half the time per phrase for every model, on CPU and GPU**. Turbo on the CPU stays slow (physics: its encoder is about 5 times Small's), so the hint under the GPU checkbox stays and the new notes say what each model needs.
- **Voice, nothing may disappear silently:** every phrase that is not translated is now logged with the reason and what was recognised, e.g. `voice (zh, 0.72) ignored - the text is not written in 'zh': ...`, `... language confidence 0.39 is below 0.50`, `... every segment is below the confidence limits (no_speech 0.85, logprob -1.40)`, known hallucination, announcer. In your log Turbo returned nothing for some Chinese phrases on both CPU and GPU, while Small did; this will show why.
- **Voice, backlog:** a phrase that waited more than 45 s for the voice model is skipped (and logged) instead of arriving minutes late.
- **Voice, a model installed after it was selected:** I could not reproduce "it does not start until I switch models or turn voice off/on" (the Engine, supervisor and service start correctly in a simulation of exactly that sequence). Two safety nets and diagnostics were added: if the model cannot be loaded, it is tried once more after 3 s (a file downloaded a moment ago can still be locked by the antivirus scan), and `app.log` now says what voice decided (`voice: starting the service`, `voice: stopping the service (...)`, `voice: is on but not starting - a needed component is not installed`, `voice install: step 'model' finished (turbo)`, `voice install finished: ...`). If it still happens, send those log lines.
- **Install buttons say "Installing…"** while their component installs (and "Removing…" while it is removed); "Install everything needed" stays visible and says "Installing…" during its job.
- **Ticking "Use the NVIDIA GPU" without the NVIDIA libraries** offers to install them. Voice keeps running on the CPU while they download, and the checkbox is switched on only when they are installed (it stays off if you say no, cancel, or another install is running).
- **Notes:** a line says what is required (the Whisper engine and at least one model) and what is optional (the NVIDIA libraries, only for the GPU); each row starts with "Required" / "Optional". The VRAM/RAM the models need is in that note and in a **hover note on each model's Install/Uninstall button** (new `app/tooltip.py`): Turbo about 2 GB of free VRAM (about 1.6 GB of RAM on the CPU, slow), Small about 1 GB. Numbers: faster-whisper's benchmark (large-v3-turbo int8: 1545 MB GPU / 1526 MB RAM), rounded up because the game uses VRAM too (`engine.MODEL_NEEDS`, one table for the note and the hover).

### Tests
- `tests/test_v1_2_16.py` (67 tests): the encoder reuse (identical/different features, only the last result is kept, shape/dtype/arguments in the key, errors are not cached, a faster-whisper-like flow that encodes twice without it and once with it, `load_model` enables it), the reject reasons and the confidence limit, `_transcribe` results, the stale rule and the real `_worker` loop (skip, deliver, log the rejected phrase, silence stays quiet), the load retry (one retry, two failures report the reason, a stop during the wait), the supervisor/install log lines, the Installing/Removing states, the required/optional tags, the hover texts and the requirements note in both languages, the GPU checkbox matrix, the settings applied only after a successful install, the tooltip class (delay, cancel, one window, stays on screen, survives destroyed widgets). The 1.2.15 tests for the 6-thread logic and the old texts were updated. 747 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: 31 reversals, all caught.
- Not exercised in the sandbox (needs Windows): the real timings, the look of the notes, the hover note, whether the antivirus retry is what was behind "model installed but not starting".

## [1.2.15] - 2026-12-07

### Fixed
- **Settings -> Overlay:** the delay row was cut off ("...longer tha"). The sentence now has its own full-width row and the menu sits below it. New wording: `Time before "…" placeholder appears (if the translation takes longer than)`.
- **Voice: switching model or the GPU checkbox** restarted the service in a background thread while the next one was already starting. The old service's late "stopped" reached the interface (the "Voice turned off" note although voice was never turned off, even after "listening"), and the new audio capture started while the old one was still being released (the small model stopped working after turbo had been used until voice was unticked and ticked again). A new `VoiceSupervisor` (`app/voice/supervisor.py`) runs one service at a time: the old one is stopped completely before the new one starts, only the current service can report a status, the changes are coalesced (the settings are read when the worker gets to them), and "stopped" is announced only when the user turns voice off. A restart shows "Loading the voice model…". On the first start the card no longer says "turned off" before the service has reported.
- **Voice: reinstalling after an uninstall failed with "permission denied"** until the app was restarted: the uninstall left the DLLs this process had loaded (ctranslate2, cuBLAS...) and the reinstall tried to overwrite them. Windows cannot delete or overwrite a loaded DLL but can rename it, so such files are now renamed to `*.stale` (`app/voice/files.py`), the name is free again, and the leftovers are deleted at the next start (before anything is loaded). The model load itself no longer keeps a model that finished loading after a stop request.
- **Voice, turbo on the CPU:** (a) the warm-up transcription pushed a whole 30 s window through the 32-layer encoder on 2 threads - tens of seconds in "loading" - and now runs only on the GPU; (b) turbo on the CPU uses half of the logical processors (4 to 8) instead of 2; small keeps 2. (c) Slow transcriptions are logged with the device (`app.log`), the reason of a start failure is shown next to the error status, and a hint explains that Turbo on the CPU is slow and Small is recommended. I could not reproduce "turbo only works with the GPU" without a Windows/GPU machine: if it still fails, `app.log` now says why.

### Changed
- **Voice card: separate Install / Uninstall for the Whisper engine, the NVIDIA libraries, the Turbo model and the Small model** (each row shows its state and size; a button installs or uninstalls just that part). "Install everything needed" still does the whole selection in one go and appears only when something is missing; turning voice on with parts missing offers to install them. Uninstalling something the running voice uses turns voice off first and waits until its files are released. The NVIDIA libraries cannot be installed without an NVIDIA driver.
- **Open folder buttons:** "Open voice folder" (voice card: engine, libraries, models) and "Open config folder" (General card, renamed from "Open data folder"; it opens `%APPDATA%\DotaChatTranslator` where `config.json`, the history and the log are saved; the path is shown under the button). One call site for `os.startfile`, fixed folders only.

### Tests
- `tests/test_v1_2_15.py` (117 tests): locked files (a simulation that follows the file like Windows: no delete/overwrite, rename allowed), reinstall after uninstall for the engine, the NVIDIA libraries and models, components (ready/info/missing/plan/remove), the supervisor with fake services (ordering, stale statuses, coalescing, shutdown, failures), the service (late model dropped, no CPU warm-up, error reason), the Engine wiring, the real `App` voice methods against fake widgets, the delay row, the folder buttons, startup cleanup. 680 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: 28 of 29 reversals caught (the 29th is an equivalent mutant).
- The wording/layout tests of the delay label in `tests/test_v1_2_14.py` moved to `tests/test_v1_2_15.py`.
- Not exercised in the sandbox (needs Windows): the look of the voice card, real file locks, turbo on a real CPU/GPU, Explorer opening.

## [1.2.14] - 2026-12-06

### Changed (your requests, TASKS Phase S)
- **Settings -> Overlay: the delay row is its own setting.** It no longer starts with "..." (that read as the end of the switch above). It now says `Time before the "..." placeholder appears, if the translation takes longer than` (ES: `Tiempo antes de que aparezca el marcador «...», si la traducción tarda más de`) and wraps inside the card (next to its menu) instead of being cropped.
- **"Match id: N" header before every match, in History and in Live chat** (replaces the blank line of 1.2.11). The first match gets one too. History: a highlighted row with the label in the Date column and the id in the Match column (a table row cannot span columns); Live chat: a centred line. Practice / no-id lines read `Match id: Practice / bots`. Header rows cannot be selected and are not part of the CSV export. Clearing Live chat starts a new section.
- **History reads like a chat:** oldest line at the top, newest at the bottom, and it opens scrolled to the bottom. New lines are now added while History is open (before, the page only changed on Refresh): the table follows the newest line while you are at the bottom, stays where it is once you scroll up, and follows again as soon as you scroll back to the bottom (the decision comes from the real scroll position; several lines arriving at once are handled as one). A search is a snapshot until Refresh (no live append while search text is typed); a table that grows beyond 3000 rows reloads to the newest 2000. The CSV export is still oldest first.
- **Quit button is dark red** (`#8B1A1A`, a brighter red on hover).
- **AI translation prompt** (shared by Claude, Gemini incl. batches, OpenAI-compatible services and ChatGPT sign-in): rewritten, about half as long (about 160 words, was about 300). It says it is Dota 2 in-game chat; slang stays slang and shorthand stays shorthand (short, casual, never an essay); nothing is softened (an insult stays an insult, swearing stays swearing, no censoring, refusing or commenting); the long es-ES / es-419 dialect description is stated once instead of three times. The providers' own reasoning limits are unchanged (Gemini thinking off/minimal, Claude effort low, low reasoning for OpenAI-compatible models, DeepSeek thinking off). No native call, process start or network host was added.

### Tests
- `tests/test_v1_2_14.py` (69 tests): the delay wording in both languages and its wrapped label, match headers (pure, the example of the request, real SQLite history), which saved lines may be appended to a filtered table, oldest-first order and the unchanged CSV order, the bottom-follow rules with a fake scrollable list (burst, scrolled up, back at the bottom, short list, one row above the bottom of a 2000-row list), GUI wiring (AST), the real History/Live methods run against fake widgets (reload order and headers, live append, follow/stop/follow again, which lines are not appended, the 3000-row reload, Live headers incl. Spanish), Quit colour (dark red, readable text), and the prompt (context, rules, length, one language description, batch prompt, shared by every provider). The blank-line tests of `tests/test_v1_2_11.py` were replaced by these. 568 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: 30 reversals, all caught.
- Not exercised in the Linux sandbox (needs Windows/Tk): how the header row and the dark-red button look, the real Treeview scrolling, the wrapped delay label at the default window size.

## [1.2.13] - 2026-12-05

### Changed (your decision on TASKS R1/R2)
- **No grey placeholder by default.** "Show the original text while translating" is now off: a row is drawn only when its translation has arrived, so a line that turns out to need no translation (`judo`, `kka`, `hh`...) is never drawn on the overlay, not even for a moment. The option stays in Settings -> Overlay; when switched on, its delay now defaults to **1 s** (was 0.6 s). Failures are still drawn, marked "(not translated)".
- **One-time migration** (`config.migrate_pending_defaults`): the whole configuration is saved to disk, so an install of 1.2.10-1.2.12 still holds the old defaults (on, 600 ms). If both values are exactly those (never touched) they move to the new defaults once; if you changed either, your choice is kept; switching the option on again later is respected (a marker, `overlay_pending_defaults_migrated`, prevents a second migration).
- README (EN/ES) and `docs/SAFETY_AUDIT.md` §6b describe the new default.

### Tests
- `tests/test_placeholder_defaults.py` (20 tests): new defaults, the settings page fallbacks, the migration (untouched / tweaked / hand-edited / garbage / second run), `load()` end to end on a temporary config (custom values preserved, choice made after the migration survives a restart, fresh install, broken file), and the real Overlay logic with the shipped defaults and a fake clock (slow line: nothing for 8 s, then only the finished translation; slow unchanged line: never drawn; failure: tagged; option on: placeholder appears after 1 s and not before, 600 ms still selectable). Four old default checks in `tests/test_phase_o.py` updated. 508 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: 10 reversals, all caught.

## [1.2.12] - 2026-12-05

### Fixed (TASKS R1/R2: lines that need no translation were drawn on the overlay)
- **A translation whose source language the provider could not name was treated as a failure.** The app uses `"?"` for "no translation could be obtained"; a provider that *did* translate but answered `"?"` (or `"unknown"`, `"xx"`, an empty code...) for slang, names or one-word lines (`judo`, `kka`, `hh`, `gj kka`) was read as that marker, so the unchanged line was drawn on the overlay with the "(not translated)" tag whatever "Show lines that need no translation" and "Hide messages already in my language" said. Provider language codes now pass through `langcodes.normalize_source_language` (unknown -> `und`, real codes lower-cased, `"?"` can no longer come out) at every provider boundary (Gemini/Claude/OpenAI-compatible replies, Google/MyMemory) and once more in `Engine._process_incoming`. A genuine failure (error, offline, too late, queue full) is still drawn with the tag. Not verified against your match: the log of that match is needed to be sure this was the cause (see below).
- With the switch on, such lines are drawn like any other unchanged line (no failure tag).

### Added (diagnostics, no chat text)
- `app.log` now records one INFO line per incoming chat line with the decision: `incoming line N: overlay=removed|drawn reason=unchanged|translated|already-in-target-language|failed (<why>) detected=<code> chars=<n>`.
- `app.log` also records `overlay: a placeholder was drawn for X s and taken back (the line needed no translation)`. This is the other way an unchanged line can appear: with "Show the original text while translating" on, a slow line gets its grey `... original` placeholder after the delay and the row is removed when the provider answers "nothing to translate". It is by design, and this line tells a flash from a finished row.

### Tests
- `tests/test_r1_r2.py` (20 tests): the four lines of the report x nine provider answer shapes never reach the overlay (and still reach Live chat/History), the switch-on and real-failure cases, both AI parsers and the free providers, the batch contract, the decision trace (no chat text), the placeholder-flash log. 488 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: 9 reversals, all caught.

## [1.2.11] - 2026-12-05

### Fixed (from a real session on 1.2.10)
- **Home "Connection" card was cropped.** Its text had a fixed wrap length (240) wider than the card (about 218 at the default window size on a 125 % display), and Tk's grid crops an oversize label on both sides, so the first and last characters of every line were lost until the window was made wider. Every label with a fixed wrap length (Home cards and tips, the Live chat hint, the Settings notes, the AI-provider help/status, the voice section) now follows the width of the card it sits in (`app/uiwrap.py`, `App._wrapped`), keeping the old length as its maximum.
- **"Translate & copy" lines no longer appear on the overlay.** `Engine.compose` drew every message of yours on the overlay ("You -> ru: ...") the moment it was translated, also for the Live chat copy button, before anything was said in the game. History and Live chat still get the row; the overlay now draws a message of yours only when it really went into Dota's chat (in-game box, Enter pressed: `Engine.show_sent_on_overlay`, called from the send-result handler). Copy-only, a failed send, a paste-only send ("auto-send" off) and "Write from the game" off draw nothing.
- **Taskbar-icon choice lost after an update (mitigation, not verified on Windows).** Windows files the "show icon on the taskbar" choice per executable path *string*. pystray always registers its icon with uID 0 (it passes a misnamed `hID` that ctypes silently ignores), so the path is the only identity. The update restart used the fully resolved path; it now relaunches with the spelling the program was started with (`updater.launch_path`: same file via a junction, mapped/SUBST drive, 8.3 name or other letter case) and the tray icon logs the exe path it was registered for, so a second entry can be traced in `app.log`. An exe that is moved or copied to another folder is a different program to Windows and will always get a new entry.

### Changed
- **History: one blank line between different matches** (`history.with_match_gaps`). Practice/no-match rows (`""`, `"0"`) form one group; the blank rows cannot be selected and are not part of the CSV export.
- **Settings -> Overlay:** "...only if the translation takes longer than" is indented as a sub-option of "Show the original text while translating" and is greyed out and disabled while that switch is off.

### Answer, no change needed
- A slow line is one overlay row that changes in place: grey `... original` after the delay, then replaced by the translation plus (if "Show original text" is on) a grey `ru: original` line. The original is never drawn in two rows.

### Tests
- `tests/test_v1_2_11.py` (35 tests): wrap-length maths with the numbers of the report and every garbage input, GUI wiring (AST), match gaps (pure + real SQLite history), compose never drawing before/without a real send (Engine -> real Overlay with a fake clock), `launch_path` and `install_and_restart` (symlink = other spelling), tray logging. 468 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: 14 reversals, all caught.

## [1.2.10] - 2026-12-04

### Changed (overlay: no more "untranslated" lines)
- **The grey placeholder is delayed.** A line whose translation is still running is only drawn (grey, original text) after `overlay.pending_show_delay_ms` (default 600 ms, counted from the moment the line was accepted). A translation that finishes sooner - or a line that turns out to need none - never shows a placeholder at all. New Settings -> Overlay options: "Show the original text while translating" (`overlay.show_pending`, on) and the delay menu (immediately / 0.3 / 0.6 / 1 / 2 s). A hidden placeholder never pushes a visible row out of the overlay (`max_lines` counts visible rows only).
- **Lines that need no translation are not drawn on the overlay.** When the "translation" is the original (ignoring case, spacing and punctuation: slang, names, text already in your language) the overlay row is removed; History and Live chat still receive the line. Switch: "Show lines that need no translation" (`overlay.show_unchanged`, off).
- **Failed translations are marked.** Provider error, offline, "too old", "arrived too late", queue full and dispatch failure draw the original text plus a small grey "(not translated)" / "(sin traducir)" tag, so they cannot be mistaken for finished translations. They stay visible whatever the switches say.
- Two failure paths used to look like success (no `error`): a single-line translation whose providers all failed, and a Gemini batch row that Google could not translate either. Both now report `translation failed`, so the tag appears and History/Live carry the error.

### Added
- **Quit button** in the top-right corner, directly under the window's X. X still hides to the tray when "minimize to tray" is on; Quit always exits (and removes the tray icon).

### Fixed
- **"Translate & copy" can never type into Dota.** The Live chat button already only copied by design, but nothing enforced it. Typing into Dota's chat now needs the in-game box (`team`/`all` mode) AND "Write from the game" switched on, checked when the request is made (`Engine.compose`), again when the result arrives (`App._on_composed`) and when the hotkey opens the box; any other combination only puts the translation on the clipboard. A test pins that `send_to_dota_chat` has exactly one call site behind that gate.

### Tests
- `tests/test_phase_o.py` (59 tests): placeholder delay with a fake clock, Engine -> real Overlay scenarios for the seven cases of the safety audit plus every failure path, the compose gate and the reviewed call-site list; `tests/test_tray.py` +4 (Quit policy). 433 tests in total (1 Windows-only, skipped on Linux). Mutation-checked: each fix was reverted in turn and a test failed every time.
- `tests/test_langdetect_safety.py`: the native-fault test uses a genuine fault (`faulthandler._sigsegv()`) again, plus a Windows-only test documenting that `ctypes.string_at(0)` becomes an ordinary `OSError` there (the 1.2.9 source snapshot this release was built from still had the old `ctypes.string_at(0)` version, which exits 0 on Windows and fails the build).

## [1.2.9] - 2026-12-01

### Fixed
- **A hung language detector could stall Dota's chat feed.** Detection runs on the GSI handler thread; a call that never returned left Dota's request unanswered and blocked every later chat line (reproduced with a real GSI request). Detectors now run behind a 0.3 s deadline on a helper thread: a late detector means that line is translated normally, further calls fail instantly while it is stuck (no queueing), detection resumes by itself if it returns, and Settings shows "stopped responding". Texts longer than 1000 characters are never given to the native libraries.

### Added
- `docs/SAFETY_AUDIT.md` (also in the handoff): full audit of everything added since v1.2.3 - no new native call except `SetEvent` on our own event, no new process start, no new network host; detectors run in-process, make no network/process/file-write calls (runtime trace, Linux and Windows binary import tables), survived 160,000 fuzzed inputs; a native crash is not contained (documented, Dota unaffected).
- `tests/test_langdetect_safety.py` (hang, recovery, fail-open, in-process proof, no network/subprocess, fuzz smoke test in a child process, real GSI request, simulated native fault) and `tests/test_safety_inventory.py` (reviewed lists of process-start sites, network hosts, socket/server modules, the single entry point for incoming chat, the exact footprint inside Dota's folder, and that the new components import no network/process modules).

## [1.2.8] - 2026-11-27

### Added
- **Local (offline) language detection**: chat lines that are already in your selected target language are no longer sent to the translation provider, saving requests and tokens. It follows the *selected* target (English, Russian, Spanish, ...), not just English, and every decision is conservative: short, mixed or uncertain lines are always translated, and any detector failure falls back to translating everything.
  - **Order of checks**: your "messages that are not translated" list is applied **first**, then the local language check, then the provider. (Voice transcripts now honour the ignore list as well; they already used Whisper's own language label.)
  - **Two selectable detectors** (Settings -> Local language detection, with an explanation of each): **fastText** (default, most careful, ~1 MB model, `fasttext-predict`) and **CLD3** (`cld3-py`, skips more English-looking text such as "ty carry ya support" but is less reliable between similar languages). The switch is **on by default** and can be turned off there; the card also shows the detector state and the requests saved this session.
  - **Rules** (`app/langdetect/rules.py`): enough letters/words, a script gate (Cyrillic/CJK/Arabic... can never be English; Cyrillic targets tolerate Dota terms in Latin letters and reject letters of a different Cyrillic language), a detector threshold (fastText 0.95, CLD3 0.90), language groups only where indistinguishable (Serbian/Croatian/Bosnian). **zh-CN / zh-TW are never skipped locally** (detectors cannot tell Simplified from Traditional).
  - Bundled model `assets/lid.176.ftz` (Facebook fastText, **CC BY-SA 3.0**, unmodified, SHA-256 verified before loading); attribution in `THIRD_PARTY_NOTICES.md`. New dependencies: `fasttext-predict`, `cld3-py`.
  - Measured on the hand-written benchmark sets with frozen thresholds: fastText 1 wrongly skipped line in ~4,900 decisions (0 on the hold-out), CLD3 about 1 in 300-450. Reproduce or re-check on your own history with `tools/bench_langdetect.py` (which now measures the shipped rules).

## [1.2.7] - 2026-11-27

### Added
- **Single instance**: launching the app again no longer shows a "port in use" error; the running instance - including one hidden in the system tray - is asked to show its window and the new process exits. Implemented with one named Windows event (CreateEventW/SetEvent/WaitForSingleObject/CloseHandle on the app's own object; `SetEvent` added to the reviewed native-call allow-list). After an in-app update the old version releases the name before launching the new one, which also starts with `--after-update` and waits up to 15 s for it. Any failure creating the event fails open (the app starts as before).
- **Language-detection benchmark** (no engine integration yet): `tools/bench_langdetect.py` compares CLD3, py3langid, fastText lid.176, CLD2 and Lingua on two hand-written chat sets (`tests/fixtures/langdetect_samples.jsonl`, 561 lines; `langdetect_holdout.jsonl`, 174 adversarial lines), with a rule-based script gate, eligibility rules, frozen-threshold hold-out evaluation and a `--history` mode that treats every skip on your real translated chat as a false skip. Plan and results: `LANGDETECT_PLAN.md`.

### Changed
- **Claude default model is now `claude-sonnet-5-5`** (was Opus 5.5). Effort `low`, structured output and the server-side fallback apply to Sonnet 5.5 as before; Haiku 5.5 and Opus 5.5 remain selectable in Settings.

## [1.2.6] - 2026-11-27

### Added
- **Minimize to tray on close (X)**: closing the window hides the app to the system tray instead of exiting (tray menu: Open / Exit; left click opens). New switch in Settings → General, **enabled by default** (`minimize_to_tray_on_close`). A one-time balloon explains where the app went. If the tray cannot be created the X still exits, so the window is never lost. Uses `pystray>=0.19.5`.

### Fixed (AI providers, checked against the vendors' current documentation)
- **DeepSeek**: the `deepseek-chat`/`deepseek-reasoner` names were retired on 2026-07-24. The preset now prefers `deepseek-flash` (then `deepseek-v4-flash`), uses the documented base URL, and sends `thinking: {type: disabled}` because thinking mode is on by default and made chat translation slow. `thinking` is dropped and remembered if a model rejects it. HTTP 402 (insufficient balance) pauses the provider instead of failing every line.
- **Groq**: removed the shut-down `llama-3.3-70b` preference; `openai/gpt-oss-120b`, then `gpt-oss-20b`.
- **ChatGPT plan (Sign in with ChatGPT)**: the ID token is now verified as OpenAI's documentation requires - RS256 signature against the published JWKS (pure-Python verifier, no new dependency), issuer, audience, expiry, `iat`/`nbf` and nonce; algorithm confusion (`none`/HS256) and weak keys are refused and an unreachable key set fails closed. A plan usage-limit is no longer treated as a per-minute rate limit by the request governor.
- **Gemini**: thinking is kept off/minimal for the model families that think by default (2.5 Flash budget 0, 3.x Flash level MINIMAL; remembered and dropped if a model rejects it), so thinking tokens no longer eat `maxOutputTokens` or add latency. A rejected API key (401/403/`API_KEY_INVALID`) pauses the provider instead of re-sending every chat line.
- **All providers**: a single lost call (timeout/connection error) no longer pauses a provider for 30 s; it pauses after two consecutive failures and a success resets the streak. Claude's client now fails fast (connect 3 s, read 9 s) and hosted OpenAI-compatible read timeout is 10 s.
- Checked and unchanged: Claude (`output_config.format`, `effort`, `server-side-fallback-2026-07-01`), OpenRouter OAuth PKCE, Mistral, xAI parameter dropping, OpenAI Chat Completions.

### Changed
- **The code base is now in English**: every comment, docstring, log line, error message, build/script text and requirements note. The Spanish interface remains a selectable language (Settings → General) with real Spanish text in the Spanish table; English mode contains no Spanish. `tests/test_english_source.py` keeps it that way, and both interface tables are checked for identical keys and placeholders.

## [1.2.5] - 2026-11-27

### Fixed (pipeline reliability)
- **History/Live no longer freeze behind one lost message.** The ordered-result buffer now runs callbacks outside its lock, accepts re-entrant calls, and abandons a sequence that was issued but never completed once it has blocked the queue for the message deadline plus a margin; a late result is still delivered (out of order) instead of being lost. A queueing/dispatch/overlay exception can no longer leave a sequence open: every entry is completed with the original text.
- **Gemini no longer stalls on one lost call.** Two batch requests can be in flight (`gemini_batch_workers`, default 2, results still shown in chat order); the request timeout (read 8 s, was 15 s) fits inside the 10 s message deadline, with one retry only for a transport failure that leaves time (never after an HTTP answer such as 429/5xx). Model discovery runs in the background at startup instead of inside the first chat line.
- If Gemini is paused or its workers are backed up (2 batches waiting), new lines are translated line by line through Google in parallel instead of queueing until they are too old.
- **Claude/OpenAI/others are no longer serialised**: the governor allowed one request at a time with a 1.5 s wait, so with 2 s latency two of three simultaneous lines silently fell back to Google. Three in parallel now; provider quota hints from concurrent responses are merged conservatively.
- Engines other than Gemini no longer wait for a batch gather window (no timer thread per line).

### Added
- Optional `provider_max_ops_per_minute` (0 = off): an operations-per-minute ceiling you know from your own plan, applied on top of what the app learns from real rate-limit answers. Never guessed.
- `tests/test_phase_c.py`: ordered-buffer watchdog, dispatch safety, Gemini deadline/retry, governor concurrency and ceiling, and Engine-level scenarios with fake providers.

## [1.2.4] - 2026-11-27

### Security
- The local GSI endpoint is now authenticated. A per-install random token is written into the GSI cfg (`"auth"` section) and every payload must carry it (constant-time compare, also on the malformed-body recovery path). Requests carrying an `Origin` header (any web page) or a foreign `Host` header (DNS rebinding) are refused with 403; a missing/wrong token gets 401 and never reaches the chat pipeline. Forged chat, names or match changes from other local programs or web pages are no longer accepted.
- The receiver no longer shares its port: `SO_REUSEADDR` (enabled by `http.server`, and on Windows allowing several sockets on one port) is off, and the port is bound with `SO_EXCLUSIVEADDRUSE` where Windows offers it, with a retry/fallback for the post-update restart. `request_queue_size` is now effective (it was assigned after `listen()`).
- GSI payloads are capped at 128 events; malformed-body recovery is capped at 128 recovered events.
- Raised the `requests` floor to `>=2.33.0` (CVE-2026-25645 is fixed in 2.33.0; `DEPENDENCIES.md` previously stated 2.32.4 as sufficient).
- New `tests/test_win32_allowlist.py` inventories every native call resolved from a Windows DLL and fails on anything not reviewed; the deny-list test now covers more process/debug/hook APIs and also scans `.github/`, root scripts and `.yml/.spec` files.

### Fixed
- Echoes of your own translated messages are recognised for every language: sent and received lines now share one normaliser (`casefold`, whitespace and emoticon clean-up). Previously `lower()` vs `casefold()` made German `ß`, Greek final sigma, etc. slip through and get translated again. The ignore list uses the same normaliser.
- Switching from an overlay position preset to manual sliders no longer makes the overlay jump: the preset's effective x/y/width become the stored custom layout before the first edit.
- Provider rate limits are recognised only from typed signals (`AIError.rate_limited`, HTTP 429), not from words inside error messages, so unrelated errors can no longer shrink the learned request budget.

### Changed
- If the GSI cfg was rewritten while Dota 2 is running, or Dota is still posting with an old cfg (no/old token), the Home screen now says to restart Dota 2.

## [1.2.3] - 2026-11-26

### Changed
- Voice acceleration is now an independent saved setting; either Whisper model can use NVIDIA GPU acceleration when enabled and a compatible NVIDIA driver is detected. Existing configurations keep their previous Turbo/GPU and Small/CPU behavior.
- Voice installation now performs a metadata-only preflight and asks for confirmation with separate Whisper model, NVIDIA library and total download size estimates. The bundled runtime is shown separately because it is copied from the EXE and is not downloaded.
- The user can turn GPU acceleration off to install and run voice chat using the CPU without downloading NVIDIA libraries.

## [1.2.2] - 2026-11-26

### Changed
- The voice Python runtime archive and its SHA-256 sidecar are now embedded inside the one-file Windows executable. First-time voice setup installs the bundled runtime locally and no longer downloads the voice ZIP from GitHub.
- The voice runtime ZIP is an intermediate build artifact; releases publish only the EXE and its SHA-256 checksum. Whisper model weights and optional NVIDIA CUDA libraries remain separate downloads.
- The configured GitHub repository is now `Glodar/DotaOverlayTranslator-GSI` for release/update links.
- The Windows build and release workflow now build the voice runtime before PyInstaller packages the EXE.
- Voice ZIP extraction rejects absolute paths, traversal entries and symlinks, and verifies the embedded SHA-256 before extraction.

- GSI now primes the first received payload, avoiding translations of chat events that happened before the app started.
- GSI chat events are delivered in chronological order and de-duplicated using match, game time, player, channel and text.
- The GSI de-duplication cache is time-limited and size-bounded; malformed-but-recognizable GSI event bodies can recover chat messages safely.
- Incoming translations now use three daemon workers and a bounded backlog, while results are committed in original GSI arrival order. If the backlog fills, the original chat line is shown untranslated rather than spawning unlimited threads or silently disappearing.
- Incoming chat now uses a short bounded gather window. Gemini requests translate up to eight indexed messages in one API call on a single FIFO worker, preserving context order and smoothing API bursts; other providers retain their per-message behavior and parallelism. Partial or malformed Gemini responses fall back per line, and explicit indexes prevent translations being assigned to the wrong chat message.
- The pending backlog is bounded across queued and in-flight messages. Work that has waited more than ten seconds is shown untranslated rather than arriving too late to be useful.
- Overlay rows now appear immediately as pending messages and are updated in place as translations finish, independently of history's chronological commit order. The overlay can follow Dota's client-window bounds (including secondary monitors) and hide while Dota is unfocused; both behaviors are configurable.
- GSI duplicate identity includes match, game time, player and channel. Identical text from different players, or a player repeating the same text at a later game time, is not suppressed.
- The local GSI HTTP receiver binds only to `127.0.0.1`, rejects non-POST / non-root requests, and caps request bodies at 4 MiB.
- The outgoing-message hotkeys only open the compose box while Dota is foreground. Sending now re-checks the same Dota window before pasting and before pressing Enter; on focus loss, it leaves the translation on the clipboard instead of typing into another app.
- Automatic updates now require a valid SHA-256 entry from an HTTPS checksum file and download to a temporary file before publishing the verified executable.
- Provider translation operations now use a per-provider rolling 60-second adaptive meter. It does not guess a provider quota or count every raw HTTP request; a conservative operation budget is learned after an actual rate-limit response and recovers gradually after clean windows. Existing `Retry-After` cooldowns remain authoritative.
- Provider request concurrency and slot-wait time are bounded; when a provider is busy, the existing Google fallback is used rather than blocking chat indefinitely.
- Late provider responses are not inserted into live chat after the configured message-age deadline.
- The GSI config now requests `player` and `hero` sections. Available local-player/spectator metadata is shown in the overlay/live view but is not sent to translation providers or persisted in the history DB.
- GSI event history is re-primed when a new match ID is first observed, avoiding replay of chat already present in the first payload of a match.
- The optional voice feature now uses process-list enumeration to re-check its audio target PID instead of opening a process handle. It does not inspect process memory.

### Added
- Offline `tools/replay_gsi.py` to replay JSONL-captured GSI payloads without launching Dota or inspecting the game process.
- `ROADMAP.md` and `docs/SECURITY_BOUNDARIES.md` document the remaining tasks and the non-negotiable prohibition on memory reading/scanning/injection.
- A CI source guard rejects known process-memory and injection APIs/modules across application code, build tools, root entry points, and dependency manifests. It is a signature-based guard, not a complete security proof.
- Python `unittest` coverage for adaptive translation-operation budgets, GSI player/hero metadata privacy, slot mapping, match-transition priming, offline replay, security boundaries, event order, de-duplication, malformed payload recovery, local HTTP limits and update checksum verification.
- A separate GitHub Actions workflow now compiles the app, runs the full test suite and safety guard, and replays synthetic GSI payloads on every push and pull request; the release workflow repeats the checks before building.


## [1.2.1] - 2026-11-25

### Changed
- The language you pick in the Ctrl+Enter box is remembered as your default language for your messages, so you
  don't need to open the app to change it.
- Clearer connection status: it now says whether Dota 2 is closed, open but not in a match, or in a match
  (Dota only sends the chat during matches).

## [1.2.0] - 2026-11-24

### Added
- **AI translation with many services**: Gemini, Claude, ChatGPT, Groq, DeepSeek, Mistral, Grok, OpenRouter and
  your own/local server (Ollama, LM Studio…). Each service keeps its own key, encrypted with your Windows user.
  The model is picked automatically, and the **Test** button shows the model and the latency. If the AI fails
  or runs out of quota, the app falls back to Google Translate.
- **Sign in with ChatGPT**: ChatGPT Plus/Pro users can sign in through the browser and translate using their
  plan, without an API key. **Connect OpenRouter** creates an OpenRouter key from the browser.
- **Spanish from Spain and Latin American Spanish** as separate languages (with AI translation).
- **Write from the game**: press Ctrl+Enter (team) or Ctrl+Shift+Enter (all) in Dota, type in the box over the
  game, optionally pick another language, and the message is translated and sent to Dota's chat. It uses
  `RegisterHotKey` (no keyboard hooks) and restores the clipboard afterwards.
- **Voice chat transcription (experimental)**: Dota's own audio is captured with Windows process loopback (no
  virtual audio cards). Speech is cut into phrases with Silero VAD and transcribed locally with Whisper
  (large-v3-turbo on NVIDIA GPUs). The voice engine is a separate, one-time download.
- **Language filter for voice**: you choose which spoken languages are *not* translated.

### Changed
- The AI prompt now handles Dota slang by context, so the hand-made glossary is only used for Google Translate.
- Sending your own translated messages now works through the hotkey box above.

### Removed
- The `keyboard` dependency. It could leave the Alt key stuck in game.

## [1.1.0] - 2026-11-23

### Added
- **Hero portraits**: the portrait of the hero who is typing appears next to each message in the overlay, the live
  chat and the history. It's cropped from Dota's top bar (GSI only provides the player slot) and greyed out if the
  hero is dead. Stored with each message in the history.
- **Live portrait calibrator** (Settings → Overlay → Calibrate portraits): captures Dota's top bar, draws the 10
  boxes on top and lets you move them with sliders; changes apply instantly. Positions scale with the resolution
  automatically (1080p, 1440p, 4K), the calibrator covers ultrawide, 16:10 or 4:3 screens.
- **Automatic updates** from GitHub Releases: on startup the app checks for a newer version, shows the release
  notes and offers to update, skip that version or remind later. Downloads with a progress bar, verifies the
  SHA-256 and replaces itself. Can be turned off in Settings.
- **Hero names** in the glossary (English, Russian and Chinese names and nicknames): `axe ult doom` no longer
  becomes "hacha ult fatalidad".
- **Chinese glossary** (`肉山` → Roshan, `真眼` → Sentry Ward, `屠夫` → Pudge…), matched without word boundaries.
- **Word stems** in the glossary (`вард*` covers варды, вардов, вардами…; `wardear`, `pusheamos`…).
- **Abbreviation expansion** before translating, so they come out in the right language: `xq` → porque,
  `щас` → сейчас, `спс` → спасибо, `го` → давай, `idk` → I don't know…

### Fixed
- Glossary entries that broke normal sentences: `se` (turned "no sé" into "Silver Edge"), `as`, `off`, `safe`,
  `miss`, `force`, `phase`, `bots`, `назад`, `даст`, among others. Wrong mappings such as `стиков` → Magic Wand.
- The new version waits for the previous one to release the GSI port when restarting after an update.

## [1.0.0] - 2026-11-23

First public release.

- Real-time translation of Dota 2 chat through Valve's official Game State Integration (GSI).
- In-game overlay: transparent, click-through, coloured by player slot, optional original text.
- Ctrl+Enter in Dota chat translates your message into the team's language before sending it.
- Desktop app with Home, Live chat, History and Settings screens (English / Spanish).
- Choice of incoming and outgoing languages (30+ languages, automatic team-language detection).
- Local conversation history (SQLite) with search, match filter and CSV export.
- Free translation without API keys, with automatic fallback between providers when one rate-limits.
- Dota slang glossary that users can extend.
- One-click install/removal of the GSI integration; automatic Dota 2 folder detection.



## Development snapshot — overlay and dependency hardening

- Added seven overlay position presets and custom layouts saved by Dota client
  resolution.
- Added Per-Monitor V2 DPI-awareness setup and a Windows application manifest.
- Added tests for preset placement, per-resolution restoration, malformed saved
  settings, DPI-awareness selection, and manifest wiring.
- Raised Requests, Pillow (13.0.0), and comtypes minimum versions to documented security
  and Python compatibility floors.
- Added daily `pip-audit` runs to test/release CI and weekly Dependabot updates.
- The full dependency audit still needs its first successful online CI run; the
  current development container could not reach the Python package index.


## GSI-safe v4 development snapshot

- Added documented Anthropic and OpenAI request-quota header parsing and
  connected remaining-request/reset hints to the adaptive provider governor.
  Non-first-party OpenAI-compatible services and Gemini are not assigned
  undocumented quota semantics. Official header-governed providers are
  serialized so request-count hints are applied in order.
- Added a localized slot-estimate indicator for player-mode GSI metadata that
  falls back to `player_slot`; direct team-slot and spectator mappings remain
  unmarked. Confidence data remains local and is excluded from provider input
  and history storage.
- Extended offline GSI replay output and regression tests for quota parsing,
  quota enforcement, metadata confidence and privacy boundaries.
- No process-memory access, memory scanning, offsets, or injection code added.
