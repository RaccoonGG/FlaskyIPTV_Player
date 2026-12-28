"""Replaces PyInstaller's own Tcl/Tk hook (used through --additional-hooks-dir in tools/build_exe.py).

A one-file EXE writes every bundled file to a temporary folder at every start, and Tcl/Tk's data is by far the largest
number of them. The program uses Tcl/Tk only for the overlay, the typing box, the calibrator and Windows' own message
box, none of which needs time zones (Tcl's ``clock``), translated texts for Tk's non-native dialogs or Tk's logos.
"""
from PyInstaller.utils.hooks.tcl_tk import tcltk_info

# Folder names inside the EXE; everything else (encodings, Tk scripts, ttk themes, Tcl modules) stays.
UNUSED = ("_tcl_data/tzdata/", "_tcl_data/msgs/", "_tk_data/msgs/", "_tk_data/images/")


def wanted(entries):
    """``entries``: PyInstaller's (name inside the EXE, source file, type) triples."""
    return [entry for entry in entries if not entry[0].replace("\\", "/").startswith(UNUSED)]


def hook(hook_api):
    # the same build-stopping checks as the hook this one replaces (older PyInstaller has no such flags)
    if getattr(tcltk_info, "tcl_data_missing", False):
        raise SystemExit(f"ERROR: Tcl data directory ({tcltk_info.tcl_data_dir!r}) could not be collected!")
    if getattr(tcltk_info, "tk_data_missing", False):
        raise SystemExit(f"ERROR: Tk data directory ({tcltk_info.tk_data_dir!r}) could not be collected!")
    hook_api.add_datas(wanted(tcltk_info.data_files))
