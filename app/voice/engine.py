"""Voice runtime installation and Whisper loading (faster-whisper / CTranslate2).

The Python runtime libraries are embedded inside the one-file EXE as a ZIP and are verified
with their embedded SHA-256 sidecar before being extracted on first use. The remaining data
lives under %APPDATA%/DotaChatTranslator/voice/:

  lib/      libraries from the embedded EXE payload (no GitHub download or authentication)
  cuda/     optional NVIDIA cuBLAS/cuDNN/NVRTC DLLs downloaded from official PyPI wheels
  models/   selected Whisper model weights downloaded from Hugging Face

Each installation step writes a .complete marker only after it finishes successfully. The four parts (the Whisper
engine, the NVIDIA libraries and each model) can be installed and removed on their own (``COMPONENTS``). Files that
Windows keeps locked because this process loaded them are renamed aside instead of failing (``files.free_path``).
"""
import ctypes
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import sysconfig
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable

from ..lazyreq import LazyRequests

from .. import __version__
from ..config import APP_DIR, resource_path
from . import files

log = logging.getLogger(__name__)
requests = LazyRequests()  # the real module is imported on first use (app/lazyreq.py)

VOICE_DIR = APP_DIR / "voice"
LIB_DIR = VOICE_DIR / "lib"
CUDA_DIR = VOICE_DIR / "cuda"
MODELS_DIR = VOICE_DIR / "models"
DOWNLOADS = VOICE_DIR / "downloads"
HEADERS = {"User-Agent": "DotaChatTranslator-voice"}

MODELS = {
    "turbo": {"repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
              "files": ["config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json"]},
    "small": {"repo": "Systran/faster-whisper-small",
              "files": ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]},
}

# Official NVIDIA packages on PyPI (versions with a Windows wheel, tested with CTranslate2 4.9)
CUDA_WHEELS = [("nvidia-cublas-cu12", "12.9.2.10"), ("nvidia-cudnn-cu12", "9.28.1.4"),
               ("nvidia-cuda-nvrtc-cu12", "12.9.86")]


def engine_zip_name() -> str:
    return f"voice-engine-py{sys.version_info.major}{sys.version_info.minor}-win_amd64.zip"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def nvidia_available() -> bool:
    """Is there an NVIDIA driver? (nvcuda.dll is installed by the driver)."""
    try:
        ctypes.WinDLL("nvcuda.dll")
        return True
    except OSError:
        return False


def _dev_cuda_dirs() -> list[Path]:
    """In development: DLLs of the nvidia-* packages installed with pip."""
    site = Path(sysconfig.get_paths()["purelib"])
    return [p for p in (site / "nvidia" / "cublas" / "bin", site / "nvidia" / "cudnn" / "bin",
                        site / "nvidia" / "cuda_nvrtc" / "bin") if p.is_dir()]


# ---------------- estado ----------------
_RUNTIME_IDS: dict[str, str] = {}
_LOGGED: set[tuple[str, str]] = set()


def runtime_id(archive: Path | None = None) -> str | None:
    """Identity of the voice runtime that is bundled in this EXE, from the CONTENT of its archive: the name, size and
    CRC of every file (read from the zip's directory, so it is fast). It does not change when the program is updated
    but the runtime is the same, so an app update no longer asks for a reinstall - and it does not depend on the zip's
    timestamps or compression, which differ from build to build. None: no bundled runtime to compare with."""
    if archive is None:
        bundled = _bundled_engine_paths()
        if not bundled:
            return None
        archive = bundled[0]
    key = str(archive)
    if key not in _RUNTIME_IDS:
        try:
            with zipfile.ZipFile(archive) as z:
                rows = sorted(f"{i.filename}\t{i.file_size}\t{i.CRC}" for i in z.infolist() if not i.is_dir())
        except (OSError, zipfile.BadZipFile):
            return None
        _RUNTIME_IDS[key] = "rt1-" + hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()[:32]
    return _RUNTIME_IDS[key]


def _installed_matches_runtime(archive: Path) -> bool:
    """Is every file of the bundled runtime on disk with the right size? (Used to accept an engine that was installed
    by an older version, whose marker holds the program version instead of the runtime id.)"""
    try:
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                target = LIB_DIR / Path(*PurePosixPath(info.filename.replace("\\", "/")).parts)
                if not target.is_file() or target.stat().st_size != info.file_size:
                    return False
    except (OSError, zipfile.BadZipFile):
        return False
    return True


# The packages requirements-voice.txt pins (plus faster-whisper). Their versions are what the app depends on; the many
# small packages they pull in (certifi, tqdm ...) are not pinned, so two builds of the same app can differ in them
# although the engine is the same. An app update must not ask for a reinstall because of that.
PINNED_PACKAGES = ("ctranslate2", "onnxruntime", "tokenizers", "huggingface_hub", "numpy", "faster_whisper")
_DIST_INFO = re.compile(r"(?P<name>[A-Za-z0-9_.]+)-(?P<version>[0-9][^-/]*)\.dist-info")


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def _versions(dist_info_names) -> dict[str, str]:
    """{'numpy': '2.3.2', ...} for the pinned packages, from names such as 'numpy-2.3.2.dist-info'."""
    found = {}
    for entry in dist_info_names:
        match = _DIST_INFO.fullmatch(entry)
        if match and _normal(match["name"]) in PINNED_PACKAGES:
            found[_normal(match["name"])] = match["version"]
    return found


def _is_pinned_path(first: str) -> bool:
    """Is this top-level name of the archive one of the pinned packages (its folder, its .libs or its dist-info)?"""
    first = _normal(first)
    return any(first == name or first.startswith(name + "_") for name in PINNED_PACKAGES)


def _installed_core_matches(archive: Path) -> bool:
    """The same pinned packages (same versions) are installed, and every file of theirs has the right size. Other
    packages may differ: they are small helpers. The answer is False when the bundled archive does not carry the
    version information of all the pinned packages."""
    try:
        with zipfile.ZipFile(archive) as z:
            members = [i for i in z.infolist() if not i.is_dir()]
        wanted = _versions({PurePosixPath(i.filename.replace("\\", "/")).parts[0] for i in members
                            if PurePosixPath(i.filename.replace("\\", "/")).parts})
        if set(wanted) != set(PINNED_PACKAGES):
            return False
        have = _versions(p.name for p in LIB_DIR.iterdir() if p.is_dir())
        if have != wanted:
            return False
        for info in members:
            parts = PurePosixPath(info.filename.replace("\\", "/")).parts
            if parts and _is_pinned_path(parts[0]):
                target = LIB_DIR / Path(*parts)
                if not target.is_file() or target.stat().st_size != info.file_size:
                    return False
    except (OSError, zipfile.BadZipFile):
        return False
    return True


def lib_ready() -> bool:
    if not is_frozen():
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False
    marker = LIB_DIR / ".complete"
    try:
        installed = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    bundled = _bundled_engine_paths()
    current = runtime_id(bundled[0]) if bundled else None
    if current is None:
        return installed == __version__  # no runtime to compare with (broken build): the old rule
    if installed == current:
        return True
    if not installed.startswith("rt1-") and _installed_matches_runtime(bundled[0]):
        try:  # an engine installed by an older version is the same runtime: remember that
            marker.write_text(current)
        except OSError:
            pass
        return True
    if _installed_core_matches(bundled[0]):  # another build of the same engine: only helper packages differ
        log.info("voice engine: installed %s, bundled %s: same pinned packages, kept", installed[:12], current[:12])
        try:
            marker.write_text(current)
        except OSError:
            pass
        return True
    if (installed, current) not in _LOGGED:  # this function is asked often; say it once
        _LOGGED.add((installed, current))
        log.info("voice engine: installed %s, bundled %s: not the same engine, reinstall needed", installed[:12],
                 current[:12])
    return False


def cuda_ready() -> bool:
    if not is_frozen() and len(_dev_cuda_dirs()) == 3:
        return True
    return (CUDA_DIR / ".complete").exists()


def model_ready(key: str) -> bool:
    return (MODELS_DIR / key / ".complete").exists()


def device_for(key: str, use_gpu: bool = True) -> str:
    """Choose the requested device independently of the Whisper model size.

    GPU acceleration is used only when the user enables it and an NVIDIA driver
    is present. Otherwise the model runs on the CPU.
    """
    return "cuda" if use_gpu and nvidia_available() else "cpu"


def ready(key: str, use_gpu: bool = True) -> bool:
    return lib_ready() and model_ready(key) and (device_for(key, use_gpu) == "cpu" or cuda_ready())


def installed_size_mb() -> int:
    return int(files.folder_size_bytes(VOICE_DIR) / 1e6)


def remove_all():
    """Remove everything (files this process has loaded are renamed aside and deleted at the next start)."""
    return files.remove_tree(VOICE_DIR)


def cleanup_stale() -> int:
    """Delete the files an earlier session had to leave behind (see ``files``). Call it before loading anything."""
    return files.cleanup_stale(VOICE_DIR)


# ---------------- components (each one installs and uninstalls on its own) ----------------
COMPONENTS = ("engine", "cuda", "turbo", "small")  # Whisper engine, NVIDIA libraries, and the two models


@dataclass
class ComponentInfo:
    component: str
    ready: bool
    size_mb: int
    available: bool = True  # False: cannot be installed on this PC (the NVIDIA libraries need an NVIDIA driver)


@dataclass
class RemoveResult:
    component: str
    freed_mb: int
    left: list  # files that are still on disk (in use by this session: renamed aside, deleted at the next start)


def component_dir(component: str) -> Path:
    if component == "engine":
        return LIB_DIR
    if component == "cuda":
        return CUDA_DIR
    if component in MODELS:
        return MODELS_DIR / component
    raise ValueError(f"unknown voice component: {component!r}")


def component_ready(component: str) -> bool:
    if component == "engine":
        return lib_ready()
    if component == "cuda":
        return cuda_ready()
    if component in MODELS:
        return model_ready(component)
    raise ValueError(f"unknown voice component: {component!r}")


def component_info(component: str) -> ComponentInfo:
    return ComponentInfo(component, component_ready(component),
                         int(files.folder_size_bytes(component_dir(component)) / 1e6),
                         available=(component != "cuda" or nvidia_available()))


def missing_components(key: str, use_gpu: bool = True) -> list[str]:
    """What the selected model/device still needs, in install order (empty = ready)."""
    missing = []
    if not lib_ready():
        missing.append("engine")
    if device_for(key, use_gpu) == "cuda" and not cuda_ready():
        missing.append("cuda")
    if not model_ready(key):
        missing.append(key)
    return missing


def remove_component(component: str) -> RemoveResult:
    path = component_dir(component)
    before = files.folder_size_bytes(path)
    left = files.remove_tree(path)
    result = RemoveResult(component, max(0, int((before - files.folder_size_bytes(path)) / 1e6)), left)
    log.info("voice: removed %s (%d MB freed, %d file(s) left for the next start)", component, result.freed_mb,
             len(left))
    return result


# CPU threads for Whisper. 2 has always been right: the 1.2.15 log shows that more threads did not make Turbo usable
# on the CPU (about 15 s per phrase with 6 threads, about 28 s with 2) - the cost is the encoder, see
# reuse_encoder_output() below.
CPU_THREADS = 2


# What the models need, for the note in the voice card: (VRAM in GB on the GPU with int8_float16, RAM in GB on the
# CPU with int8). Measured by faster-whisper's own benchmark (large-v3-turbo int8: 1545 MB GPU / 1526 MB RAM; fp16
# 2537 MB) and rounded up a little; the game itself uses VRAM too.
MODEL_NEEDS = {"turbo": (2.0, 1.6), "small": (1.0, 1.0)}


# ---------------- downloads ----------------
class Cancelled(Exception):
    pass


@dataclass
class Item:
    label: str
    url: str
    dest: Path
    size: int = 0
    sha256: str | None = None


def _copy_local_item(item: Item, progress: Callable[[int], None], cancel: threading.Event):
    """Copy an embedded/development payload with progress and cancellation support."""
    source = Path(item.url)
    if not source.is_file():
        raise FileNotFoundError(f"Local package not found: {source}")
    item.dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = item.dest.with_suffix(item.dest.suffix + ".copying")
    copied = 0
    total = item.size or source.stat().st_size
    try:
        with source.open("rb") as src, temporary.open("wb") as dst:
            progress(0)
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                if cancel.is_set():
                    raise Cancelled()
                dst.write(chunk)
                copied += len(chunk)
                progress(copied)
        files.free_path(item.dest)
        temporary.replace(item.dest)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _download(item: Item, progress: Callable[[int], None], cancel: threading.Event):
    """Download with resume (Range header) and optional SHA-256 verification."""
    item.dest.parent.mkdir(parents=True, exist_ok=True)
    part = item.dest.with_suffix(item.dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = dict(HEADERS)
    if have:
        headers["Range"] = f"bytes={have}-"
    with requests.get(item.url, headers=headers, stream=True, timeout=30, allow_redirects=True) as r:
        if r.status_code == 416:  # it was already complete
            pass
        else:
            r.raise_for_status()
            if have and r.status_code != 206:  # the server does not resume: start from scratch
                have = 0
            progress(have)
            with open(part, "ab" if have else "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    if cancel.is_set():
                        raise Cancelled()
                    f.write(chunk)
                    have += len(chunk)
                    progress(have)
    if item.sha256:
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
                h.update(block)
        if h.hexdigest() != item.sha256.lower():
            part.unlink(missing_ok=True)
            raise ValueError(f"{item.label}: SHA-256 mismatch")
    files.free_path(item.dest)
    part.replace(item.dest)


def _pypi_wheel(name: str, version: str) -> Item:
    r = requests.get(f"https://pypi.org/pypi/{name}/{version}/json", headers=HEADERS, timeout=15)
    r.raise_for_status()
    for u in r.json()["urls"]:
        if u["filename"].endswith("win_amd64.whl"):
            return Item(name, u["url"], DOWNLOADS / u["filename"], u["size"], u["digests"]["sha256"])
    raise ValueError(f"{name} {version} has no package for Windows")


def _model_items(key: str) -> list[Item]:
    repo = MODELS[key]["repo"]
    r = requests.get(f"https://huggingface.co/api/models/{repo}/tree/main", headers=HEADERS, timeout=15)
    r.raise_for_status()
    sizes = {f["path"]: f.get("size", 0) for f in r.json()}
    return [Item(f"{key}/{f}", f"https://huggingface.co/{repo}/resolve/main/{f}", MODELS_DIR / key / f,
                 sizes.get(f, 0)) for f in MODELS[key]["files"]]


def _read_embedded_sha256(sha_path: Path, expected_name: str) -> str:
    """Read the build-generated SHA256SUMS-style sidecar for one embedded payload."""
    for line in sha_path.read_text(encoding="ascii").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*").replace("\\", "/").split("/")[-1] == expected_name:
            digest = parts[0].lower()
            if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
                return digest
            raise ValueError("The voice engine's SHA-256 checksum is not in a valid format.")
    raise ValueError("The built-in checksum does not contain the voice engine archive.")


def _bundled_engine_paths() -> tuple[Path, Path] | None:
    """Locate the voice payload inside the PyInstaller bundle (or dist/ while developing)."""
    name = engine_zip_name()
    bundled = resource_path(f"voice_payload/{name}")
    checksum = resource_path(f"voice_payload/{name}.sha256")
    if bundled.is_file() and checksum.is_file():
        return bundled, checksum
    if not is_frozen():
        project_root = Path(__file__).resolve().parents[2]
        dev_zip = project_root / "build-voice" / name
        dev_sha = Path(str(dev_zip) + ".sha256")
        if dev_zip.is_file() and dev_sha.is_file():
            return dev_zip, dev_sha
    return None


def _engine_item() -> Item:
    # Test/development override only; a frozen release must use its embedded payload exclusively.
    override = os.environ.get("DCT_VOICE_ENGINE_URL") if not is_frozen() else None
    if override:
        return Item("engine", override, DOWNLOADS / engine_zip_name())

    bundled = _bundled_engine_paths()
    if bundled:
        archive, sidecar = bundled
        digest = _read_embedded_sha256(sidecar, archive.name)
        return Item("engine", str(archive), DOWNLOADS / archive.name, archive.stat().st_size, digest)

    if is_frozen():
        raise FileNotFoundError(
            "The executable does not contain the built-in voice engine. Reinstall a complete build."
        )
    raise FileNotFoundError(
        "The local voice engine package was not found. In development, install requirements-voice.txt "
        "or build the package with tools/build_voice_engine.py."
    )


def _verify_sha256(path: Path, expected: str, label: str):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected.lower():
        raise ValueError(f"{label}: SHA-256 mismatch; the package was rejected.")


def _safe_extract_engine_zip(archive: Path, destination: Path):
    """Reject absolute paths, traversal and symlink entries before extracting the bundled ZIP."""
    import stat

    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            normalized = info.filename.replace("\\", "/")
            member = PurePosixPath(normalized)
            mode = info.external_attr >> 16
            if (member.is_absolute() or not member.parts or ".." in member.parts
                    or (member.parts and ":" in member.parts[0])
                    or stat.S_ISLNK(mode)):
                raise ValueError(f"Unsafe entry in the voice engine: {info.filename!r}")
            target = (root / Path(*member.parts)).resolve()
            if target != root and root not in target.parents:
                raise ValueError(f"Path outside the destination in the voice engine: {info.filename!r}")
        for info in z.infolist():  # everything was validated above; now write, one member at a time
            target = root / Path(*PurePosixPath(info.filename.replace("\\", "/")).parts)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            files.free_path(target)  # an old DLL this process has loaded is renamed aside, not an error
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, 4 * 1024 * 1024)


def plan(key: str, use_gpu: bool = True) -> list[tuple[str, list[Item]]]:
    """Preflight for model 'key': [(step, items)]. This only fetches package metadata."""
    steps = []
    if not lib_ready():
        steps.append(("engine", [_engine_item()]))
    if device_for(key, use_gpu) == "cuda" and not cuda_ready():
        steps.append(("cuda", [_pypi_wheel(n, v) for n, v in CUDA_WHEELS]))
    if not model_ready(key):
        steps.append(("model", _model_items(key)))
    return steps


def plan_component(component: str) -> list[tuple[str, list[Item]]]:
    """Preflight for ONE component (its own Install button): [] when it is already installed."""
    if component_ready(component):
        return []
    if component == "engine":
        return [("engine", [_engine_item()])]
    if component == "cuda":
        return [("cuda", [_pypi_wheel(n, v) for n, v in CUDA_WHEELS])]
    return [("model", _model_items(component))]


def install(key: str, progress: Callable[[str, int, int], None], cancel: threading.Event,
            use_gpu: bool = True, steps: list[tuple[str, list[Item]]] | None = None):
    """Install missing components; optional preflight steps avoid repeating metadata requests."""
    steps = plan(key, use_gpu) if steps is None else steps
    total = sum(i.size for _s, items in steps for i in items) or 1
    done_before = 0
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    for step, items in steps:
        for item in items:
            if item.url and not item.url.startswith("http"):
                if Path(item.url) != item.dest:
                    _copy_local_item(item, lambda n, b=done_before: progress(step, b + n, total), cancel)
            elif not item.dest.exists():
                _download(item, lambda n, b=done_before: progress(step, b + n, total), cancel)
            if item.sha256:
                _verify_sha256(item.dest, item.sha256, item.label)
            done_before += item.size or (item.dest.stat().st_size if item.dest.exists() else 0)
            progress(step, done_before, total)
        _finish_step(step, items, key)
    shutil.rmtree(DOWNLOADS, ignore_errors=True)


def _finish_step(step: str, items: list[Item], key: str):
    if step == "engine":
        files.remove_tree(LIB_DIR)  # files in use by this session are renamed aside, not an error
        _safe_extract_engine_zip(items[0].dest, LIB_DIR)
        bundled = _bundled_engine_paths()
        (LIB_DIR / ".complete").write_text((runtime_id(bundled[0]) if bundled else None) or __version__)
    elif step == "cuda":
        CUDA_DIR.mkdir(parents=True, exist_ok=True)
        for item in items:
            with zipfile.ZipFile(item.dest) as z:
                for name in z.namelist():
                    if name.lower().endswith(".dll") and "/bin/" in name.replace("\\", "/"):
                        target = CUDA_DIR / Path(name).name
                        files.free_path(target)  # a cuBLAS/cuDNN DLL that this process loaded is renamed aside
                        with z.open(name) as src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
            item.dest.unlink(missing_ok=True)
        (CUDA_DIR / ".complete").write_text(json.dumps(CUDA_WHEELS))
    elif step == "model":
        (MODELS_DIR / key / ".complete").write_text(MODELS[key]["repo"])
    log.info("voice install: step '%s' finished%s", step, f" ({key})" if step == "model" else "")


# ---------------- carga ----------------
_dll_handles: list = []


def _stub_av():
    """faster-whisper imports PyAV ('av') only to read audio files, which we do not do (we pass it
    the already captured audio). PyAV is not in the engine (64 MB of FFmpeg): if absent, an empty module is enough."""
    if "av" in sys.modules:
        return
    try:
        import av  # noqa: F401
    except ImportError:
        import types
        stub = types.ModuleType("av")
        stub.__doc__ = "stand-in: PyAV is not used in Dota Chat Translator"
        sys.modules["av"] = stub


def activate():
    """Makes the engine importable: adds lib/ to sys.path and the CUDA DLLs to the DLL search path."""
    if is_frozen() and str(LIB_DIR) not in sys.path:
        sys.path.insert(0, str(LIB_DIR))
    _stub_av()
    dirs = _dev_cuda_dirs() if (not is_frozen() and len(_dev_cuda_dirs()) == 3) else [CUDA_DIR]
    for d in dirs:
        if d.is_dir() and str(d) not in os.environ.get("PATH", ""):
            _dll_handles.append(os.add_dll_directory(str(d)))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


def reuse_encoder_output(model) -> None:
    """Makes faster-whisper encode each phrase once instead of twice.

    With the language on auto-detect, faster-whisper 1.2.1 encodes the 30 s window inside ``detect_language()`` and then
    encodes it AGAIN in ``generate_segments()`` to transcribe it. The encoder is almost the whole cost of a phrase
    (Whisper always works on a padded 30 s window, however short the phrase is), so every phrase took twice as long as
    needed. ``generate_segments`` already has an ``encoder_output`` parameter for exactly this, but ``transcribe()`` never
    fills it. This remembers the output of the FIRST encoder call made inside ``detect_language()`` and hands it to
    ``generate_segments()`` of the same ``transcribe()`` call. (The two windows are not byte-identical - the second one
    drops the last mel frame, 10 ms - so an exact-match cache, which 1.2.15/1.2.16 used, never hit.)

    Raises AttributeError for a faster-whisper that does not look like 1.2.x; the caller then keeps the plain model.
    """
    for name in ("encode", "detect_language", "generate_segments", "transcribe"):
        if not callable(getattr(model, name, None)):
            raise AttributeError(name)
    encode, detect, generate, transcribe = (model.encode, model.detect_language, model.generate_segments,
                                            model.transcribe)
    state: dict = {"capturing": False, "first": None}

    def encode_wrapper(features, *args, **kwargs):
        output = encode(features, *args, **kwargs)
        if state["capturing"] and state["first"] is None:
            state["first"] = output  # the window the language was detected on
        return output

    def detect_wrapper(*args, **kwargs):
        state["capturing"], state["first"] = True, None
        try:
            return detect(*args, **kwargs)
        except BaseException:
            state["first"] = None
            raise
        finally:
            state["capturing"] = False

    def transcribe_wrapper(*args, **kwargs):
        state["first"] = None  # nothing from an earlier call may leak into this one (e.g. when the language is given)
        return transcribe(*args, **kwargs)

    def generate_wrapper(features, tokenizer, options, log_progress, encoder_output=None, *args, **kwargs):
        if encoder_output is None and state["first"] is not None:
            encoder_output = state["first"]
        state["first"] = None
        return generate(features, tokenizer, options, log_progress, encoder_output, *args, **kwargs)

    model.encode, model.detect_language = encode_wrapper, detect_wrapper
    model.transcribe, model.generate_segments = transcribe_wrapper, generate_wrapper


def load_model(key: str, cpu_threads: int | None = None, use_gpu: bool = True):
    """Load the selected Whisper model on the user-selected device when available."""
    activate()
    from faster_whisper import WhisperModel
    device = device_for(key, use_gpu)
    if device == "cuda":
        import ctranslate2
        if ctranslate2.get_cuda_device_count() < 1:
            log.warning("CUDA not available; using the CPU")
            device = "cpu"
    compute = "int8_float16" if device == "cuda" else "int8"
    threads = cpu_threads if cpu_threads else CPU_THREADS
    started = time.monotonic()
    model = WhisperModel(str(MODELS_DIR / key), device=device, compute_type=compute, cpu_threads=threads)
    log.info("voice model '%s' loaded on %s (%s, %d CPU threads) in %.1f s", key, device, compute, threads,
             time.monotonic() - started)
    try:
        reuse_encoder_output(model)
    except Exception:  # an unexpected faster-whisper version: it still works, just slower
        log.warning("could not enable the encoder reuse", exc_info=True)
    return model, device
