# Third-party notices

Dota Chat Translator bundles or depends on the following components. Their licences apply to those components only.

## Language identification model (bundled file `assets/lid.176.ftz`)

- **fastText language identification model `lid.176.ftz`** (176 languages, compressed).
- Authors: Armand Joulin, Edouard Grave, Piotr Bojanowski, Matthijs Douze, Hérve Jégou, Tomas Mikolov (Facebook AI Research).
- Source: <https://fasttext.cc/docs/en/language-identification.html>
- Licence: **Creative Commons Attribution-ShareAlike 3.0 (CC BY-SA 3.0)** - <https://creativecommons.org/licenses/by-sa/3.0/>
- The file is distributed **unmodified** (SHA-256 `8f3472cfe8738a7b6099e8e999c3cbfae0dcd15696aac7d7738a8039db603e83`,
  938,013 bytes); the application verifies this hash before loading it. The ShareAlike condition applies to the model
  and to adaptations of it, not to this application's source code.
- Please cite when you reuse it: A. Joulin, E. Grave, P. Bojanowski, T. Mikolov, *Bag of Tricks for Efficient Text
  Classification*; and A. Joulin et al., *FastText.zip: Compressing text classification models*.

## Python packages (installed from PyPI, not copied into this repository)

| Package | Licence | Use |
|---|---|---|
| `fasttext-predict` | MIT | runs the fastText language model (prediction only) |
| `cld3-py` (Compact Language Detector 3 bindings) | Apache-2.0 | optional second language detector |
| `pystray` | LGPL-3.0 | system-tray icon |
| `winrt-runtime` and the `winrt-Windows.*` projections (pywinrt) | MIT | Windows' built-in text recognition (speaker names, optional) |
| `requests`, `pillow`, `comtypes`, `anthropic` | see each project | application dependencies |
| `pywebview` | BSD-3-Clause | the app's window (Windows) |
| `pythonnet`, `clr_loader` | MIT | .NET bridge used by pywebview |
| `bottle`, `proxy_tools` | MIT | required by pywebview |
| `typing_extensions` | PSF-2.0 | required by pywebview |
| `cffi`, `pycparser` | MIT-0, BSD-3-Clause | required by `clr_loader` |

pywebview's package includes Microsoft's WebView2 SDK libraries (`Microsoft.Web.WebView2.*.dll`, `WebView2Loader.dll`),
under Microsoft's licence for that SDK; the build copies them into the `.exe`. The WebView2 Runtime itself is not included.

CLD3 is Copyright 2016 Google Inc., Apache License 2.0.

## Hero pictures

Optionally downloaded at run time from Valve's public web image server into the user's own app-data folder. They are
Valve's artwork: not part of this repository or its releases. The game's typeface (Radiance) is not used or included.

## Ideas

The idea of reading the speaker's name from the game's chat line and drawing translations in the game's own chat layout
was seen in [sc0rebreaker/dota-translator](https://github.com/sc0rebreaker/dota-translator) (PolyForm Noncommercial).
This project's code for it is its own; no code from that project is included.
