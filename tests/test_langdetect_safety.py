"""Safety of the local language detectors: hangs, crashes, isolation, no network/process side effects."""
import ast
import http.client
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # noqa: E402  (installs the platform stubs)

from app.gsi import GSIServer  # noqa: E402
from app.langdetect import LocalLanguageFilter, Prediction, create_detector, decide  # noqa: E402
from app.langdetect.base import LanguageDetector  # noqa: E402
from app.langdetect.guard import DetectorTimeout, GuardedDetector  # noqa: E402
from app.langdetect.rules import MAX_CHARS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "assets" / "lid.176.ftz"
HAVE_FASTTEXT = importlib.util.find_spec("fasttext") is not None and MODEL.is_file()
HAVE_CLD3 = importlib.util.find_spec("gcld3") is not None
TEXT = "we need to push before they get rosh"


class Controllable(LanguageDetector):
    key, name = "fasttext", "controllable"

    def __init__(self):
        self.release = threading.Event()
        self.hang = False
        self.calls = 0
        self.pids = []
        self.threads = []
        self.raises = None

    def predict(self, text):
        self.calls += 1
        self.pids.append(os.getpid())
        self.threads.append(threading.current_thread().name)
        if self.raises:
            raise self.raises
        if self.hang:
            self.release.wait(10)
        return Prediction("en", 0.99)


def wait_until(predicate, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        time.sleep(0.01)
    return predicate()


class GuardedDetectorTests(unittest.TestCase):
    def setUp(self):
        self.inner = Controllable()
        self.guard = GuardedDetector(self.inner, timeout=0.15)
        self.addCleanup(self.inner.release.set)
        self.addCleanup(self.guard.close)

    def test_normal_calls_pass_through(self):
        self.assertEqual(self.guard.predict(TEXT), Prediction("en", 0.99))
        self.assertFalse(self.guard.stuck)

    def test_python_exceptions_reach_the_caller_and_do_not_kill_the_worker(self):
        self.inner.raises = RuntimeError("model exploded")
        with self.assertRaises(RuntimeError):
            self.guard.predict(TEXT)
        self.inner.raises = None
        self.assertEqual(self.guard.predict(TEXT).lang, "en")

    def test_a_hung_call_times_out_quickly_and_later_calls_fail_instantly(self):
        self.inner.hang = True
        started = time.monotonic()
        with self.assertRaises(DetectorTimeout):
            self.guard.predict(TEXT)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertTrue(self.guard.stuck)
        started = time.monotonic()
        for _ in range(50):
            with self.assertRaises(DetectorTimeout):
                self.guard.predict(TEXT)
        self.assertLess(time.monotonic() - started, 0.1)             # no waiting while stuck
        self.assertEqual(self.inner.calls, 1)                         # and nothing queued behind the hung call
        self.assertEqual(self.guard.timeouts, 1)

    def test_detection_resumes_by_itself_when_the_stuck_call_finally_returns(self):
        self.inner.hang = True
        with self.assertRaises(DetectorTimeout):
            self.guard.predict(TEXT)
        self.inner.hang = False
        self.inner.release.set()
        self.assertTrue(wait_until(lambda: not self.guard.stuck))
        self.assertEqual(self.guard.predict(TEXT).lang, "en")

    def test_many_threads_calling_at_once_get_answers_without_deadlock(self):
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.guard.predict(TEXT))) for _ in range(20)]
        [t.start() for t in threads]
        [t.join(5) for t in threads]
        self.assertEqual(len(results), 20)

    def test_the_detector_runs_in_this_process_on_a_helper_thread(self):
        """There is no child process: a native fault would take the whole app with it (see SAFETY_AUDIT.md)."""
        self.guard.predict(TEXT)
        self.assertEqual(set(self.inner.pids), {os.getpid()})
        self.assertEqual(set(self.inner.threads), {"dct-langdetect-worker"})
        self.assertNotEqual(self.inner.threads[0], threading.current_thread().name)


class FilterWithAHungDetectorTests(unittest.TestCase):
    def make(self, inner):
        cfg = {"skip_local_detection": True, "local_detector": "fasttext"}
        flt = LocalLanguageFilter(lambda: cfg, Path("model"), factory=lambda key, path: inner, timeout=0.1)
        flt.prepare(background=False)
        self.addCleanup(inner.release.set)
        return flt, cfg

    def test_a_hung_detector_means_translate_not_wait_and_the_status_says_so(self):
        inner = Controllable()
        flt, _cfg = self.make(inner)
        self.assertTrue(flt.decide(TEXT, "en").skip)                  # healthy first
        inner.hang = True
        started = time.monotonic()
        decision = flt.decide(TEXT, "en")
        self.assertEqual((decision.skip, decision.reason), (False, "timeout"))
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(flt.decide(TEXT, "en").reason, "timeout")    # instantly, still failing open
        key, state, error = flt.status
        self.assertEqual((key, state), ("fasttext", "unavailable"))
        self.assertIn("stopped responding", error)

    def test_status_recovers_when_the_call_returns(self):
        inner = Controllable()
        flt, _cfg = self.make(inner)
        inner.hang = True
        flt.decide(TEXT, "en")
        inner.hang = False
        inner.release.set()
        self.assertTrue(wait_until(lambda: flt.status[1] == "ready"))
        self.assertTrue(flt.decide(TEXT, "en").skip)

    def test_switching_the_detector_replaces_a_stuck_one_with_a_fresh_instance(self):
        stuck, fresh = Controllable(), Controllable()
        stuck.hang = True
        made = [stuck, fresh]
        cfg = {"skip_local_detection": True, "local_detector": "fasttext"}
        flt = LocalLanguageFilter(lambda: cfg, Path("model"), factory=lambda k, p: made.pop(0), timeout=0.1)
        self.addCleanup(stuck.release.set)
        flt.prepare(background=False)
        self.assertEqual(flt.decide(TEXT, "en").reason, "timeout")
        cfg["local_detector"] = "cld3"                                 # user picks the other detector
        flt.prepare(background=False)
        self.assertTrue(flt.decide(TEXT, "en").skip)                   # a new worker, not the stuck one

    def test_replaced_detectors_stop_their_helper_threads(self):
        count = lambda: sum(t.name == "dct-langdetect-worker" for t in threading.enumerate())  # noqa: E731
        baseline = count()                                  # other tests may have left their own idle workers
        inner = Controllable()
        flt, cfg = self.make(inner)
        flt.decide(TEXT, "en")
        self.assertEqual(count(), baseline + 1)
        cfg["skip_local_detection"] = False
        flt.prepare(background=False)
        self.assertTrue(wait_until(lambda: count() == baseline), "the old helper thread kept running")


class InputLimitTests(unittest.TestCase):
    def test_overlong_text_is_never_given_to_a_native_library(self):
        inner = Controllable()
        decision = decide("word " * (MAX_CHARS // 4), "en", inner)
        self.assertEqual((decision.skip, decision.reason), (False, "too-long"))
        self.assertEqual(inner.calls, 0)

    def test_text_at_the_limit_is_still_judged(self):
        text = ("push mid now " * 100)[:MAX_CHARS]
        self.assertEqual(decide(text, "en", Controllable()).reason, "target-language")


class RealGsiRequestTests(unittest.TestCase):
    """The scenario that motivated the guard: a hung detector must not stall Dota's chat feed."""

    def test_a_hung_detector_cannot_block_gsi_requests(self):
        inner = Controllable()
        inner.hang = True
        engine = bare_engine({"ignore_messages": [], "incoming_target_lang": "en", "skip_local_detection": True,
                              "local_detector": "fasttext"})
        engine.langdetect = LocalLanguageFilter(lambda: engine.cfg, Path("model"), factory=lambda k, p: inner,
                                                timeout=0.1)
        engine.langdetect.prepare(background=False)
        server = GSIServer(0, engine.on_message)
        server.start()
        self.addCleanup(server.stop)
        self.addCleanup(inner.release.set)

        def post(events):
            connection = http.client.HTTPConnection("127.0.0.1", server.bound_port, timeout=3)
            started = time.monotonic()
            try:
                body = json.dumps({"provider": {"name": "Dota 2"}, "map": {"matchid": "1"}, "events": events})
                connection.request("POST", "/", body=body, headers={"Content-Type": "application/json"})
                response = connection.getresponse()
                response.read()
                return response.status, time.monotonic() - started
            finally:
                connection.close()

        chat = lambda n, text: {"event_type": "chat_message", "game_time": 10 + n, "player_id": 1,  # noqa: E731
                                "channel_type": 11, "message": text}
        self.assertEqual(post([])[0], 200)
        for n in range(1, 6):
            status, seconds = post([chat(n, f"another perfectly normal english sentence number {n}")])
            self.assertEqual(status, 200)
            self.assertLess(seconds, 1.5, f"request {n} was held up by the detector")
        self.assertEqual(inner.calls, 1)                    # only the first line ever reached the hung detector
        self.assertEqual(engine._incoming_order.issue.call_count, 5)   # and all five lines were still translated


class ContainmentTests(unittest.TestCase):
    def test_the_detector_package_cannot_talk_to_the_network_or_start_processes(self):
        banned = {"socket", "subprocess", "multiprocessing", "http", "urllib", "requests", "ssl", "ftplib", "smtplib",
                  "ctypes", "winreg", "os.system", "pickle", "marshal"}
        for path in sorted((ROOT / "app" / "langdetect").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                for module in modules:
                    self.assertNotIn(module.split(".")[0], banned, f"{path.name} imports {module}")
                if isinstance(node, ast.Call) and ast.unparse(node.func) in ("os.system", "os.startfile", "os.spawnv"):
                    self.fail(f"{path.name} starts a process")

    @unittest.skipUnless(HAVE_FASTTEXT, "needs fasttext-predict")
    def test_real_detection_starts_no_process_and_opens_no_network_connection(self):
        def forbidden(*args, **kwargs):
            raise AssertionError("the detectors must not do this")

        detector = create_detector("fasttext", MODEL)
        guards = [GuardedDetector(detector)]
        if HAVE_CLD3:
            guards.append(GuardedDetector(create_detector("cld3", MODEL)))
        with mock.patch("subprocess.Popen", forbidden), mock.patch("os.system", forbidden), \
                mock.patch("socket.socket.connect", forbidden), mock.patch("socket.create_connection", forbidden), \
                mock.patch("socket.getaddrinfo", forbidden):
            for guard in guards:
                for text in (TEXT, "идем на рошана прямо сейчас", "vamos a pushear la torre ahora"):
                    decide(text, "en", guard)
        for guard in guards:
            guard.close()


@unittest.skipUnless(HAVE_FASTTEXT, "needs fasttext-predict and the model")
class RealDetectorRobustnessTests(unittest.TestCase):
    HOSTILE = ["", " ", "\n", "\0" * 50, "\ud800", "\udfff text here to detect", "a" * 5000, "\u202e" * 400,
               "👨‍👩‍👧‍👦" * 300, "𝕏" * 500, "ы" * 100 + "x" * 100, "\n".join(["push mid now"] * 200),
               "\x00\x01\x02 text \x7f\x80\x9f", "﷽" * 100, "a b " * 2000]

    def test_hostile_inputs_never_raise_out_of_decide(self):
        for key in ("fasttext", "cld3"):
            if key == "cld3" and not HAVE_CLD3:
                continue
            detector = create_detector(key, MODEL)
            for text in self.HOSTILE:
                for target in ("en", "ru", "es", "zh-CN", "sr", "ja"):
                    decision = decide(text, target, detector)           # must return, never raise
                    self.assertIn(decision.skip, (True, False))

    def test_lone_surrogates_are_reported_as_a_python_error_and_translated(self):
        detector = create_detector("fasttext", MODEL)
        self.assertEqual(decide("push mid now \ud800 please", "en", detector).skip, False)

    def test_fuzzing_in_a_child_process_does_not_crash_the_native_code(self):
        """A crash would kill the *child* here (exit code != 0), which is exactly what this test detects."""
        script = (
            "import sys, random, json\n"
            "sys.path.insert(0, r'%s')\n"
            "from pathlib import Path\n"
            "from app.langdetect import create_detector\n"
            "rnd = random.Random(7)\n"
            "alphabets = ['abcdefghij klmnop', 'абвгд еёжз ийкл', '你好我们去中路', 'αβγδ εζηθ', '\\0\\n\\t \\u202e', '😀👍🏽 gg wp']\n"
            "keys = ['fasttext'] + (['cld3'] if %r else [])\n"
            "for key in keys:\n"
            "    det = create_detector(key, Path(r'%s'))\n"
            "    for _ in range(1500):\n"
            "        a = rnd.choice(alphabets)\n"
            "        s = ''.join(rnd.choice(a) for _ in range(rnd.randint(0, 400)))\n"
            "        try:\n"
            "            det.predict(s)\n"
            "        except Exception:\n"
            "            pass\n"
            "print('survived')\n" % (str(ROOT), HAVE_CLD3, str(MODEL)))
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-500:])
        self.assertIn("survived", result.stdout)


class HostProcessDiesOnNativeFaultTests(unittest.TestCase):
    """Documents the one thing this design does NOT contain: a native crash inside the detector library."""

    @staticmethod
    def run_with_fault(fault: str):
        """Run a detector whose ``predict`` executes ``fault`` inside a child process that hosts the whole filter."""
        script = (
            "import sys, ctypes, faulthandler\n"
            "sys.path.insert(0, r'%s')\n"
            "from pathlib import Path\n"
            "from app.langdetect import LocalLanguageFilter\n"
            "from app.langdetect.base import LanguageDetector\n"
            "class Crashing(LanguageDetector):\n"
            "    key = 'fasttext'; name = 'crashing'\n"
            "    def predict(self, text):\n"
            "        %s\n"
            "cfg = {'skip_local_detection': True, 'local_detector': 'fasttext'}\n"
            "flt = LocalLanguageFilter(lambda: cfg, Path('m'), factory=lambda k, p: Crashing(), timeout=2)\n"
            "flt.prepare(background=False)\n"
            "flt.decide('we need to push before they get rosh', 'en')\n"
            "print('survived')\n" % (str(ROOT), fault))
        return subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)

    def test_an_in_process_native_fault_takes_the_host_process_down(self):
        # faulthandler._sigsegv() is a genuine fatal fault on every platform (exit code -11 on Linux, a
        # non-zero crash code on Windows). ctypes.string_at(0) is NOT: on Windows ctypes turns the access
        # violation into an OSError (see the next test), which is why it is not used here.
        result = self.run_with_fault("faulthandler._sigsegv()")
        self.assertNotEqual(result.returncode, 0)              # the whole host died
        self.assertNotIn("survived", result.stdout)

    @unittest.skipUnless(sys.platform == "win32", "ctypes only converts access violations into OSError on Windows")
    def test_on_windows_a_ctypes_access_violation_is_an_ordinary_detector_error(self):
        # Windows CI finding (2026-12-03): the guard contains this like any other detector exception, so the
        # line is translated normally and the host process keeps running.
        result = self.run_with_fault("ctypes.string_at(0)")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("survived", result.stdout)


if __name__ == "__main__":
    unittest.main()
