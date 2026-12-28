"""Allow-list of native (ctypes) calls: the stronger half of the safety boundary.

The deny-list in test_security_boundary.py only catches API names it knows. This
test inventories every function the app resolves from a Windows DLL and fails on
anything not reviewed here. To add a call: justify it in docs/SECURITY_BOUNDARIES.md,
add it below, and keep HANDOFF.md section 6 in sync.

Never allowed, whatever the justification: opening a handle to the Dota process,
reading/writing its memory, injecting code or attaching a debugger.
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ALLOWED = {
    # window/foreground/rect queries, own hotkeys, synthetic keys for the outgoing message
    "user32": {
        "AttachThreadInput", "BringWindowToTop", "ClientToScreen", "FindWindowW", "GetAsyncKeyState",
        "GetAwarenessFromDpiAwarenessContext", "GetClientRect", "GetForegroundWindow", "GetMessageW",
        "GetParent", "GetSystemMetrics", "GetThreadDpiAwarenessContext", "GetWindowLongW", "GetWindowTextW",
        "GetWindowThreadProcessId", "MapVirtualKeyW", "PeekMessageW", "PostThreadMessageW",
        "RegisterHotKey", "SetForegroundWindow", "SetProcessDPIAware", "SetProcessDpiAwarenessContext",
        "SetWindowLongW", "SetWindowPos", "ShowWindow", "UnregisterHotKey", "keybd_event",
        # app/winframe.py, on the HWND of our own window only: its frame, its title bar, its buttons and drags
        "GetCursorPos", "GetDpiForWindow", "GetSystemMetricsForDpi", "IsWindowVisible", "IsZoomed", "PostMessageW",
        "ReleaseCapture", "SendMessageW",
    },
    # own-thread housekeeping; the Toolhelp *process list* snapshot only reads PIDs/names (no OpenProcess)
    "kernel32": {
        "CloseHandle", "CreateEventW", "CreateToolhelp32Snapshot", "GetCurrentThread", "GetCurrentThreadId",
        "SetEvent",
        "GetUserDefaultUILanguage", "LocalFree", "Process32FirstW", "Process32NextW", "SetThreadPriority",
        "WaitForSingleObject",
    },
    "shcore": {"SetProcessDpiAwareness"},
    "dwmapi": {"DwmSetWindowAttribute"},                              # cloaks our window until its page is drawn
    "comctl32": {"SetWindowSubclass", "DefSubclassProc", "RemoveWindowSubclass"},   # our window's own messages
    "crypt32": {"CryptProtectData", "CryptUnprotectData"},          # DPAPI for the user's API keys
    "mmdevapi": {"ActivateAudioInterfaceAsync"},                      # voice: process-loopback audio
    "nvcuda": set(),                                                  # voice: only checks that the driver loads
}
IGNORED_ATTRIBUTES = {"argtypes", "restype", "errcheck"}
DLL_ALIASES = {"mmdevapi.dll": "mmdevapi", "nvcuda.dll": "nvcuda"}


def _dll_name(expr: ast.AST):
    """Return the DLL a ctypes expression refers to, or None."""
    text = ast.unparse(expr)
    match = re.search(r"\b(?:windll|oledll)\.(\w+)", text)
    if match:
        return match.group(1).lower()
    match = re.search(r"\bWinDLL\(\s*[\"']([\w.]+)[\"']", text)
    if match:
        name = match.group(1).lower()
        return DLL_ALIASES.get(name, name.removesuffix(".dll"))
    if re.search(r"\b(?:CDLL|cdll|PyDLL|pydll)\b", text):
        return "<cdll>"
    return None


def native_calls():
    """{(dll, function): [locations]} for every attribute resolved from a ctypes DLL object."""
    found, loaded = {}, {}
    files = sorted((ROOT / "app").rglob("*.py")) + sorted((ROOT / "tools").rglob("*.py")) + sorted(ROOT.glob("*.py"))
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                target = node.targets[0]
                pairs = []
                if isinstance(target, ast.Name):
                    pairs = [(target, node.value)]
                elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                    pairs = list(zip(target.elts, node.value.elts))
                for name, value in pairs:
                    dll = _dll_name(value) if isinstance(name, ast.Name) else None
                    if dll:
                        aliases[name.id] = dll
            if isinstance(node, ast.Call):
                dll = _dll_name(node.func) if isinstance(node.func, ast.Attribute) and node.func.attr in {"WinDLL", "CDLL"} else None
                if dll:
                    loaded.setdefault(dll, []).append(f"{path.relative_to(ROOT)}:{node.lineno}")
        for node in ast.walk(tree):
            location = f"{path.relative_to(ROOT)}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Attribute) and node.attr not in IGNORED_ATTRIBUTES:
                base = node.value
                dll = aliases.get(base.id) if isinstance(base, ast.Name) else _dll_name(base)
                if dll and not (isinstance(base, ast.Attribute) and base.attr in {"windll", "oledll"}):
                    if isinstance(base, ast.Attribute) and base.attr == "ctypes":
                        continue
                    found.setdefault((dll, node.attr), []).append(location)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                    and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)):
                base = node.args[0]
                dll = aliases.get(base.id) if isinstance(base, ast.Name) else None
                if dll:
                    found.setdefault((dll, node.args[1].value), []).append(location)
    return found, loaded


class Win32AllowListTests(unittest.TestCase):
    def test_every_native_call_is_on_the_reviewed_allow_list(self):
        found, _loaded = native_calls()
        unexpected = [f"{dll}.{function} at {', '.join(places[:3])}"
                      for (dll, function), places in sorted(found.items())
                      if function not in ALLOWED.get(dll, set())]
        self.assertEqual(unexpected, [], "Native call(s) not on the reviewed allow-list (see module docstring):\n"
                         + "\n".join(unexpected))

    def test_only_reviewed_libraries_are_loaded(self):
        _found, loaded = native_calls()
        unexpected = sorted(set(loaded) - set(ALLOWED))
        self.assertEqual(unexpected, [], f"Unreviewed DLL(s) loaded: {unexpected}")

    def test_inventory_is_not_vacuous(self):
        """Guards the guard: if the scanner stops seeing calls, the allow-list proves nothing."""
        found, _ = native_calls()
        seen = {pair for pair in found}
        for pair in (("user32", "RegisterHotKey"), ("user32", "FindWindowW"), ("kernel32", "Process32NextW"),
                     ("mmdevapi", "ActivateAudioInterfaceAsync"), ("crypt32", "CryptProtectData"),
                     ("user32", "SetProcessDpiAwarenessContext")):
            self.assertIn(pair, seen)
        self.assertGreaterEqual(len(seen), 40)

    def test_scanner_flags_a_forbidden_call(self):
        """The detector itself must catch an unreviewed function (self-test with synthetic source)."""
        tree = ast.parse("import ctypes\nk = ctypes.WinDLL('kernel32')\nk.OpenProcess(1, 0, 4)\n"
                         "ctypes.windll.kernel32.ReadProcessMemory\n")
        names = set()
        aliases = {"k": "kernel32"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                base = node.value
                dll = aliases.get(base.id) if isinstance(base, ast.Name) else _dll_name(base)
                if dll == "kernel32":
                    names.add(node.attr)
        self.assertTrue({"OpenProcess", "ReadProcessMemory"} <= names)
        self.assertFalse({"OpenProcess", "ReadProcessMemory"} & ALLOWED["kernel32"])


if __name__ == "__main__":
    unittest.main()
