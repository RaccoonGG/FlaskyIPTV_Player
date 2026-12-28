"""File operations for the voice runtime that survive files Windows keeps locked (stdlib only, unit-tested).

Windows cannot delete or overwrite a DLL that this process has loaded (ctranslate2, onnxruntime, cuBLAS...). It CAN
rename it. So a file that is in use is renamed to ``<name>.<n>.stale`` instead of failing: the original name is free
again (a reinstall in the same session works), and the stale files are deleted by ``cleanup_stale`` the next time the
app starts, before anything is loaded.
"""
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

STALE_SUFFIX = ".stale"
MARKER = ".complete"


def _stale_name(path: Path) -> Path:
    for n in range(1, 1000):
        candidate = path.with_name(f"{path.name}.{n}{STALE_SUFFIX}")
        if not candidate.exists():
            return candidate
    raise OSError(f"too many stale copies of {path.name}")


def free_path(path: Path) -> None:
    """Make ``path`` free for a new file: delete the old one or, if Windows says it is in use, rename it aside.

    Raises ``PermissionError`` (with a message the user can act on) only when it can neither be deleted nor renamed.
    """
    try:
        path.unlink()
        return
    except FileNotFoundError:
        return
    except OSError as first:
        error = first
    try:
        os.replace(path, _stale_name(path))
    except OSError:
        raise PermissionError(f"'{path.name}' is in use by this program. Restart the app and try again.") from error
    log.info("%s is in use; renamed it out of the way", path.name)


def remove_tree(path: Path) -> list[Path]:
    """Delete a folder as far as Windows allows. Returns the files that are still there (renamed to ``*.stale`` or,
    if even that failed, left untouched); an empty list means the folder is completely gone."""
    left: list[Path] = []
    if not path.exists():
        return left
    marker = path / MARKER
    try:  # first: a half-removed component must never look installed
        marker.unlink()
    except OSError:
        pass
    for folder, _dirs, files in os.walk(path, topdown=False):
        for name in files:
            target = Path(folder) / name
            if name.endswith(STALE_SUFFIX):  # an older leftover: delete it if possible, never rename it again
                try:
                    target.unlink()
                except OSError:
                    left.append(target)
                continue
            try:
                free_path(target)
            except PermissionError:
                left.append(target)
        for stale in Path(folder).glob(f"*{STALE_SUFFIX}"):  # the files renamed just now (and any that stayed)
            if stale not in left:
                left.append(stale)
        try:
            Path(folder).rmdir()
        except OSError:
            pass
    return left


def cleanup_stale(root: Path) -> int:
    """Delete the ``*.stale`` files a previous session had to leave behind, and the folders that are now empty.
    Returns how many files were deleted. Never raises."""
    removed = 0
    try:
        if not root.is_dir():
            return 0
        for folder, _dirs, files in os.walk(root, topdown=False):
            for name in files:
                if name.endswith(STALE_SUFFIX):
                    try:
                        (Path(folder) / name).unlink()
                        removed += 1
                    except OSError:
                        log.info("stale file %s is still in use", name)
            if Path(folder) != root:
                try:
                    Path(folder).rmdir()  # only succeeds when empty
                except OSError:
                    pass
    except OSError:
        log.debug("could not clean up stale voice files", exc_info=True)
    return removed


def folder_size_bytes(path: Path) -> int:
    total = 0
    try:
        for folder, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += (Path(folder) / name).stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total
