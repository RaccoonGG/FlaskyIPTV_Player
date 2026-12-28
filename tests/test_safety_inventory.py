"""Locks the 'everything stays inside our exe' guarantees: which code may start/open processes, which hosts the app
may contact, which modules may open sockets, and the exact footprint inside Dota's folder.

If one of these fails, a change added a capability. Review it (docs/SECURITY_BOUNDARIES.md, SAFETY_AUDIT.md), then
update the reviewed list below - do not just edit the test to make it pass.
"""
import ast
import re
import tempfile
import unittest
from pathlib import Path

from app import dota

ROOT = Path(__file__).resolve().parents[1]

# (file, call): the only places that start or open anything outside the process. All are user-initiated or the updater.
REVIEWED_PROCESS_SITES = {
    ("app/ai/oauth.py", "webbrowser.open"),        # opens the provider's login page in the default browser
    ("app/program.py", "webbrowser.open"),         # "get a key" / release page links the user clicks
    ("app/program.py", "os.startfile"),            # "open data folder" buttons (Explorer, fixed folders only)
    ("app/webwindow.py", "webbrowser.open"),       # WebView2 missing: Microsoft's download page, only after "Yes"
    ("app/updater.py", "subprocess.Popen"),        # relaunches the NEW version of this same exe after an update
    ("tools/build_voice_engine.py", "subprocess.check_call"),   # build tooling, not shipped
    ("tools/preinstall_voice.py", "subprocess.check_call"),     # developer tool, not shipped
}
# Hosts that appear in the code: translation providers, key/login pages, GitHub releases, voice-model download,
# (1.2.19, app/heroart.py only) Valve's public web image server for hero pictures, and (2.0.0, app/webwindow.py only)
# Microsoft's WebView2 download page, opened in the browser when the user asks for it; the app never requests it.
REVIEWED_HOSTS = {
    "aistudio.google.com", "api.deepseek.com", "api.github.com", "api.groq.com", "api.mistral.ai",
    "api.mymemory.translated.net", "api.openai.com", "api.x.ai", "auth.openai.com", "cdn.cloudflare.steamstatic.com",
    "chatgpt.com", "clients5.google.com", "console.anthropic.com", "console.groq.com", "console.mistral.ai", "console.x.ai",
    "developer.microsoft.com",
    "generativelanguage.googleapis.com", "github.com", "huggingface.co", "openrouter.ai", "platform.deepseek.com",
    "platform.openai.com", "pypi.org", "translate.googleapis.com",
}
# Modules allowed to import socket / run an HTTP server (both bind 127.0.0.1 only).
SOCKET_MODULES = {"app/gsi.py"}
SERVER_MODULES = {"app/gsi.py", "app/ai/oauth.py"}
APP_FILES = [p for p in sorted((ROOT / "app").rglob("*.py")) if p.name != "_stdlib_refs.py"]


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


class ProcessAndNetworkInventoryTests(unittest.TestCase):
    def test_only_reviewed_places_start_or_open_processes(self):
        pattern = re.compile(r"(subprocess\.\w+|os\.system|os\.startfile|os\.spawn\w*|os\.exec\w*|webbrowser\.open\w*|"
                             r"multiprocessing\.\w+|Popen)$")
        found = set()
        for path in APP_FILES + sorted((ROOT / "tools").glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                if isinstance(node, ast.Call) and pattern.search(ast.unparse(node.func)):
                    found.add((rel(path), ast.unparse(node.func)))
        self.assertEqual(sorted(found - REVIEWED_PROCESS_SITES), [], "new process/launch capability")
        self.assertEqual(sorted(REVIEWED_PROCESS_SITES - found), [], "stale entry: remove it from the reviewed list")

    def test_only_reviewed_hosts_are_referenced(self):
        hosts = set()
        for path in APP_FILES:
            for match in re.finditer(r"https?://([A-Za-z0-9._\-]+)", path.read_text(encoding="utf-8-sig")):
                host = match.group(1)
                if host not in ("127.0.0.1", "localhost"):
                    hosts.add(host)
        self.assertEqual(sorted(hosts - REVIEWED_HOSTS), [], "new network host")

    def test_the_new_components_never_reference_a_host_or_a_process_api(self):
        for name in ("langdetect", "tray.py", "single_instance.py"):
            target = ROOT / "app" / name
            files = sorted(target.glob("*.py")) if target.is_dir() else [target]
            for path in files:
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1|localhost|fasttext\.cc|creativecommons)", rel(path))
                imported = set()
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node, ast.Import):
                        imported |= {a.name.split(".")[0] for a in node.names}
                    elif isinstance(node, ast.ImportFrom):
                        imported.add((node.module or "").split(".")[0])
                banned = {"subprocess", "multiprocessing", "socket", "urllib", "requests", "http", "ssl", "webbrowser"}
                self.assertEqual(imported & banned, set(), rel(path))
                self.assertNotIn("os.system", text, rel(path))

    def test_only_the_gsi_module_opens_sockets_and_servers_listen_on_loopback_only(self):
        socket_users, server_users = set(), set()
        for path in APP_FILES:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                modules = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                          [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                if any(m.split(".")[0] == "socket" for m in modules):
                    socket_users.add(rel(path))
                if any(m.startswith("http.server") for m in modules):
                    server_users.add(rel(path))
        self.assertEqual(socket_users, SOCKET_MODULES)
        self.assertEqual(server_users, SERVER_MODULES)
        self.assertIn('HOST = "127.0.0.1"', (ROOT / "app" / "gsi.py").read_text(encoding="utf-8"))
        oauth = (ROOT / "app" / "ai" / "oauth.py").read_text(encoding="utf-8")
        self.assertIn('"127.0.0.1"', oauth)
        self.assertNotIn('"0.0.0.0"', oauth + (ROOT / "app" / "gsi.py").read_text(encoding="utf-8"))

    def test_every_input_to_translation_comes_from_gsi_the_compose_box_or_optional_voice(self):
        core = (ROOT / "app" / "core.py").read_text(encoding="utf-8")
        self.assertIn("GSIServer(int(cfg[\"gsi_port\"]), self.on_message", core)           # incoming chat: GSI only
        self.assertEqual(core.count("self.on_voice_text"), 1)                                # optional voice (off by default)
        callers = [rel(p) for p in APP_FILES if re.search(r"\.on_message\(", p.read_text(encoding="utf-8-sig"))
                   and p.name not in ("core.py",)]
        self.assertEqual(callers, ["app/gsi.py"])                                            # only the GSI receiver feeds it


class DotaFolderFootprintTests(unittest.TestCase):
    def test_install_writes_exactly_one_file_and_uninstall_removes_only_it(self):
        with tempfile.TemporaryDirectory() as folder:
            dota_dir = Path(folder) / "dota"
            gsi = dota_dir / "cfg" / "gamestate_integration"
            gsi.mkdir(parents=True)
            other_tool = gsi / "gamestate_integration_other_tool.cfg"
            other_tool.write_text("someone else's file", encoding="utf-8")
            unrelated = dota_dir / "cfg" / "autoexec.cfg"
            unrelated.write_text("bind x y", encoding="utf-8")
            before = {p.relative_to(dota_dir).as_posix() for p in dota_dir.rglob("*") if p.is_file()}

            dota.install(dota_dir, 53123, "t0ken_ABCDEFGHIJKLMNOPQRSTUVWX-1234")
            after = {p.relative_to(dota_dir).as_posix() for p in dota_dir.rglob("*") if p.is_file()}
            self.assertEqual(after - before, {"cfg/gamestate_integration/gamestate_integration_dota_chat_translator.cfg"})
            self.assertEqual(before - after, set())
            self.assertEqual(other_tool.read_text(encoding="utf-8"), "someone else's file")
            self.assertEqual(unrelated.read_text(encoding="utf-8"), "bind x y")

            self.assertTrue(dota.uninstall(dota_dir))
            self.assertEqual({p.relative_to(dota_dir).as_posix() for p in dota_dir.rglob("*") if p.is_file()}, before)

    def test_only_this_apps_own_earlier_cfg_name_is_ever_deleted(self):
        self.assertEqual(dota.LEGACY_NAMES, ["gamestate_integration_free_translator.cfg"])
        with tempfile.TemporaryDirectory() as folder:
            dota_dir = Path(folder)
            gsi = dota_dir / "cfg" / "gamestate_integration"
            gsi.mkdir(parents=True)
            legacy = gsi / dota.LEGACY_NAMES[0]
            legacy.write_text("old", encoding="utf-8")
            keep = gsi / "gamestate_integration_obs_overlay.cfg"
            keep.write_text("keep", encoding="utf-8")
            dota.install(dota_dir, 53123)
            self.assertFalse(legacy.exists())
            self.assertTrue(keep.exists())

    def test_the_cfg_asks_dota_for_nothing_but_local_game_state_sent_to_loopback(self):
        text = dota.cfg_content(53123, "t0ken_ABCDEFGHIJKLMNOPQRSTUVWX-1234")
        self.assertIn('"uri"        "http://127.0.0.1:53123/"', text)
        self.assertEqual(set(re.findall(r'^\s{8}"(\w+)"\s+"1"', text, flags=re.M)),
                         {"provider", "map", "player", "hero", "events"})
        self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1)")


if __name__ == "__main__":
    unittest.main()
