"""Installs the voice engine in a data folder WITHOUT downloading anything (for local tests of the .exe):
  - lib/   from build-voice/voice-engine-pyXY-win_amd64.zip (intermediate artefact)
  - cuda/  copying the DLLs of the nvidia-* packages installed with pip
  - models/ link (junction) to the models already downloaded in %APPDATA%, if the destination is different

Usage: python tools/preinstall_voice.py <destination DotaChatTranslator folder>
"""
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
dest = Path(sys.argv[1]) / "voice"
real_models = Path(os.environ["APPDATA"]) / "DotaChatTranslator" / "voice" / "models"
zip_path = ROOT / "build-voice" / f"voice-engine-py{sys.version_info.major}{sys.version_info.minor}-win_amd64.zip"

lib = dest / "lib"
shutil.rmtree(lib, ignore_errors=True)
import hashlib
sidecar = Path(str(zip_path) + ".sha256")
expected = sidecar.read_text(encoding="ascii").split()[0]
actual = hashlib.sha256(zip_path.read_bytes()).hexdigest()
if actual != expected:
    raise SystemExit("The voice package's SHA-256 does not match")
with zipfile.ZipFile(zip_path) as z:
    root = lib.resolve()
    for info in z.infolist():
        member = Path(info.filename.replace("\\", "/"))
        target = (root / member).resolve()
        if member.is_absolute() or ".." in member.parts or (target != root and root not in target.parents):
            raise SystemExit(f"Unsafe entry in the package: {info.filename}")
    z.extractall(root)
(lib / ".complete").write_text("local")
print("lib:", lib)

cuda = dest / "cuda"
cuda.mkdir(parents=True, exist_ok=True)
site = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
n = 0
for sub in ("cublas", "cudnn", "cuda_nvrtc"):
    for dll in (site / sub / "bin").glob("*.dll"):
        if not (cuda / dll.name).exists():
            shutil.copy2(dll, cuda / dll.name)
        n += 1
(cuda / ".complete").write_text(json.dumps("local"))
print(f"cuda: {n} DLLs in {cuda}")

models = dest / "models"
if models.resolve() != real_models.resolve() and not models.exists():
    subprocess.check_call(["cmd", "/c", "mklink", "/J", str(models), str(real_models)], stdout=subprocess.DEVNULL)
print("models:", models, "->", sorted(p.name for p in models.iterdir()))
