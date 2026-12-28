"""Build the voice runtime archive that is embedded inside DotaChatTranslator.exe.

The executable contains this archive as a PyInstaller data resource. On first voice activation,
the app verifies and extracts it into %APPDATA%/DotaChatTranslator/voice/lib. It must be built
with the SAME Python version as the executable. The ZIP is an intermediate build artifact and
is not published as a separate release download.

Usage: python tools/build_voice_engine.py
"""
import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "voice-engine"
NAME = f"voice-engine-py{sys.version_info.major}{sys.version_info.minor}-win_amd64.zip"
OUT = ROOT / "build-voice" / NAME

# Already inside the .exe or not needed at run time
PRUNE = {"bin", "share", "include"}

shutil.rmtree(BUILD, ignore_errors=True)
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.unlink(missing_ok=True)
Path(str(OUT) + ".sha256").unlink(missing_ok=True)
BUILD.mkdir(parents=True)
subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-compile", "--only-binary=:all:",
                       "--target", str(BUILD), "-r", str(ROOT / "requirements-voice.txt")])
# faster-whisper without dependencies: this way it does not pull in PyAV (see requirements-voice.txt)
subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-compile", "--only-binary=:all:", "--no-deps",
                       "--target", str(BUILD), "faster-whisper==1.2.1"])
for p in list(BUILD.iterdir()):
    if p.name in PRUNE:
        shutil.rmtree(p, ignore_errors=True)
for p in BUILD.rglob("__pycache__"):
    shutil.rmtree(p, ignore_errors=True)
for p in BUILD.rglob("tests"):
    if p.is_dir() and p.parent.name in ("numpy", "onnxruntime", "av", "tokenizers"):
        shutil.rmtree(p, ignore_errors=True)

OUT.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for f in sorted(BUILD.rglob("*")):
        if f.is_file():
            z.write(f, f.relative_to(BUILD).as_posix())

# The sidecar is embedded beside the ZIP so the runtime can fail closed if the payload is damaged.
hash_path = Path(str(OUT) + ".sha256")
digest = hashlib.sha256()
with OUT.open("rb") as stream:
    for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
        digest.update(block)
hash_path.write_text(f"{digest.hexdigest()}  {OUT.name}\n", encoding="ascii")
print(f"{OUT}  {OUT.stat().st_size / 1e6:.0f} MB")
print(f"{hash_path}  {digest.hexdigest()}")
