# Classic window and new window: parity

What the 1.x window (`app/gui.py`, removed in 2.0.0) offered and where the window has it now.
`tests/test_ui_parity.py` checks the settings, the buttons and the copied lists against a pinned copy of the 1.x list.

The page is the program's window since 2.0.0. Rows marked **host** need the program around the page.

## Pages

| Classic | New window | Notes |
|---|---|---|
| Home: Dota folder, integration, connection, session counts, quick settings, tips | Home | same five blocks |
| Live: incoming lines, clear, write a message | Live | compact / comfortable spacing added |
| History: search, match filter, refresh, export CSV, delete all, detail of a line | History | export is **host** |
| Settings | Settings: General, Translation, Overlay, Dota look, Voice, Advanced | tabs instead of one long page |
| About | About | |
| Quit button, closing to tray | Quit (two clicks) | **host** |

## Settings

| Tab | Options |
|---|---|
| General | interface language, save history, save player names, close to tray, open data folder (**host**), spacing and accent (new window only) |
| Translation | language for incoming chat, language I write in, fallback when "Auto" (Russian by default), skip chat already in my language, show original, ignored messages, service, key / sign-in, model, server address, test |
| Translation: detection | skip chat locally, detector |
| Translation: writing | compose box, team and all hotkeys, send automatically, apply hotkeys (**host**) |
| Overlay | show, follow Dota, hide without focus, preset, position across and down, width, font size, seconds on screen, lines kept, hero pictures, "translating" line and its delay, unchanged lines, preview, portrait calibration (**host**) |
| Dota look | Dota style, fade, inline mode and its two nudges, read speaker names, download hero pictures, retry, open folder (**host**), manual steps, copy missing list (**host**) |
| Voice | voice on, model, GPU, components (install / uninstall / missing / cancel), open folder (**host**), languages to skip, show skipped, developer debug with the sound source |
| Advanced | Dota folder, browse (**host**), detect, install / uninstall the integration, port, update check, check now (**host**) |

## Stays in tkinter

These are separate windows over the game and are not rebuilt as a page:

- the overlay,
- the compose box opened by the global hotkeys (and its language menu),
- the portrait calibrator (opened from the page),
- the tray icon.

## Not shown in either window

Internal values and hand-tuning keys of `config.json`: the integration token, batching and rate limits, the worker
count, the font family, saved per-resolution layouts and migration flags. The test file lists them by name.

## Where the two still differ (accepted)

- Quit takes two clicks. A slider is applied when released. Live keeps 200 lines.
- Export CSV writes the whole filtered history, not only the lines on screen.
- Some controls are greyed out where the classic window leaves them clickable without effect.
- The status is read every 2.5 seconds. "Show" next to the API key fetches the saved key on that click only (2.0.3).

## Done for 2.0.0

- Events, compose box, calibrator, start-up, close/quit/tray, updates and the host functions are wired (`app/program.py`, `app/webwindow.py`).
- `pywebview` and `pythonnet` are in the requirements and the build; the page files are added to the EXE.
- The 11 screenshots of 1.2.26 were compared with the page: every feature has a place in it.
- Decided by the owner: no fallback to the old window, no `--classic` switch.

## To check on Windows (cannot be done in the sandbox)

- [ ] The built `.exe` (Actions → Build & Release → Run workflow) starts and shows the window.
- [ ] The window in real WebView2: looks, smoothness, a long History, keyboard focus, 125 % and 150 % scaling.
- [ ] Browse… and Export CSV dialogs; Dota folder found automatically.
- [ ] Overlay, hotkeys (only in Dota), typing into Dota, the compose box, the calibrator.
- [ ] Tray, close to tray, Windows sign-out, a second launch brings the window forward.
- [ ] Voice install; update from 1.2.x to 2.0.0.
- [x] 2.0.1 on Windows: the `.exe` no longer hangs at start (user, 2026-12-25).
- [ ] 2.0.2, start: the window appears once, already drawn (no black or background-only moment), in front of other programs. If Dota is ever in front at that moment (or during an update restart), note whether the window takes the focus from it.
- [ ] 2.0.2, title bar: drag; double-click maximises and restores; drag from maximised; snap to screen edges (also Win+arrows); resize from the top edge, top corners and the other edges; minimise, maximise, close (with and without "minimize to tray"); 125 % / 150 % scaling; a second monitor; maximised does not cover the taskbar and nothing is cut off at the top.
- [ ] 2.0.2: Settings → General → *Use the Windows title bar*, restart, the Windows bar is back.
- [ ] 2.0.2: Live and History scroll bars sit inside their panels and are easy to see; compact and comfortable spacing.
- [ ] 2.0.3, key: Settings → Translation → Show shows the saved key, Hide hides it; type a new key and press Show straight away; change the service and back.
- [ ] 2.0.3, sent messages: "Translate & copy" without pasting adds nothing to Live/History; paste and send it in a match and it appears once; Ctrl+Enter in Dota lists it once.
- [ ] 2.0.3, pictures (in a match you play, Radiant and Dire, hero icons and downloads on): other players' lines show the downloaded picture with the chat closed and open. If one is missing, send `app.log` (it says why).
- [ ] 2.0.4, pictures: normal match with downloads on: other players' lines get the downloaded picture; `app.log` says "confirmed" once per player after the horn. Event game with a moved top bar: pictures come from the chat line (note any wrong picture).
- [ ] 2.0.4, mute: mute a player on Live, their lines stop appearing (also in the overlay and History); unmute; the mutes are gone in the next match.
- [ ] 2.0.4, overlay with *Snap to Dota's chat* off: chat style, follows position, width, font and size; long names at a narrow width; 125 % / 150 % scaling.
- [ ] 2.0.4, themes: try each in the real window, including the title bar; a saved Gold/Crimson/Teal arrives as TI5/TI11/TI12.
- [ ] 2.0.5, covered tile: *Snap to Dota's chat* off, preset Top left, let lines stack over the portraits, then have a player whose picture was shown write again: the picture stays.
- [ ] 2.0.5, kept copy: after the horn, a player without a downloaded match who writes a few times keeps one picture; if a wrong or grey picture sticks, send `app.log`.
- [ ] 2.0.5, `app.log`: "top bar, player N: ..." appears when a picture did not come from the top bar, with a believable reason.
- [ ] 2.0.5, themes: try each in the real window, also at 125 % / 150 % scaling and maximised; scrolling stays smooth.
