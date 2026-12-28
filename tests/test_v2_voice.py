"""2.0.0: the voice card of the window page. The 1.x window's voice tests went away with that window; the behaviour they
pinned is pinned here against its replacement: ``VoiceJobs`` (install / uninstall), ``EngineBackend._voice`` (what the
card shows), ``_voice_gate`` (switches that need a download first) and the page's buttons."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engine_phase_a  # noqa: F401,E402  (installs the platform stubs the app modules need)
from test_v1_2_27 import NODE, FakeEngine, make_api, node_eval  # noqa: E402

from app import voicejobs  # noqa: E402
from app.i18n import STRINGS  # noqa: E402
from app.voice import engine as veng  # noqa: E402

COMPS = ("engine", "cuda", "turbo", "small")


def tr_en(key, **kw):
    return STRINGS["en"][key].format(**kw) if kw else STRINGS["en"][key]


class Veng:
    """The parts of app.voice.engine that VoiceJobs uses."""

    MODELS = veng.MODELS
    Cancelled = veng.Cancelled

    def __init__(self, nvidia=True, ready=("engine", "cuda", "turbo", "small")):
        self.nvidia, self.ready, self.calls, self.fail, self.left = nvidia, set(ready), [], {}, []
        self.steps = [("model", [veng.Item("small/model.bin", "u", Path("p"), 484_000_000)])]
        self.during_install = None

    def nvidia_available(self):
        return self.nvidia

    def device_for(self, key, use_gpu=True):
        return "cuda" if use_gpu and self.nvidia else "cpu"

    def component_info(self, c):
        return veng.ComponentInfo(c, c in self.ready, 1620 if c == "turbo" else 10, available=c != "cuda" or self.nvidia)

    def _maybe(self, name):
        if name in self.fail:
            raise self.fail[name]

    def plan(self, key, use_gpu):
        self.calls.append(("plan", key, use_gpu))
        self._maybe("plan")
        return self.steps

    def plan_component(self, component):
        self.calls.append(("plan_component", component))
        self._maybe("plan")
        return self.steps

    def install(self, key, progress, cancel, use_gpu=True, steps=None):
        self.calls.append(("install", key, use_gpu))
        if self.during_install:
            self.during_install(progress, cancel)
        if cancel.is_set():
            raise veng.Cancelled()
        self._maybe("install")

    def remove_component(self, component):
        self.calls.append(("remove", component))
        self._maybe("remove")
        return veng.RemoveResult(component, 10, self.left)


class Engine:
    def __init__(self, **cfg):
        self.cfg = {"voice_model": "small", "voice_use_gpu": False, "voice_enabled": False, **cfg}
        self.order = []

    def set(self, key, value):
        self.order.append(("set", key, value))
        self.cfg[key] = value

    def sync_voice(self):
        self.order.append(("sync",))

    def wait_voice_idle(self, timeout=None):
        self.order.append(("idle",))
        return True


def jobs(engine=None, v=None):
    """VoiceJobs whose worker threads only run when the test calls ``run()``."""
    engine, v, queued = engine or Engine(), v or Veng(), []
    j = voicejobs.VoiceJobs(engine, v, tr_en, spawn=lambda fn, name: queued.append(fn))

    def run():
        while queued:
            queued.pop(0)()
    return j, engine, v, run


class InstallTests(unittest.TestCase):
    def test_one_component_plans_only_that_component_and_all_plans_for_the_selected_options(self):
        j, _e, v, run = jobs()
        self.assertTrue(j.install("turbo"))
        run()
        self.assertEqual(v.calls, [("plan_component", "turbo")])
        j.confirm(False)
        v.calls.clear()
        j.install(None)
        run()
        self.assertEqual(v.calls, [("plan", "small", False)])

    def test_an_unknown_component_is_refused(self):
        j, _e, v, _run = jobs()
        with self.assertRaises(ValueError):
            j.install("C:/x")
        with self.assertRaises(ValueError):
            j.uninstall("C:/x")
        self.assertEqual(v.calls, [])

    def test_nothing_is_downloaded_before_the_yes_and_the_question_names_part_and_size(self):
        j, _e, v, run = jobs()
        j.install("small")
        run()
        self.assertEqual(j.state()["phase"], "confirm")
        self.assertIn("Install Small model?", j.state()["text"])
        self.assertIn("0.48 GB", j.state()["text"])
        self.assertFalse([c for c in v.calls if c[0] == "install"])
        self.assertIn("included in the EXE", j._component_summary("engine", [("engine", [])]))

    def test_a_model_installs_under_its_own_key_and_other_parts_under_the_selected_one(self):
        for component, key in (("turbo", "turbo"), (None, "small"), ("engine", "small"), ("cuda", "small")):
            j, _e, v, run = jobs()
            j.install(component)
            run()
            self.assertTrue(j.confirm(True))
            run()
            self.assertEqual([c for c in v.calls if c[0] == "install"], [("install", key, False)], component)

    def test_one_part_does_not_switch_voice_on_but_everything_needed_does(self):
        for component, expected in (("small", [("sync",)]), (None, [("set", "voice_enabled", True)])):
            j, e, _v, run = jobs()
            j.install(component)
            run()
            j.confirm(True)
            run()
            self.assertEqual(e.order, expected, component)
            self.assertEqual(j.state()["phase"], "idle")

    def test_the_waiting_setting_is_applied_only_when_the_install_succeeded(self):
        j, e, _v, run = jobs()
        j.install("cuda", then=("voice_use_gpu", True))
        run()
        j.confirm(True)
        run()
        self.assertEqual(e.order, [("set", "voice_use_gpu", True), ("sync",)])
        for case in ("error", "cancel", "declined", "nothing to do"):
            j, e, v, run = jobs()
            if case == "error":
                v.fail["install"] = OSError("disk full")
            if case == "cancel":
                v.during_install = lambda progress, cancel: cancel.set()
            if case == "nothing to do":
                v.steps = []
            j.install("cuda", then=("voice_use_gpu", True))
            run()
            if case != "nothing to do":
                j.confirm(case != "declined")
                run()
            self.assertEqual(e.order, [], case)
            self.assertEqual(j.state()["phase"], "idle", case)

    def test_cancel_before_the_question_drops_the_plan_and_with_nothing_running_is_harmless(self):
        j, _e, v, run = jobs()
        self.assertFalse(j.cancel())
        j.install("small")
        self.assertTrue(j.cancel())
        run()                                             # the preflight thread finishes afterwards
        self.assertEqual(j.state()["phase"], "idle")
        self.assertEqual(j.state()["text"], "")
        self.assertFalse([c for c in v.calls if c[0] == "install"])

    def test_progress_and_cancel_button_while_downloading(self):
        j, _e, v, run = jobs()
        seen = []

        def during(progress, _cancel):
            progress("model", 250_000_000, 500_000_000)
            seen.append(j.state())
        v.during_install = during
        j.install("small")
        run()
        self.assertFalse(j.state()["cancellable"])        # the question is answered, not cancelled
        j.confirm(True)
        run()
        self.assertEqual(seen[0]["phase"], "downloading")
        self.assertEqual(seen[0]["progress"], 0.5)
        self.assertTrue(seen[0]["cancellable"])
        self.assertIn("50%", seen[0]["text"])

    def test_nothing_else_starts_while_a_job_runs(self):
        j, _e, v, run = jobs()
        j.install("small")
        self.assertTrue(j.busy())
        self.assertFalse(j.install("turbo"))
        self.assertFalse(j.uninstall("turbo"))
        run()
        self.assertEqual(v.calls, [("plan_component", "small")])

    def test_a_preflight_or_download_failure_is_reported_and_frees_the_card(self):
        for step in ("plan", "install"):
            j, _e, v, run = jobs()
            v.fail[step] = OSError("offline")
            j.install("small")
            run()
            if step == "install":
                j.confirm(True)
                run()
            self.assertEqual(j.state()["phase"], "idle", step)
            self.assertIn("offline", j.state()["error"], step)
            self.assertFalse(j.busy())

    def test_an_answer_with_no_question_open_does_nothing(self):
        j, e, v, run = jobs()
        self.assertFalse(j.confirm(True))
        run()
        self.assertEqual((e.order, v.calls), ([], []))


class UninstallTests(unittest.TestCase):
    def test_the_question_names_the_size_and_no_is_no(self):
        j, e, v, run = jobs()
        j.uninstall("turbo")
        self.assertEqual(j.state()["text"], "Uninstall Turbo model and free 1.62 GB?")
        self.assertEqual(j.state()["kind"], "remove")
        j.confirm(False)
        run()
        self.assertEqual((e.order, v.calls), ([], []))

    def test_removing_what_the_running_voice_uses_turns_voice_off_and_waits_first(self):
        for component in ("engine", "small"):
            e = Engine(voice_enabled=True)
            order = e.order
            v = Veng()
            v.remove_component = lambda c, o=order: o.append(("remove", c)) or veng.RemoveResult(c, 1, [])
            j, e, v, run = jobs(e, v)
            j.uninstall(component)
            self.assertIn("Voice translation will be turned off first.", j.state()["text"])
            j.confirm(True)
            run()
            self.assertEqual(order, [("set", "voice_enabled", False), ("idle",), ("remove", component)])

    def test_removing_something_voice_does_not_need_leaves_voice_running(self):
        for component in ("turbo", "cuda"):               # not the selected model / the CPU is used
            j, e, v, run = jobs(Engine(voice_enabled=True))
            j.uninstall(component)
            self.assertNotIn("turned off", j.state()["text"])
            j.confirm(True)
            run()
            self.assertEqual(e.order, [("idle",)])
            self.assertIn(("remove", component), v.calls)

    def test_which_parts_the_selected_options_use(self):
        j = jobs(Engine(voice_model="turbo", voice_use_gpu=True))[0]
        self.assertEqual({c: j.component_in_use(c) for c in COMPS}, {"engine": True, "cuda": True, "turbo": True, "small": False})
        j = jobs(Engine(voice_model="small", voice_use_gpu=True), Veng(nvidia=False))[0]
        self.assertEqual({c: j.component_in_use(c) for c in COMPS}, {"engine": True, "cuda": False, "turbo": False, "small": True})

    def test_files_still_in_use_are_explained_and_a_clean_removal_says_nothing(self):
        for left, notice in (([Path("a.stale"), Path("b.stale")], True), ([], False)):
            j, _e, v, run = jobs()
            v.left = left
            j.uninstall("engine")
            j.confirm(True)
            run()
            self.assertEqual(j.state()["phase"], "idle")
            if notice:
                self.assertIn("Whisper engine was removed. 2 file(s) are still in use", j.state()["notice"])
                self.assertIn("you can reinstall it right away", j.state()["notice"])
            else:
                self.assertEqual(j.state()["notice"], "")

    def test_a_removal_failure_is_reported_and_frees_the_card(self):
        j, _e, v, run = jobs()
        v.fail["remove"] = OSError("disk error")
        j.uninstall("small")
        j.confirm(True)
        run()
        self.assertIn("disk error", j.state()["error"])
        self.assertEqual(j.state()["phase"], "idle")


# --------------------------------------------------------------------------- what the card shows, and the switches
class CardEngine(FakeEngine):
    def __init__(self):
        super().__init__()
        self.cfg.update({"voice_model": "small", "voice_use_gpu": False, "voice_enabled": False})
        self.voice_status, self.voice_last, self.error, self.info = "stopped", None, "", ("small", "cpu")

    def voice_error(self):
        return self.error

    def voice_info(self):
        return self.info


class CardTests(unittest.TestCase):
    def card(self, v=None, missing=(), lang="en", **cfg):
        v = v or Veng()
        for name, value in (("component_info", v.component_info), ("nvidia_available", v.nvidia_available),
                            ("device_for", v.device_for), ("component_ready", lambda c: c in v.ready),
                            ("missing_components", lambda key, gpu=True: list(missing))):
            patcher = mock.patch.object(veng, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        _e, backend, api = make_api(spawn=lambda fn, name: None)
        engine = backend.engine = CardEngine()
        engine.cfg.update(cfg)
        engine.cfg["ui_lang"] = lang
        backend._jobs = voicejobs.VoiceJobs(engine, v, lambda key, **kw: backend._tr(key, **kw), spawn=lambda fn, name: None)
        return engine, backend, api

    def test_each_part_shows_its_state(self):
        _e, backend, _api = self.card(Veng(ready=("engine", "turbo")))
        rows = {c["id"]: c for c in backend._voice()["components"]}
        self.assertEqual(rows["engine"]["text"], "Required · Installed · 10 MB")
        self.assertEqual(rows["turbo"]["text"], "Required (at least one model) · Installed · 1.62 GB")
        self.assertEqual(rows["cuda"]["text"], "Optional · only for GPU acceleration · Not installed · only needed for GPU acceleration")
        self.assertEqual(rows["small"]["text"], "Required (at least one model) · Not installed · downloaded from Hugging Face")
        self.assertEqual({c: r["ready"] for c, r in rows.items()}, {"engine": True, "turbo": True, "cuda": False, "small": False})
        self.assertTrue(all(r["available"] for r in rows.values()))

    def test_the_engine_part_says_it_comes_with_the_exe(self):
        _e, backend, _api = self.card(Veng(ready=()))
        rows = {c["id"]: c for c in backend._voice()["components"]}
        self.assertEqual(rows["engine"]["text"], "Required · Not installed · included in the EXE, copied locally")

    def test_without_an_nvidia_driver_the_libraries_cannot_be_installed_but_can_be_removed(self):
        _e, backend, _api = self.card(Veng(nvidia=False, ready=("engine",)))
        cuda = {c["id"]: c for c in backend._voice()["components"]}["cuda"]
        self.assertIn("No NVIDIA driver detected", cuda["text"])
        self.assertFalse(cuda["available"])
        _e, backend, _api = self.card(Veng(nvidia=False, ready=("cuda",)))
        cuda = {c["id"]: c for c in backend._voice()["components"]}["cuda"]
        self.assertTrue(cuda["available"] and cuda["ready"])

    def test_missing_parts_are_listed_in_yellow(self):
        _e, backend, _api = self.card(missing=("engine", "cuda", "small"))
        out = backend._voice()
        self.assertEqual((out["text"], out["color"]),
                         ("Missing for the selected options: Whisper engine, NVIDIA libraries (for GPU), Small model", "yellow"))
        self.assertFalse(out["ready"])

    def test_installed_and_off_then_on_never_shows_turned_off(self):
        engine, backend, _api = self.card()
        self.assertEqual((backend._voice()["text"], backend._voice()["color"]),
                         ("Everything needed is installed. Voice translation is off.", "muted"))
        engine.cfg["voice_enabled"] = True                # just started: no status from the service yet
        self.assertEqual(backend._voice()["text"], "Loading the voice model…")

    def test_listening_waiting_and_error(self):
        engine, backend, _api = self.card(voice_enabled=True)
        engine.voice_status = "listening"
        out = backend._voice()
        self.assertEqual((out["text"], out["color"]), ("Listening to Dota 2 🎤 · Small model · CPU", "green"))
        engine.voice_status = "waiting_dota"
        self.assertEqual(backend._voice()["color"], "yellow")
        engine.voice_status = "error"
        out = backend._voice()
        self.assertEqual((out["text"], out["color"]), ("Voice engine error (see app.log).", "red"))
        engine.error = "OSError: model.bin is missing"
        self.assertEqual(backend._voice()["text"], "Voice engine error: OSError: model.bin is missing (see app.log)")

    def test_the_last_phrase_is_a_second_line_long_ones_shortened(self):
        engine, backend, _api = self.card(voice_enabled=True)
        engine.voice_status = "listening"
        engine.voice_last = ("heard", "ru", "привет", "")
        self.assertEqual(backend._voice()["text"].split("\n")[1], "Last phrase (ru): привет")
        engine.voice_last = ("ignored", "", "", "too quiet")
        self.assertEqual(backend._voice()["text"].split("\n")[1], "Ignored (too quiet): -")
        engine.voice_last = ("heard", "en", "a" * 500, "")
        self.assertEqual(backend._voice()["text"].split("\n")[1], "Last phrase (en): " + "a" * 117 + "...")
        engine.voice_status = "loading"                   # no suffix and no old phrase while it loads
        self.assertEqual(backend._voice()["text"], "Loading the voice model…")

    def test_another_program_is_named_and_spanish_works(self):
        engine, backend, _api = self.card(voice_enabled=True)
        engine.voice_status, engine.voice_source = "listening", "discord.exe"
        self.assertIn("Listening to Discord", backend._voice()["text"])
        engine.voice_status = "waiting_dota"
        self.assertIn("open Discord", backend._voice()["text"])
        engine, backend, _api = self.card(lang="es", missing=("small",))
        self.assertEqual(backend._voice()["text"], STRINGS["es"]["voice_st_missing"].format(items=STRINGS["es"]["voice_comp_small"]))

    def test_the_slow_model_hint_is_only_for_turbo_on_the_cpu(self):
        for model, gpu, shown in (("turbo", False, True), ("turbo", True, False), ("small", False, False)):
            _e, backend, _api = self.card(voice_model=model, voice_use_gpu=gpu)
            hint = backend._voice()["hint"]
            self.assertEqual(bool(hint), shown, (model, gpu))
            if shown:
                self.assertIn("Small is recommended", hint)

    def test_while_a_job_runs_the_card_shows_the_job_instead_of_the_status(self):
        _e, backend, _api = self.card(missing=("turbo",))
        backend.jobs.install("turbo")
        out = backend._voice()
        self.assertEqual(out["text"], STRINGS["en"]["voice_preflight"])
        self.assertEqual(out["job"]["phase"], "preflight")

    # ----- the switches
    def test_switching_voice_on_with_parts_missing_asks_and_changes_nothing(self):
        engine, _backend, api = self.card(missing=("engine", "small"))
        result = api.set("voice_enabled", True)
        self.assertFalse(result["ok"])
        self.assertEqual((result["need"]["component"], result["need"]["then"]), (None, None))
        self.assertIn("Whisper engine, Small model", result["need"]["text"])
        self.assertEqual(engine.calls, [])

    def test_switching_voice_on_or_off_with_everything_installed_just_does_it(self):
        engine, _backend, api = self.card()
        for state in (True, False):
            self.assertTrue(api.set("voice_enabled", state)["ok"])
        self.assertEqual(engine.calls, [("set", "voice_enabled", True), ("set", "voice_enabled", False)])

    def test_a_model_that_is_not_installed_is_offered_and_not_selected(self):
        engine, _backend, api = self.card(Veng(ready=("engine", "small")))
        result = api.set("voice_model", "turbo")
        self.assertEqual((result["need"]["component"], result["need"]["then"]), ("turbo", ["voice_model", "turbo"]))
        self.assertIn("Turbo model is not installed yet", result["need"]["text"])
        self.assertEqual(engine.cfg["voice_model"], "small")
        self.assertTrue(api.set("voice_model", "small")["ok"])          # the current one never asks

    def test_the_gpu_switch_offers_the_libraries_only_when_that_can_help(self):
        engine, _backend, api = self.card(Veng(ready=("engine", "small")))
        result = api.set("voice_use_gpu", True)
        self.assertEqual((result["need"]["component"], result["need"]["then"]), ("cuda", ["voice_use_gpu", True]))
        self.assertFalse(engine.cfg["voice_use_gpu"])
        for v in (Veng(), Veng(nvidia=False, ready=())):                # already installed / no driver: nothing to install
            engine, _backend, api = self.card(v)
            self.assertTrue(api.set("voice_use_gpu", True)["ok"])
            self.assertTrue(engine.cfg["voice_use_gpu"])
        engine, _backend, api = self.card(Veng(ready=()), voice_use_gpu=True)
        self.assertTrue(api.set("voice_use_gpu", False)["ok"])          # unticking never asks

    def test_while_a_job_runs_no_switch_offers_an_install_that_cannot_start(self):
        for key, value in (("voice_enabled", True), ("voice_model", "turbo"), ("voice_use_gpu", True)):
            engine, backend, api = self.card(Veng(ready=("engine", "small")), missing=("turbo",))
            backend.jobs.install("cuda")
            result = api.set(key, value)
            self.assertFalse(result["ok"], key)
            self.assertNotIn("need", result, key)
            self.assertEqual(result["error"], STRINGS["en"]["voice_busy"], key)
            self.assertEqual(engine.calls, [], key)

    # ----- the buttons
    def test_the_install_button_passes_the_waiting_setting_and_refuses_any_other(self):
        engine, backend, api = self.card()
        self.assertTrue(api.action("voice_install", {"component": "cuda", "then_key": "voice_use_gpu", "then_value": True})["ok"])
        self.assertEqual(backend.jobs._then, ("voice_use_gpu", True))
        self.assertFalse(api.action("voice_install", {"component": "small"})["ok"])          # busy
        api.action("voice_cancel", {})
        self.assertFalse(api.action("voice_install", {"then_key": "gsi_token", "then_value": "x"})["ok"])
        self.assertFalse(backend.jobs.busy())

    def test_only_the_three_fixed_folders_can_be_opened(self):
        opened = []
        _e, backend, api = make_api()
        backend._host = mock.Mock(open_folder=lambda which: opened.append(which) or True)
        backend._call = lambda name, *a: getattr(backend._host, name)(*a)
        for which in ("voice", "data", "art"):
            self.assertTrue(api.action("open_folder", {"which": which})["ok"])
        self.assertFalse(api.action("open_folder", {"which": "C:\\Windows"})["ok"])
        self.assertEqual(opened, ["voice", "data", "art"])


class ListenToTests(unittest.TestCase):
    def test_a_program_name_works_and_rubbish_changes_nothing(self):
        engine, _backend, api = make_api()
        self.assertEqual(api.action("voice_source", {"choice": "Discord.exe"})["ok"], True)
        before = list(engine.calls)
        for rubbish in ("C:\\evil.exe", "", "a b|c", None, 5):
            self.assertFalse(api.action("voice_source", {"choice": rubbish})["ok"], rubbish)
        self.assertEqual(engine.calls, before)

    def test_the_choice_is_never_saved(self):
        from app import config as cfgmod
        self.assertNotIn("voice_source", cfgmod.DEFAULTS)
        engine, _backend, api = make_api()
        api.action("voice_source", {"choice": "discord.exe"})
        self.assertNotIn("voice_source", engine.cfg)


class HeroPictureButtonTests(unittest.TestCase):
    def test_copy_gives_one_address_per_line_and_the_guide_names_our_folder_and_the_file_name(self):
        from app import config as cfgmod, heroart
        _engine, _backend, api = make_api()
        self.assertEqual(api.action("art_missing", {})["text"], "https://x/a.png\nhttps://x/b.png")
        guide = api.action("art_manual", {})
        self.assertIn(str(cfgmod.HERO_ART_DIR), guide["text"])
        self.assertIn(heroart.URL.format(hero="axe"), guide["text"])
        self.assertTrue(guide["title"])
        self.assertEqual(api.action("art_retry", {})["result"], "started")


@unittest.skipUnless(NODE, "node is not installed")
class PageCardTests(unittest.TestCase):
    """The HTML of the card for a given status."""

    def render(self, voice: str) -> str:
        return node_eval("(() => { ui._test.S.status.voice = %s; return ui._test.PANELS.voice(); })()" % voice)

    ROWS = ("components: [{id: 'engine', name: 'E', text: 't', ready: true, available: true}, "
            "{id: 'cuda', name: 'C', text: 't', ready: false, available: false}, "
            "{id: 'small', name: 'S', text: 't', ready: false, available: true}]")

    def buttons(self, html):
        import re
        return {m.group(1): ("disabled" in m.group(2), m.group(3))
                for m in re.finditer(r'data-act="voice_component" data-arg="(\w+)"([^>]*)>([^<]*)<', html)}

    def test_idle_buttons_follow_what_is_installed(self):
        html = self.render("{ %s, missing: ['small'], job: {phase: 'idle'} }" % self.ROWS)
        self.assertEqual(self.buttons(html), {"engine": (False, "Uninstall"), "cuda": (True, "Install"), "small": (False, "Install")})
        self.assertIn('data-act="voice_missing"', html)
        self.assertNotIn('data-act="voice_cancel"', html)
        self.assertNotIn('data-act="voice_missing"', self.render("{ %s, missing: [], job: {phase: 'idle'} }" % self.ROWS))

    def test_while_installing_every_button_is_disabled_and_the_part_says_so(self):
        html = self.render("{ %s, missing: ['small'], job: {phase: 'downloading', kind: 'install', component: 'small', cancellable: true} }"
                           % self.ROWS)
        self.assertEqual(self.buttons(html), {"engine": (True, "Uninstall"), "cuda": (True, "Install"), "small": (True, "Installing…")})
        self.assertIn('data-act="voice_cancel"', html)
        self.assertNotIn('data-act="voice_missing"', html)

    def test_install_everything_marks_every_missing_part(self):
        html = self.render("{ %s, missing: ['cuda', 'small'], job: {phase: 'downloading', kind: 'install', component: null} }" % self.ROWS)
        self.assertEqual({k: v[1] for k, v in self.buttons(html).items()},
                         {"engine": "Uninstall", "cuda": "Installing…", "small": "Installing…"})

    def test_while_removing_the_part_says_so_and_nothing_can_be_cancelled(self):
        html = self.render("{ %s, missing: [], job: {phase: 'removing', kind: 'remove', component: 'engine'} }" % self.ROWS)
        self.assertEqual(self.buttons(html)["engine"], (True, "Removing…"))
        self.assertNotIn('data-act="voice_cancel"', html)

    def test_listen_to_is_unticked_at_start_and_unticking_goes_back_to_dota(self):
        self.assertIs(node_eval("ui._test.S.debug"), False)
        html = node_eval("ui._test.PANELS.voice_debug()")
        self.assertIn('aria-checked="false"', html)
        self.assertNotIn("data-source", html)
        self.assertIn("data-source", node_eval("(() => { ui._test.S.debug = true; return ui._test.PANELS.voice_debug(); })()"))

    def test_a_button_uninstalls_what_is_there_and_installs_what_is_not(self):
        code = ("(() => { const calls = []; globalThis.pywebview = { api: { action: async (n, a) => (calls.push([n, a.component]), {ok: true}), "
                "get_state: async () => ({status: ui._test.S.status, cfg: {}}) } }; "
                "ui._test.S.status.voice = { components: [{id: 'engine', ready: true}, {id: 'small', ready: false}] }; "
                "return ui._test.ACTIONS.voice_component({dataset: {arg: 'engine'}})"
                ".then(() => ui._test.ACTIONS.voice_component({dataset: {arg: 'small'}}))"
                ".then(() => ui._test.ACTIONS.voice_component({dataset: {arg: 'nope'}})).then(() => calls.filter((c) => c[0].startsWith('voice_'))); })()")
        self.assertEqual(node_eval(code), [["voice_uninstall", "engine"], ["voice_install", "small"]])


if __name__ == "__main__":
    unittest.main()
