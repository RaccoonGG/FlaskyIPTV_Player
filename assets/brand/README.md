# Brand assets (v1.2.29)

The logo is the icon supplied by the project owner (Raccoon/GG, 2026-12-21) as the app's logo: a gold message bubble
with the Latin "A" and a crimson glass bubble with the Cyrillic "Я", a glowing fissure between them (the language gap),
on black glass with a gold rim. The colour scheme of the window (black, gold, Dota red) comes from it. Nothing here comes from Valve,
from Dota 2 or from the master project (as supplied): no hero art, no game logo, no game font.

| File | What |
|---|---|
| `icon_master.png` | 1024 x 1024 master, transparent corners. Everything below is made from it. |
| `../icon.png` | 512 x 512 copy: the tray image, the README header. |
| `../icon.ico` | 16, 24, 32, 48, 64, 128, 256 px (the file supplied with the art): the EXE, the window and the shortcut. |
| `../../app/webui/img/logo.png` | 256 x 256 copy for the window interface (sidebar, About). |

The window interface's own drawings are original vector art in the same colours: `app/webui/img/empty.svg` (empty
states) and the background fissure, which `tools/gen_scene.py` writes into `app/webui/index.html`.

To make the smaller sizes again: `Image.open("icon_master.png").resize((512, 512), Image.LANCZOS)` (Pillow, LANCZOS);
the ICO is the supplied file.
