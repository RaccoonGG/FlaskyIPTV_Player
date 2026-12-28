"""Fail CI if game-process memory access or injection enters runtime code."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
TOOLS = ROOT / "tools"
GITHUB = ROOT / ".github"
SOURCE_SUFFIXES = {".py", ".ps1", ".js", ".c", ".h", ".cpp", ".cs", ".rs", ".go", ".bat", ".cmd", ".yml", ".yaml", ".spec"}

FORBIDDEN_APIS = re.compile(
    r"\b(?:OpenProcess|ReadProcessMemory|WriteProcessMemory|"
    r"NtReadVirtualMemory|NtWriteVirtualMemory|"
    r"VirtualAllocEx|VirtualProtectEx|CreateRemoteThread|QueueUserAPC|"
    r"process_vm_readv|process_vm_writev|ptrace|"
    r"NtQueryInformationProcess|NtCreateThreadEx|NtMapViewOfSection|VirtualQueryEx|"
    r"MiniDumpWriteDump|DebugActiveProcess|WaitForDebugEvent|"
    r"SetThreadContext|GetThreadContext|SuspendThread|ResumeThread|"
    r"SetWindowsHookEx[AW]?|"
    r"Module32First[AW]?|Module32Next[AW]?|TH32CS_SNAPMODULE(?:32)?|"
    r"EnumProcessModules(?:Ex)?|GetModuleInformation|"
    r"DuplicateHandle|LoadLibrary[AW]?Remote)\b",
    re.IGNORECASE,
)
FORBIDDEN_MODULES = re.compile(r"\b(?:pymem|memprocfs|frida|pydbg|winappdbg|pyinjector|pynput)\b", re.IGNORECASE)


class GameProcessSafetyBoundaryTests(unittest.TestCase):
    def test_runtime_code_contains_no_process_memory_or_injection_apis(self):
        violations = []
        runtime_roots = (APP, TOOLS, GITHUB)
        source_files = [path for root in runtime_roots if root.exists()
                        for path in root.rglob("*") if path.is_file() and path.suffix.lower() in SOURCE_SUFFIXES]
        source_files.extend(path for path in ROOT.iterdir()
                            if path.is_file() and path.suffix.lower() in SOURCE_SUFFIXES)
        for path in source_files:
            source = path.read_text(encoding="utf-8", errors="replace")
            for pattern, label in ((FORBIDDEN_APIS, "process API"), (FORBIDDEN_MODULES, "memory/injection module")):
                for match in pattern.finditer(source):
                    line = source.count("\n", 0, match.start()) + 1
                    violations.append(f"{path.relative_to(ROOT)}:{line}: {label} {match.group(0)}")
        self.assertEqual(violations, [], "Forbidden game-process access found:\n" + "\n".join(violations))

    def test_dependency_manifests_do_not_include_memory_or_injection_libraries(self):
        manifests = list(ROOT.glob("requirements*.txt"))
        manifests += [ROOT / name for name in ("pyproject.toml", "Pipfile", "poetry.lock")
                      if (ROOT / name).is_file()]
        violations = []
        for path in manifests:
            source = path.read_text(encoding="utf-8", errors="replace")
            for match in FORBIDDEN_MODULES.finditer(source):
                line = source.count("\n", 0, match.start()) + 1
                violations.append(f"{path.name}:{line}: prohibited dependency {match.group(0)}")
        self.assertEqual(violations, [], "Prohibited memory/injection dependency found:\n" + "\n".join(violations))

    def test_gsi_receiver_is_bound_to_loopback_only(self):
        source = (APP / "gsi.py").read_text(encoding="utf-8")
        self.assertIn('HOST = "127.0.0.1"', source)
        self.assertIn('_LoopbackHTTPServer((HOST, self.port)', source)

    def test_voice_process_detection_uses_snapshot_enumeration_not_process_handles(self):
        source = (APP / "voice" / "capture.py").read_text(encoding="utf-8")
        self.assertIn("CreateToolhelp32Snapshot", source)
        self.assertNotIn("OpenProcess", source)
        self.assertNotIn("GetExitCodeProcess", source)

    def test_gsi_configuration_requests_expected_data_sections(self):
        source = (APP / "dota.py").read_text(encoding="utf-8")
        for section in ("provider", "map", "player", "hero", "events"):
            self.assertIn(f'"{section}"', source)
        self.assertIn('"uri"        "http://127.0.0.1:', source)


if __name__ == "__main__":
    unittest.main()
