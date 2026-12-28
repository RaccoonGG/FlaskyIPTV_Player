# Dota Translator development roadmap

This roadmap tracks the work to keep the Python 1.2.1 application as the base
while selectively porting the useful GSI, pipeline, and testing ideas from the
Electron master project.

## 2.0.5

- [x] Saved copy when the overlay covers a tile; keep a picture after two matching colour copies; log why the top bar missed; two-colour themes with their own backgrounds; READMEs rewritten.
- [ ] Manual Windows check (`docs/UI_PARITY.md`).

## 2.0.4

- [x] Top bar first for other players, chat line second, match once per game; mute buttons on Live; themes from The International; custom overlay in the Dota style.
- [ ] Manual Windows check (`docs/UI_PARITY.md`).
- [ ] Idea only: find the end of the game's chat line by a pixel scan (inline mode).

## 2.0.3

- [x] Show key works; sent messages listed only once sent; chat-line portraits matched with the downloaded pictures; Bex & Bogg.
- [ ] Manual Windows check (`docs/UI_PARITY.md`).

## 2.0.2

- [x] Own title bar (with a way back to the Windows one), window hidden until drawn, in front at start.
- [x] Scroll bars inside the Live/History panels; tighter spacing.
- [ ] Manual Windows check (`docs/UI_PARITY.md`).

## 2.0.0

- [x] The WebView2 window replaces the CustomTkinter window.
- [x] Hotkeys only while Dota is focused.
- [ ] Manual Windows check of the built EXE (`docs/UI_PARITY.md`).
- [ ] Faster start: measure imports on Windows, then load heavy libraries later.

## Non-negotiable safety boundary

- [x] Incoming game state is read through Dota's Game State Integration (GSI)
  JSON feed sent to `127.0.0.1` only.
- [x] Never port or add process-memory reading or writing, memory scanning,
  offsets, process injection, remote threads, DLL injection, or debugger-style
  inspection.
- [x] Never use process memory as a fallback when GSI data is unavailable.
- [x] Keep the overlay as a separate desktop window.
- [x] Keep the optional screen-capture and voice features separate from GSI;
  neither may inspect process memory. Voice process selection uses process-list
  enumeration only to identify the PID required by Windows process-loopback
  audio capture.
- [x] Player names and hero identifiers received through GSI are display-only;
  do not send them to translation providers or persist them in history.
- [x] Add an automated source-level CI guard against known process-memory and
  injection APIs.

## Phase 1 — Port core GSI reliability from master

- [x] Prime the first received payload so pre-existing chat is not replayed.
- [x] Prime again when a new match ID is first observed.
- [x] Preserve chronological event order across GSI payloads.
- [x] Deduplicate by match, game time, sender, channel, and message content.
- [x] Bound the duplicate cache and reject malformed/oversized HTTP input.
- [x] Bind the GSI receiver exclusively to loopback, own its port (no `SO_REUSEADDR`; exclusive bind on Windows) and authenticate payloads with a per-install token (1.2.4). Port exclusivity on Windows still needs a manual check.

## Phase 2 — Improve application workload and overlay handling

- [x] Bound background translation work and queued messages.
- [x] Keep displayed/history results in GSI arrival order.
- [x] Batch Gemini chat lines with explicit indexed result mapping.
- [x] Keep a single FIFO Gemini batch worker.
- [x] Add pending overlay rows and replace them when translations complete.
- [x] Follow Dota's client window and hide the overlay when Dota loses focus,
  with independent settings for both policies.
- [x] Guard outgoing keyboard automation with foreground-window checks.
- [x] Require verified HTTPS/SHA-256 update assets before publishing an update. (Integrity only: the checksum comes from the same release, so authenticity needs a signature/attestation; see Phase 9.)

## Phase 3 — Translation rate management and failure recovery

- [x] Track wrapped per-provider translation operations in a rolling 60-second
  window (not a raw HTTP-request counter; document the first-use model-list
  request caveat).
- [x] Do not hardcode a provider quota or copy master's historical 15/minute
  assumption.
- [x] Learn a conservative per-provider translation-operation ceiling only
  after an actual rate-limit response; reduce the observed rate and recover
  gradually after clean windows.
- [x] Retain provider-supplied `Retry-After` cooldown behavior.
- [x] Bound provider concurrency and cap how long a worker waits for a provider
  slot before using the existing Google fallback.
- [x] Increase Gemini's gather window conservatively after an observed rate
  limit so nearby messages can share a batch.
- [x] Test adaptive behavior by simulating provider rate-limit errors.
- [x] Drop stale translation results instead of placing late translations into
  live chat after the message deadline.
- [x] Add provider-specific request-quota response-header parsing for the
  documented Anthropic and OpenAI APIs; apply remaining-request/reset hints to
  the provider governor. Other OpenAI-compatible services are not assumed to
  share this contract. Gemini continues learning from actual rate limits.
- [ ] Consider provider-native batching only when a provider explicitly
  supports a stable structured response contract.

## Phase 4 — Enrich GSI data without alternate game inspection

- [x] Request the GSI `player` and `hero` sections alongside provider/map/events.
- [x] Parse local-player metadata and spectator rosters when those sections are
  supplied by Dota.
- [x] Map `team_name` + `team_slot` carefully, with `player_slot` fallback (roster side; chat `player_id` vs seat in bot lobbies is unvalidated).
- [x] Attach bounded player-name/hero-name metadata to incoming chat messages.
- [x] Display available names/heroes in the overlay/live view.
- [x] Keep names/heroes local and out of translation prompts. (1.2.21: the player NAME may be kept in the History DB, switchable, default on; hero ids/names and confidence still never.)
- [x] Clear roster metadata on match changes.
- [ ] Validate payload variants from real player, spectator, replay, and lobby
  sessions using user-supplied GSI captures.

## Phase 5 — Improve hero identification

- [x] Prefer hero metadata supplied directly by GSI when available (display text only; portraits still come from the top bar).
- [x] Prefer `team_name` + `team_slot` when both are present, even when
  `player_slot` conflicts; keep `player_slot` only as a fallback when team
  metadata is unavailable.
- [x] Add an explicit localized “slot estimate” indicator when a player-mode
  mapping falls back to `player_slot`; direct team-slot and spectator mappings
  are not marked as estimates.
- [x] Keep screen-capture portrait identification as a separate optional
  visible-pixel feature; it is not used to read GSI game-state fields and must
  never be replaced with process-memory inspection.
- [x] Add synthetic fixtures/tests for spectator rosters, player-mode slot
  precedence, fallback mapping, and match transitions.
- [ ] Add fixtures from real bot lobbies/reconnects after privacy sanitization.

## Phase 6 — Overlay refinement

- [x] Follow the Dota client rectangle, including secondary-monitor offsets.
- [x] Support focus-aware visibility and settings preview.
- [x] Add configurable position presets and saved per-resolution layouts.
- [x] Declare Per-Monitor V2 DPI awareness in the executable manifest and set
  it before Tk starts when running from source.
- [ ] Validate DPI scaling, borderless fullscreen, exclusive fullscreen, and
  multiple-monitor behavior on Windows.

## Phase 7 — Testing, release security, and runtime validation

- [x] Add offline GSI JSONL replay tool (`tools/replay_gsi.py`).
- [x] Add a CI test that rejects known process-memory/injection APIs across
  runtime app code, build tools, and root entry points (signature-based guard).
- [x] Add deterministic tests for adaptive pacing, GSI roster parsing, and
  match-transition priming.
- [x] Run the compile/test/safety-guard/replay workflow on every push and pull
  request, in addition to release-build validation.
- [ ] Add replay fixtures captured from actual Dota sessions (with personal
  identifiers removed).
- [ ] Run end-to-end tests on Windows with Dota in borderless and fullscreen
  modes, including reconnects and match transitions.
- [x] Raise known vulnerable/compatibility floors for Requests, Pillow, and
  comtypes based on current release advisories/documentation.
- [x] Add pip-audit to test and release workflows for application/build and
  optional voice dependencies; schedule daily scans.
- [x] Add weekly Dependabot updates for Python dependencies and GitHub Actions.
- [ ] Complete a live CI pip-audit run and review its resolved dependency tree.
- [ ] Evaluate Authenticode signing for Windows release artifacts.

## Phase 8 — Self-contained Windows distribution

- [x] Embed the Python voice-runtime ZIP and its SHA-256 sidecar inside the
  one-file EXE; do not publish it as a separate release asset.
- [x] Install the embedded runtime locally on first voice activation, with
  checksum verification, safe ZIP-path validation, progress and cancellation.
- [x] Keep large Whisper model weights and optional NVIDIA runtime libraries as
  separate downloads; they are not part of the embedded Python runtime ZIP.
- [x] Point release/update links at `Glodar/DotaOverlayTranslator-GSI`.
- [x] Ensure the voice installation path does not need GitHub access or a token.
- [ ] Build and smoke-test the final EXE on Windows 11, including first-run
  voice installation and both CPU/NVIDIA paths.
- [ ] Confirm behavior of in-app updates while the source repository remains
  private; unauthenticated GitHub release checks cannot read private releases.

## Deferred / deliberately excluded from master

- `memsource.js`, `memwatcher.js`, `memscan.ps1`, `offsets.json`, and all
  process-memory reading/scanning logic are explicitly excluded.
- Memory-dependent end-to-end tests are explicitly excluded.
- The retired hosted translation-server architecture is not being ported.
- Hedged duplicate API requests are not being ported; they can multiply cost
  and rate-limit pressure. The Python build prefers one bounded request plus
  the existing fallback behavior.

## Phase 9 — Review follow-ups (see `TASKS.md` / `REVIEW.md`)

Phase A + B (1.2.4):
- [x] Echo suppression uses one normaliser for sent and received lines (B1).
- [x] Leaving an overlay preset keeps the effective coordinates (B3).
- [x] Listener backlog is effective; port is not shared (B5, S2) — verify on Windows.
- [x] `requests>=2.33.0` (D1).
- [x] Typed rate-limit signal instead of message wording (B6).
- [x] GSI token authentication, Origin/Host checks, recovery-path auth, event caps (S1, S3).
- [x] Win32 allow-list test and wider deny-list (S5).
- [ ] Confirm Dota echoes the `auth` token in real payloads (first run with 1.2.4).
- [ ] Confirm exclusive port bind and the post-update restart hand-over on Windows.

Phase C (1.2.5):
- [x] Ordered-buffer watchdog, callbacks outside the lock, safe queueing/dispatch/overlay completion (B2, B7, R6).
- [x] Gemini: two concurrent batch calls, deadline-aware timeouts, one transport retry, background model discovery (R1, R7).
- [x] Provider governor concurrency 3; Google fallback when Gemini is paused/backed up; no gather window for non-Gemini (R2, R3, R4).
- [x] Optional operations-per-minute ceiling; Engine-level integration tests (C7, C8).

1.2.6:
- [x] AI provider documentation review and fixes (DeepSeek, Groq, ChatGPT-plan ID-token verification, Gemini thinking, transport-failure policy).
- [x] Code base translated to English; Spanish remains a selectable UI language.
- [x] Minimize to tray on close (X), setting enabled by default.
- [ ] Validate the tray behaviour on Windows (icon visibility, Open/Exit, balloon once, hotkeys while hidden, overlay while hidden).

1.2.7:
- [x] Claude default Sonnet 5.5; single-instance guard that shows the hidden/tray instance.
- [x] Local language-detection review and benchmark (`LANGDETECT_PLAN.md`); implementation pending the decisions in its section 10.
- [ ] Validate on Windows: second launch while the window is hidden in the tray, and the update restart.

1.2.8:
- [x] Local language detection (fastText default, CLD3 optional, ignore list first, target-language aware, zh-CN/zh-TW excluded) with Settings card and notices.
- [ ] Validate on your own history DB with `tools/bench_langdetect.py --history` and on Windows (clean machine, startup, EXE growth).

1.2.10:
- [x] Overlay: delayed placeholder (O1), unchanged lines hidden (O2), failed translations tagged (O3), engine-level scenario tests (O4).
- [x] Quit button under the X; "Translate & copy" can never type into Dota (compose gate).
- [ ] Validate on Windows: Quit button placement, overlay behaviour in a real match, Live chat copy vs. hotkey box with "Write from the game" off.

1.2.11:
- [x] Labels fit their cards (Home "Connection" card no longer cropped), History blank line between matches, messages of yours drawn on the overlay only when really sent, update restart keeps the exe path spelling (taskbar-icon mitigation).
- [ ] Validate on Windows: Home card at the default size, History spacing, Live chat "Translate & copy" leaves the overlay empty, taskbar icon survives the next update (see TASKS Phase R).
- [~] Overlay drew some lines that need no translation: 1.2.12 fixes the provider-language collision and adds a decision trace to `app.log`; 1.2.13 turns the grey placeholder off by default (delay 1 s when on). Confirm in the next real match (see TASKS R1, R2).

1.2.14:
- [x] Delay setting worded as its own setting, "Match id: N" header rows in History and Live chat, History oldest-first with follow-the-bottom scrolling, dark-red Quit button, shorter AI prompt (Dota 2 chat, slang/shorthand kept, nothing softened).
- [ ] Validate on Windows: header row look, History scrolling (follow / stop / follow again), delay label at the default window size, Quit colour, a few translations with the new prompt (see TASKS Phase S).

1.2.15:
- [x] Delay row no longer cut off; voice: components installed/uninstalled one by one, reinstall after uninstall without restarting, restarts in order (no false "turned off"), CPU turbo without the 30 s warm-up and with more threads, error reason shown, folder buttons.
- [ ] Validate on Windows (TASKS Phase T, T7): turbo on CPU and GPU, switching models/GPU, uninstall + reinstall in one session, the folder buttons.

1.2.16:
- [x] 2 CPU threads again, encoder runs once per phrase, rejected voice phrases logged with the reason, stale phrases skipped, load retry, Installing/Removing buttons, GPU checkbox offers the NVIDIA libraries, required/optional note, VRAM/RAM in notes and on hover.
- [ ] Validate on Windows (TASKS Phase U, U7): Turbo/Small latency on CPU and GPU, the model installed after selection, the hover notes.

1.2.17:
- [x] Encoder runs once per phrase for real, no sampling retries, tolerant confidence limit, restarts do not wait for a loading model, a not-installed model is not selected, the engine survives app updates, visible voice status, hover note removed.
- [ ] Validate on Windows (TASKS Phase V, V7).

1.2.18:
- [x] Dota-like overlay look (chat-like layout above the game's chat, per-player colours, [All]/[Allies] tags, fixed ~7 s fade, hidden when Dota is not in front), optional Windows OCR of the speaker name from the screen, voice "Listen to" selector (developer debug, never saved, defaults to Dota 2). Nothing is read from Dota's files (rule, `tests/test_no_game_files.py`). Behaviour re-implemented from the public description of dotatranslator.live; no memory-reading code.
- [ ] Validate on Windows (TASKS Phase W): alignment at 16:9/16:10, OCR names, Discord/Steam capture.
- [ ] Blocked: reading "To (Allies)/(All)" from the chat input (needs a screenshot of the input at 1080p).

1.2.19:
- [x] Clean hero pictures downloaded once from Valve's public web image server into the app's own cache (new reviewed host, switch in Settings). Font checked against the stylesheet: Radiance is fan-art-licensed and not bundled, Segoe UI stays.
- [ ] Validate on Windows (TASKS Phase W): the download on a real connection, the portrait in the Dota look at 16:9/16:10.
- [ ] Open: the real chat-line lifetime (the ~7 s fade is a guess; needs a measurement from a game).

1.2.20:
- [x] "Listen to" lists what makes sound (audio sessions) with Refresh; hero-picture status + app data folder button; whisper engine kept across app updates when the pinned packages match; Cyrillic/other-script names via every installed OCR language; experimental inline translation mode with nudge sliders.
- [ ] Validate on Windows (TASKS Phase W/Z): session list (Edge/Firefox/mpv shown?), Ukrainian name with the language pack, inline alignment at 16:9/16:10 (use the nudge sliders and tell me the values), whisper engine kept after the next update.
- [ ] Open: the inline position assumes the game's lines box ends ~162 units under the top of the chat window and that the typeface is wider/narrower than Segoe UI by a few percent; needs a screenshot with both to calibrate.

1.2.21:
- [x] History name column + switch; per-player name cache hardened; inline look calibrated from measured screenshots.
- [ ] Validate on Windows (TASKS Phase AA): own screenshots from the gaming PC to re-check the inline numbers; names in History.
- [ ] Open: system lines (paused/chat wheel) make inline rows drift; would need another source than GSI chat events.

1.2.22:
- [x] Windows CI fix: History connections are closed (`History.close()`), the v1.2.21 tests clean up.

1.2.23:
- [x] Inline look re-checked on the user's 1080p screenshots (pitch 25.0, all-chat lines have no tag); hero pictures fetched at every start (+ new heroes learned from GSI); duplicate app-folder button removed; Settings scrolling paced and the status refresh made cheap.
- [ ] Validate on Windows (TASKS Phase AB): `tools/gui_scroll_probe.py` timings, the start-up picture pass, the inline numbers against the game.
- [ ] Open: screenshot with the chat open "To (All)" (W6); the toolkit decision (fix customtkinter vs Qt vs web/Rust) once the probe numbers are in.

1.2.30:
- [x] Prototype round 4: approved icon-based look; parity with the classic window (docs/UI_PARITY.md, tests/test_ui_parity.py); settings lock; page fixes.
- [x] Second parity pass (behaviour, not only settings), faster long chat lists, Live follows bursts of lines.
- [ ] v2.0.0: wire the page into the program (checklist in docs/UI_PARITY.md, overlay in its own Tk thread, tray, packaging, `--classic` fallback). TASKS Phase AF.
- [ ] Windows check: `python tools/webui_prototype.py`: smoothness of the glass while scrolling, the pinned message box and History tools.

1.2.29:
- [x] Prototype round 3: icon/logo from the owner, Dota theme (gold + red + black glass), Quit button, History page, compact/comfortable spacing (compact default).
- [ ] Windows check: `python tools/webui_prototype.py`: does it open now, does Quit close it, compact vs comfortable, which accent (Dota / Gold / Crimson / Teal).
- [ ] The inline "find the end of the line" idea (TASKS Phase AG) is only an idea: the owner does not want a capture per line.

1.2.28:
- [x] Prototype round 2: gold glass look, brand assets (logo, icons), launcher fix, Windows CI fix for the node tests.
- [ ] Windows check: `python tools/webui_prototype.py` (or `--serve` if the window says "File not found"); look/smoothness/glass; first thing missing.
- [ ] v2.0.0 = the release where the new window replaces the classic one (TASKS AF10).

1.2.27:
- [x] Window interface prototype (`app/webui/`, `app/uiapi.py`, `tools/webui_prototype.py`): WebView2/HTML page, same Python core; not wired in yet.
- [ ] Windows check: `pip install pywebview` then `python tools/webui_prototype.py`: look, smoothness, accent choice (TASKS Phase AF).
- [ ] Phase AF: wire the page into the app (overlay in its own Tk thread, tray, History, missing settings), packaging, classic-window fallback.

1.2.26:
- [x] Voice language check boxes on one canvas (the last place with half-drawn lines when scrolling Settings).
- [ ] Windows check: no double lines when scrolling the voice section; boxes look and click like before.

1.2.25:
- [x] Voice: language probabilities of near-identical languages (sr/hr/bs, no/nn, id/ms) are added up before the 0.50 limit; Serbian Cyrillic accepted; lazy `requests`.
- [ ] Windows check: Serbian speech from the experimental source now gets translated (log: `voice (hr): N characters ...`).

1.2.24:
- [x] Start-up pass hardened (session, pacing, backoff, skip 404), real reasons shown, Retry / manual guide / copy list, hand-placed pictures, "what it is for" note, start-up and per-tick optimizations.
- [ ] Validate on Windows (TASKS Phase AC): does the pass now reach 127 of 127? If not, send the status text and the `app.log` line "hero pictures: download failed (...)".

Later phases (not started): hotkey registration only while Dota is focused, overlay font caching,
GSI capture recorder/sanitiser, update signatures/attestation, hash-locked release builds.
