"""Build dist/DotaChatTranslator.exe as a one-file Windows executable.

The voice runtime ZIP and its SHA-256 sidecar are embedded as data under voice_payload/; the
application installs that local payload on first voice activation. Whisper model weights and
optional NVIDIA CUDA libraries remain separate downloads because they are substantially larger.

The executable also includes:
  - app/voice/_stdlib_refs.py: standard-library modules required by the optional voice runtime
  - app/webui/: the program window's page (pywebview's own PyInstaller hook adds its WebView2 DLLs)
  - python3.dll and vcruntime140_1.dll when present in the build Python installation

A one-file EXE unpacks itself at every start, so unused files cost start-up time: see EXCLUDE and tools/pyi_hooks.

Usage: python tools/build_exe.py (after tools/build_voice_engine.py)
"""
import hashlib
import sys
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent.parent
BASE = Path(sys.base_prefix)
EXCLUDE = ["numpy", "faster_whisper", "ctranslate2", "onnxruntime", "av", "tokenizers", "huggingface_hub", "torch",
           # Pillow parts the program never uses (AVIF pictures, drawing text): about 10 MB less to unpack at each start
           "PIL._avif", "PIL._imagingft"]
VOICE_ZIP = ROOT / "build-voice" / f"voice-engine-py{sys.version_info.major}{sys.version_info.minor}-win_amd64.zip"
VOICE_SHA = Path(str(VOICE_ZIP) + ".sha256")
if not VOICE_ZIP.is_file() or not VOICE_SHA.is_file():
    raise SystemExit(
        "Voice runtime payload is missing. Run tools/build_voice_engine.py before tools/build_exe.py."
    )
try:
    expected = VOICE_SHA.read_text(encoding="ascii").split()[0].lower()
except (OSError, IndexError):
    raise SystemExit("Voice runtime SHA-256 sidecar is unreadable.")
digest = hashlib.sha256()
with VOICE_ZIP.open("rb") as stream:
    for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
        digest.update(block)
if len(expected) != 64 or digest.hexdigest() != expected:
    raise SystemExit("Voice runtime ZIP failed SHA-256 verification; refusing to build the EXE.")

args = [
    str(ROOT / "run.py"),
    "--noconfirm", "--clean", "--onefile", "--windowed",
    "--name", "DotaChatTranslator",
    "--icon", str(ROOT / "assets" / "icon.ico"),
    "--manifest", str(ROOT / "assets" / "app.manifest"),
    "--add-data", f"{ROOT / 'assets' / 'icon.ico'};assets",
    "--add-data", f"{ROOT / 'assets' / 'icon.png'};assets",   # tray icon
    "--add-data", f"{ROOT / 'assets' / 'lid.176.ftz'};assets",   # fastText language model (CC BY-SA 3.0)
    "--add-data", f"{ROOT / 'THIRD_PARTY_NOTICES.md'};.",
    "--hidden-import", "fasttext",
    "--hidden-import", "gcld3",
    "--add-data", f"{ROOT / 'app' / 'glossary.json'};app",
    "--add-data", f"{ROOT / 'app' / 'webui'};app/webui",       # the program window's page
    "--add-data", f"{VOICE_ZIP};voice_payload",
    "--add-data", f"{VOICE_SHA};voice_payload",
    "--hidden-import", "app.voice._stdlib_refs",
    "--hidden-import", "pystray._win32",
    # Optional Windows OCR (app/ocr.py loads these lazily; only used with "Read speaker names")
    "--hidden-import", "winrt.runtime",
    "--hidden-import", "winrt.windows.media.ocr",
    "--hidden-import", "winrt.windows.graphics.imaging",
    "--hidden-import", "winrt.windows.storage.streams",
    "--hidden-import", "winrt.windows.foundation",
    "--hidden-import", "winrt.windows.foundation.collections",
    "--hidden-import", "winrt.windows.globalization",
    "--additional-hooks-dir", str(ROOT / "tools" / "pyi_hooks"),   # leaves unused Tcl/Tk files out
    "--distpath", str(ROOT / "dist"),
    "--workpath", str(ROOT / "build"),
    "--specpath", str(ROOT / "build"),
]
for dll in ("python3.dll", "vcruntime140_1.dll"):
    if (BASE / dll).exists():
        args += ["--add-binary", f"{BASE / dll};."]
for mod in EXCLUDE:
    args += ["--exclude-module", mod]

PyInstaller.__main__.run(args)
print(f"Done: {ROOT / 'dist' / 'DotaChatTranslator.exe'}")
