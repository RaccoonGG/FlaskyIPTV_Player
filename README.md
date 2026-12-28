<img src="assets/icon.png" width="88" alt="" align="right">

# Dota Chat Translator

**Every chat line of your match in your language. Every answer of yours in theirs.**

A free, open-source Windows app that lays translated Dota 2 chat over the game, puts the speaker's hero next to each line, and translates what you type before it goes to Dota.

**[⬇ Download](../../releases/latest)** &nbsp;·&nbsp; [Set it up](#set-it-up) &nbsp;·&nbsp; [In a match](#in-a-match) &nbsp;·&nbsp; [Safety](#safety-and-privacy) &nbsp;·&nbsp; [Help](#when-something-is-off) &nbsp;·&nbsp; [Español](README.es.md)

> **The line we do not cross.** Chat arrives through Valve's Game State Integration, and the translations are drawn in our own window. Dota's memory is never read or written, nothing is injected, and no game file is read or changed. The only thing the app puts in Dota's folder is its own GSI config file.

![The Live chat page with translated lines](docs/screenshots/live.webp)

## The round trip

```
 They write   Dota ──► GSI on 127.0.0.1 ──► translator ──► overlay line with hero and player colour
 You answer   Ctrl+Enter ──► typing box ──► translator ──► Dota's chat, sent
```

No account, subscription or API key is needed: translation works out of the box, and AI services are an optional upgrade. It is free and will stay free. The window and overlay speak English and Spanish.

## Set it up

**You need** Windows 10 or 11, Dota 2 in **borderless** or windowed mode, and the **Microsoft Edge WebView2 Runtime**, which draws the app's window since 2.0. WebView2 is part of Windows 11 and already on most Windows 10 PCs. If it is missing, the app says so and offers Microsoft's download page: install the *Evergreen* runtime and start the app again.

**1. Get it.** Download `DotaChatTranslator.exe` from the [latest release](../../releases/latest) and run it. The file is not code-signed, so Windows may say *"Windows protected your PC"*: choose **More info → Run anyway**. [How to check the file first](#safety-and-privacy).

**2. Let it find Dota.** The app locates your Dota 2 folder and installs the integration by itself. If it cannot, open Settings → Advanced, point it at the folder with **Detect** or **Browse…**, then press **Install integration**.

**3. Prepare the game.** Under Dota's Settings → Video, set the display mode to **Borderless window**, since an overlay cannot sit on top of exclusive fullscreen. If Dota was already running, close it and open it again: it reads the new config only when it starts.

**4. Check the light.** Start any match (bots count) and watch for the green *In a match: translating chat*. In the menus you will read *Dota 2 open, not in a match* instead, which is normal: there is no chat to receive until a match is running.

## In a match

### Reading

Translations appear on the left of the screen, above Dota's own chat. A line is drawn when its translation has arrived, so you are not looking at half-finished rows. A slow line does not hold back the others; it takes its place in chat order when it is ready.

- **Only what needs reading.** Slang, names and lines already in your language are left off the overlay (History and Live chat still have them). A failed translation is shown and marked "(not translated)". A grey placeholder with the original text for slow lines is available and off by default. All of this is in Settings → Overlay.
- **Your placement, or Dota's.** Choose position, width and font size in Settings → Overlay; the chat style stays game-like either way. Or turn on *Snap to Dota's chat* in Settings → Dota look: the overlay then sits above the game's chat with team/all tags and player colours, uses a system font, fades after about 7 seconds, and the position sliders are locked. It only changes how our overlay is drawn.
- **Stays with the game.** The overlay lets clicks pass through, follows Dota's window (a second monitor too) and hides when you alt-tab. Following and hiding can each be switched off.
- **Inline mode (experimental).** Puts each translation in brackets after the game's own line. The position is an estimate that two sliders let you nudge.
- **Mute someone.** The Live page lists the ten players by colour, each with a mute button. A muted player's lines are not translated, shown or saved until the next match. To stop seeing them in Dota's chat as well, mute them in Dota.

### Answering

Press **Ctrl+Enter** for team chat or **Ctrl+Shift+Enter** for all chat, type, and press **Enter**. The app translates, opens Dota's chat, pastes and sends. **Esc** cancels. You can pick another language in the box, or leave the app to work out your team's language. Hotkeys and auto-send are under Settings → Translation → Write from the game; you can also type in the app and paste by hand.

- The hotkeys use Windows' standard `RegisterHotKey` and are held **only while Dota 2 is focused**, so other programs keep those keys. There is no keyboard hook, and the app does not read what you type in the game.
- Keys are simulated (Enter, Ctrl+V) only at the moment your message is sent. Before each one the app checks that the same Dota window is still in front. If focus moved while translating, nothing is sent elsewhere and the translation stays on your clipboard; otherwise your clipboard is restored.

### Who is talking: hero pictures and names

Each overlay line can carry the speaker's hero portrait next to their player colour.

In a game you play, Dota's feed names only your own hero (spectating, it may name the whole roster), and a named hero's downloaded picture is used straight away. For everyone else the app works from your screen:

1. **Top bar first.** Copy that player's tile (tiles sit in seat order). With *Download clean hero pictures* on and a clear match, show the sharp downloaded picture, and stop here.
2. **Then the chat line.** If there was no match or no tile, copy the portrait from the newest chat line, only when the name colour there is that player's, and again swap in the downloaded picture if it clearly matches.
3. **Otherwise** show the plain copy: the chat line's, else the top bar's. With downloads off it is simply the top bar's copy, else the chat line's.

So the screen is not read again and again, after the horn a picture is kept for the rest of the game: at once when it clearly matched a downloaded one, or, for a plain copy, when two colour copies made a few seconds apart look the same. If your overlay covers a player's tile (or Dota is not in front), the last good copy from this game is used. When the top bar misses, `app.log` says why.

- *Download clean hero pictures* (on by default) fetches each hero's picture once from Valve's public image server (`cdn.cloudflare.steamstatic.com`) into the app's own folder. Every start fetches the missing ones in the background, and a hero that GSI names is fetched on demand. The card has **Retry**, a manual-download guide and a button that copies the missing list. Switch it off and nothing is downloaded.
- *Read the player's name from the chat line* (experimental, off by default) reads the coloured name with Windows' own text recognition, only while Dota is in front. It needs the optional `winrt-*` packages; without a readable name you get the hero from GSI or the seat colour.
- Wrong or cut-off portraits (ultrawide, 4:3, some event games)? Settings → Overlay → **Calibrate portraits** takes a picture of your top bar and lets you line the ten boxes up with it, live.

### Voice chat (experimental, optional)

Turn on Settings → Voice → *Transcribe Dota voice chat*. Speech in Dota's audio is written out by Whisper on your own PC and translated. Audio is taken from `dota2.exe` only; to listen to Discord or Steam voice instead, enable *Developer debug* on the same tab (that choice is never saved). Tick the languages you do not want translated. You will also see what heroes say, while announcer lines and Whisper's made-up text from background noise are filtered out.

**What gets downloaded.** The runtime libraries are inside the EXE and are unpacked the first time you enable voice. The Whisper model is a separate download. NVIDIA's CUDA libraries are fetched only if *Use NVIDIA GPU acceleration* is on and an NVIDIA driver is found; with it off, everything runs on the CPU. Before downloading a model or CUDA, the app reads the published sizes and asks you to confirm, listing each part and the total. The Whisper engine, NVIDIA libraries, Turbo model and Small model each have their own **Install / Uninstall** button, and **Open voice folder** shows where they live.

| Model | Memory it wants | Pick it when |
|---|---|---|
| Turbo | about 2 GB of free VRAM (about 1.6 GB of RAM on CPU) | you have an NVIDIA card with room to spare |
| Small | about 1 GB | you have no NVIDIA GPU, or the game needs the power |

## The app window

A dark glass window with Home, Live chat, History, Settings and About. It replaced the pre-2.0 window, and there is no fallback to that one.

| | |
|---|---|
| ![Home page with the connection status](docs/screenshots/home.webp) | ![History page](docs/screenshots/history.webp) |
| **Home:** connection status and the state of the integration. | **History:** everything translated, saved on your PC. |

**History** keeps your own messages only once they were really sent. It reads like a chat (newest at the bottom, following new lines while you are there), puts a *Match id* header before each match, and can be searched, filtered by match and exported to CSV.

![Settings, Overlay tab](docs/screenshots/settings.webp)

![The thirteen colour themes](docs/screenshots/themes.webp)

**Themes.** Keep the default gold and Dota red, or choose one of twelve based on The International, each with its own background art and two accent colours (Settings → General). Chat spacing is compact (default) or comfortable.

<sub>Screenshots use sample chat.</sub>

**How it behaves**

- Its own title bar: drag to move, double-click to maximise. For the Windows one, use Settings → General → *Use the Windows title bar* (next start).
- **X** hides it to the tray (right-click the icon to open or exit; switch this off in Settings → General). **Quit**, at the bottom of the side bar, is clicked twice and really exits.
- Starting it again brings the running window back instead of failing.
- When a new release is published on GitHub it offers to install it (see [privacy](#safety-and-privacy) for the limit while the repository is private).

## Translation

| Engine | What you need | Good to know |
|---|---|---|
| Google Translate (default) | nothing | free; MyMemory takes over if it is limited |
| ChatGPT, your own plan | **Sign in with ChatGPT**, a Plus or Pro account | no key; uses your plan's allowance, which you can cap in *Manage usage*; free accounts cannot |
| OpenRouter | **Connect OpenRouter**, or a key | |
| Gemini | API key | has a free plan; nearby lines are sent together |
| Groq | API key | has a free plan; the fastest |
| Claude, ChatGPT, DeepSeek, Mistral, Grok | API key | |
| Your own or local server (Ollama, LM Studio…) | its address | a local model shares your GPU with the game |

To switch: Settings → Translation → *Translation engine*, press **Get a key** and paste it (keys are kept per service, encrypted for your Windows user), then **Test** to see the model used and the time it took. The model is chosen for you, and you can type another. If the service fails or runs out of quota, Google Translate takes over.

An AI engine is told this is Dota chat and sees the last few messages, so the result reads as a player would write it, and European and Latin American Spanish are kept apart.

**Common to every engine**

- Read in 30+ languages. What you send can go out in one language you fix, or in whatever your team is writing.
- A built-in Dota glossary keeps words such as `мид`, `варды`, `axe ult` or `肉山` meaning what a player means (English, Spanish, Russian, Chinese), and spells out chat shorthand like `xq`, `щас` or `idk` before translating. Extend it with your own `glossary.json`.
- Your "messages that are not translated" list is applied first. After it, an offline check keeps lines already in your language off the network (Settings → Translation → Local language detection: fastText, CLD3 or off).

## Safety and privacy

| The app does | The app never does |
|---|---|
| receive chat and match data from Valve's GSI on `127.0.0.1` | read or write Dota's memory, or inject code |
| add one GSI config file to Dota's `cfg` folder | read or change any game file |
| draw a separate, click-through overlay window | hook into the game or your keyboard |
| copy small parts of the screen (portraits, names) and, with voice on, Dota's audio | send your screen or audio anywhere |
| list running processes to find Dota's audio (voice only) | open the Dota process to read it |

**VAC and bans:** the app relies on Valve's own GSI feature and on ordinary Windows windows, screen and audio capture, and key presses when you send. This project is **not affiliated with or endorsed by Valve**, and nobody can promise how Valve treats third-party tools: use it at your own risk.

**What leaves your PC**

| Data | Goes to | When |
|---|---|---|
| Text of chat lines, voice transcripts and what you write | Google Translate / MyMemory, or the AI service you set up | when translating (some free plans, Gemini's among them, may use texts to improve their models) |
| Requests for hero pictures | Valve's image server | while *Download clean hero pictures* is on |
| Version check | GitHub Releases API | at start-up; can be turned off |
| Voice component downloads | PyPI and Hugging Face | only when you install voice parts |

No telemetry, no account of ours. Player and hero names from GSI are only displayed and never sent to a translator. Voice is transcribed on your PC. Portraits, history and settings stay on your PC. WebView2 is a Windows component, and its diagnostic data follows your Windows diagnostic-data setting.

> While this repository is private, the app cannot read its releases anonymously, so install updates by hand. An automatic update is applied only from a reachable release with a published SHA-256 checksum.

**Why Windows or an antivirus may complain.** The EXE carries no paid signature, and heuristic scanners are wary of PyInstaller's one-file packing, so false alarms happen. Three ways to check for yourself: run `Get-FileHash .\DotaChatTranslator.exe` in PowerShell and match it against the release's `SHA256SUMS.txt`; read how [the release workflow](.github/workflows/release.yml) builds it from this source; or [build it yourself](#build-and-contribute).

## Your files

Everything is in `%APPDATA%\DotaChatTranslator\` (Settings → General → *Open the app data folder*).

| File | What it is |
|---|---|
| `config.json` | your settings |
| `history.db` | the history (SQLite), including the speaker's name, not the hero; turn names off with Settings → General → *Save the player's name in the history* |
| `glossary.json` | optional: your own slang, same format as [`app/glossary.json`](app/glossary.json) |
| `app.log` | the log; attach it to bug reports |
| `hero_art\` | downloaded hero pictures |
| `voice\` | optional: voice engine, models, NVIDIA libraries |
| `webview\` | WebView2's own data for the window |
| `titlebar.pending` | present only while the window is starting with its own title bar |

**Uninstall:** press Home → **Remove integration** (deletes the file the app added to Dota's `cfg`), then delete the EXE and the `%APPDATA%\DotaChatTranslator` folder.

## When something is off

<details><summary>The window does not open</summary>

Install the Evergreen **WebView2 Runtime**, start the app again, and check `app.log`.
</details>

<details><summary>The window's top bar is missing or acts strangely</summary>

Turn on Settings → General → *Use the Windows title bar* and restart. If you cannot reach Settings, close the app and set `"native_titlebar": true` under `"webui"` in `config.json`.
</details>

<details><summary>It is slow to start</summary>

The EXE unpacks itself at every start and antivirus software may scan the files. The `startup:` lines in `app.log` time each step; include them in a report.
</details>

<details><summary>Stuck on <i>Waiting for Dota 2</i></summary>

Restart Dota 2 after installing the integration, and check the folder in Settings → Advanced.
</details>

<details><summary>Ctrl+Enter does nothing</summary>

Dota 2 must be the focused window. Settings → Translation → Write from the game shows if another program already owns the hotkey.
</details>

<details><summary>No overlay</summary>

Set Dota to **Borderless window** and check that *Show in-game overlay* is on.
</details>

<details><summary>Voice chat is not transcribed</summary>

Settings → Voice should say *Listening to Dota 2*. Make sure the language is not ticked under *Don't translate these languages*.
</details>

<details><summary>Lines stay untranslated</summary>

A free service may be limiting requests; the app moves on to another. `app.log` shows what happened.
</details>

<details><summary><i>Could not open port 53123</i></summary>

A second copy or another program holds the port. Change it under Settings → Advanced → Local port and press **Install integration** again.
</details>

## Known limits

- Windows only, with Dota 2 borderless or windowed.
- GSI chat events identify the sender by player slot. How much more the feed tells (player and hero) depends on the mode: playing, usually only you; spectating, maybe everyone.
- Screen-based portraits need the top bar visible, are calibrated for 16:9, and can be missing in event games that lay the bar out differently.
- The free translation services are unofficial: good, not perfect, and they may change or limit use at any time.

## Under the hood

<details><summary>The GSI feed</summary>

Match overlays and companion apps rely on this same feed. A single config file goes into `dota 2 beta/game/dota/cfg/gamestate_integration/`, and from then on Dota posts JSON to `127.0.0.1`. The receiver listens on loopback only, accepts size-limited JSON POSTs and asks for the `provider`, `map`, `player`, `hero` and `events` sections. The first payload at start-up, and of each new match, is a baseline, so old events are not replayed. Duplicates are suppressed per match.
</details>

<details><summary>From a line to the overlay</summary>

Lines are translated concurrently and written to History in chat order. Google (with MyMemory behind it) switches provider for a few minutes when rate-limited. With Gemini, lines that arrive close together go as one indexed batch, with up to two batches at once (`gemini_batch_workers`); a request with no answer fails fast and is retried once within the message's deadline. A missing or malformed row falls back on its own, never shifting a translation onto someone else's line. Other AI services get one request per message. If a provider is paused or backed up, lines go through Google. Work older than ten seconds is dropped and the original chat is shown instead.
</details>

<details><summary>The window, overlay and voice</summary>

The window is a page shipped inside the app and drawn by WebView2: no web server, and the page may not make network requests. It stays hidden until drawn, then comes forward (without taking focus from Dota). The overlay, typing box and calibrator are separate native windows. Voice uses Windows process loopback (no virtual audio cards); Silero VAD cuts out spoken sentences for Whisper.
</details>

More: [security boundaries](docs/SECURITY_BOUNDARIES.md) · [safety audit](docs/SAFETY_AUDIT.md) · [testing](TESTING.md) · [dependencies](DEPENDENCIES.md) · [roadmap](ROADMAP.md) · [changelog](CHANGELOG.md)

## Build and contribute

Windows and **Python 3.13** (the voice runtime is built for that version).

```powershell
git clone https://github.com/Glodar/DotaOverlayTranslator-GSI.git
cd DotaOverlayTranslator-GSI
py -m pip install -r requirements.txt
py -m pip install -r requirements-voice.txt  # only to run voice from source
py run.py            # run
.\build.bat          # dist\DotaChatTranslator.exe, with the voice payload inside
```

<details><summary>Where things are</summary>

```
app/
  core.py         the engine: GSI in, translation, overlay and history out
  gsi.py          the local Game State Integration server
  dota.py         finds the Dota 2 folder; installs and removes the GSI config
  translator.py   free providers with fallback, and the Dota glossary
  ai/             Gemini, Claude, OpenAI-compatible services, Sign in with ChatGPT
  overlay.py      the click-through overlay
  speakers.py     which picture and name go with a player
  portraits.py    copies portraits from the top bar and chat line
  heromatch.py    matches a copy with the downloaded pictures
  heroart.py      downloads hero pictures from Valve's image server
  players.py      the ten player slots and who is muted
  webwindow.py    opens the window (pywebview + WebView2) and runs the program's life
  winframe.py     the window frame and title bar
  webui/          the window's page (HTML, CSS, JS)
  uiapi.py        what the page may call, and the checks
  uischema.py     every setting: type, limits, label
  program.py      tray, hotkeys, updates, typing box, dialogs
  uithread.py     the Tk thread for overlay, typing box and calibrator
  composebox.py   the typing box over the game
  calibrator.py   the portrait calibrator
  winkeys.py      the hotkeys and sending to Dota's chat
  voice/          audio capture, voice detector, Whisper
  voicejobs.py    installing and removing voice parts
  history.py      the SQLite history
  updater.py      updates from GitHub Releases
  startup.py      start-up timings for app.log
  i18n.py         UI strings (en/es) and the language list
  glossary.json   the slang dictionary
run.py            start here
```
</details>

**Releasing:** set `__version__` in `app/__init__.py`, add to `CHANGELOG.md`, commit, then `git tag vX.Y.Z && git push origin vX.Y.Z`. GitHub Actions builds the EXE and publishes it with its checksum. For a trial build: **Actions → Build & Release → Run workflow** (the EXE is attached to that run only).

**Contributions welcome**, especially slang for your language ([`app/glossary.json`](app/glossary.json)) and interface translations: add the language to `STRINGS` in [`app/i18n.py`](app/i18n.py), `STR` in [`app/webui/i18n.js`](app/webui/i18n.js) and `UI_LANGS` in [`app/uischema.py`](app/uischema.py), then run `py tools/gen_webui_data.py`.

## Licence and thanks

[MIT](LICENSE). The idea of a GSI-based chat translator overlay was inspired by [Rucerdo's dota-translator](https://github.com/Rucerdo/dota-translator).

Dota 2 is a registered trademark of Valve Corporation. This project is not affiliated with Valve.
