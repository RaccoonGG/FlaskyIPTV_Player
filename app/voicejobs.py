"""Voice component install / uninstall as a headless job, for the window page.

The flow: ask the package servers for the sizes first (nothing is downloaded yet), show a
confirmation text, download only after the user accepted, report progress, allow cancelling; removal asks first and
turns voice off if the running service needs the files. Downloads and checks are done by ``app.voice.engine`` (the
reviewed module); this file only sequences them on worker threads and keeps a small state the page polls.

No network, sockets or process starts of its own.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable

log = logging.getLogger("dct.voicejobs")

MODEL_COMPONENTS = ("turbo", "small")
COMPONENTS = ("engine", "cuda") + MODEL_COMPONENTS


def mb_label(megabytes: int) -> str:
    return f"{megabytes / 1000:.2f} GB" if megabytes >= 1000 else f"{megabytes} MB"


def size_label(items: list, tr: Callable) -> str:
    sizes = [max(0, int(getattr(item, "size", 0) or 0)) for item in items]
    if not items or any(size <= 0 for size in sizes):
        return tr("voice_size_unknown")
    return f"{sum(sizes) / 1_000_000_000:.2f} GB"


class VoiceJobs:
    """One job at a time. ``state()`` is what the page shows: phase idle | preflight | confirm | downloading | removing."""

    def __init__(self, engine, veng, tr: Callable[..., str], spawn: Callable | None = None):
        self.engine, self.veng, self.tr = engine, veng, tr
        self._spawn = spawn or (lambda fn, name: threading.Thread(target=fn, name=name, daemon=True).start())
        self._lock = threading.RLock()
        self._reset()
        self.error = ""
        self.notice = ""
        self.finished = 0          # installs and removals that ended (the files on disk may differ afterwards)

    # ----- state
    def _reset(self):
        self.phase = "idle"
        self.kind = ""            # install | remove (while confirming / working)
        self.component: str | None = None
        self.text = ""
        self.progress = 0.0
        self._plan = None
        self._cancel: threading.Event | None = None
        self._then: tuple[str, object] | None = None

    def busy(self) -> bool:
        with self._lock:
            return self.phase != "idle"

    def state(self) -> dict:
        with self._lock:
            return {"phase": self.phase, "kind": self.kind, "component": self.component, "text": self.text,
                    "progress": round(self.progress, 3), "error": self.error, "notice": self.notice,
                    "cancellable": self.phase in ("preflight", "downloading")}

    # ----- install
    def _selection(self) -> tuple[str, bool]:
        cfg = self.engine.cfg
        return cfg.get("voice_model", "turbo"), bool(cfg.get("voice_use_gpu", True))

    def install(self, component: str | None, then: tuple[str, object] | None = None) -> bool:
        """Start (component None = everything the selected model/device still needs). ``then`` = one setting to apply
        when the install has finished (the GPU switch after the NVIDIA libraries)."""
        if component is not None and component not in COMPONENTS:
            raise ValueError("unknown component")
        with self._lock:
            if self.phase != "idle":
                return False
            self._reset()
            self.error = self.notice = ""
            self.phase, self.kind, self.component = "preflight", "install", component
            self.text = self.tr("voice_preflight")
            self._cancel = cancel = threading.Event()
            self._then = then
            key, use_gpu = self._selection()
        log.info("voice install: %s", component or "everything the selected options need")

        def prepare():
            try:
                steps = self.veng.plan(key, use_gpu) if component is None else self.veng.plan_component(component)
                with self._lock:
                    if cancel.is_set() or not steps:
                        self._reset()
                        return
                    self._plan = (component, key, use_gpu, steps)
                    self.phase = "confirm"
                    self.text = (self._install_summary(steps, use_gpu) if component is None
                                 else self._component_summary(component, steps))
            except Exception as ex:
                log.exception("error preparing the voice engine installation")
                with self._lock:
                    self._reset()
                    self.error = self.tr("voice_install_failed", err=ex)
        self._spawn(prepare, "voice-preflight")
        return True

    def _install_summary(self, steps, use_gpu: bool) -> str:
        tr, veng = self.tr, self.veng
        by_step = {name: items for name, items in steps}
        model_items, cuda_items = by_step.get("model", []), by_step.get("cuda", [])
        model_text = size_label(model_items, tr) if model_items else tr("voice_component_installed")
        if not use_gpu:
            cuda_text = tr("voice_component_not_selected")
        elif not veng.nvidia_available():
            cuda_text = tr("voice_component_no_driver")
        else:
            cuda_text = size_label(cuda_items, tr) if cuda_items else tr("voice_component_installed")
        total_items = model_items + cuda_items
        total_text = size_label(total_items, tr) if total_items else "0 GB"
        runtime_text = tr("voice_component_bundled") if "engine" in by_step else tr("voice_component_installed")
        device_text = tr("voice_device_gpu") if use_gpu and veng.nvidia_available() else tr("voice_device_cpu")
        if use_gpu and not veng.nvidia_available():
            device_text += " — " + tr("voice_gpu_driver_missing")
        return tr("voice_confirm_install", runtime=runtime_text, model=model_text, cuda=cuda_text, total=total_text,
                  device=device_text)

    def _component_summary(self, component: str, steps) -> str:
        name = self.tr(f"voice_comp_{component}")
        if component == "engine":
            return self.tr("voice_confirm_component_bundled", name=name)
        items = [item for _step, step_items in steps for item in step_items]
        return self.tr("voice_confirm_component", name=name, total=size_label(items, self.tr))

    def confirm(self, accept: bool) -> bool:
        """The answer to the confirmation text (install or removal)."""
        with self._lock:
            if self.phase != "confirm":
                return False
            if not accept:
                self._reset()
                return True
            if self.kind == "remove":
                component = self.component
                self.phase = "removing"
                self.text = self.tr("voice_removing", name=self.tr(f"voice_comp_{component}"))
                self._spawn(lambda: self._remove_worker(component), "voice-remove")
                return True
            component, key, use_gpu, steps = self._plan
            cancel = self._cancel
            self.phase, self.progress = "downloading", 0.0
            self.text = self.tr("voice_preflight")
        self._spawn(lambda: self._install_worker(component, key, use_gpu, steps, cancel), "voice-install")
        return True

    def _install_worker(self, component, key, use_gpu, steps, cancel):
        veng, tr = self.veng, self.tr

        def progress(step, done, total):
            with self._lock:
                self.progress = min(1.0, done / max(1, total))
                self.text = tr("voice_st_downloading", step=tr(f"voice_step_{step}"), done=f"{done / 1e9:.2f} GB",
                               total=f"{total / 1e9:.2f} GB", pct=int(100 * done / max(1, total)))
        try:
            try:
                veng.install(component if component in veng.MODELS else key, progress, cancel, use_gpu=use_gpu, steps=steps)
            finally:
                self.finished += 1
        except veng.Cancelled:
            with self._lock:
                self._reset()
            return
        except Exception as ex:
            log.exception("error installing the voice engine")
            with self._lock:
                self._reset()
                self.error = tr("voice_install_failed", err=ex)
            return
        with self._lock:
            then, job = self._then, self.component
            self._reset()
        log.info("voice install finished: %s", job or "everything the selected options need")
        try:
            if then:
                self.engine.set(*then)              # e.g. the GPU switch after the libraries
            if job is None:                         # "install everything needed": turn voice on afterwards
                self.engine.set("voice_enabled", True)
            else:
                self.engine.sync_voice()            # starts it if it was waiting for this component
        except Exception:
            log.exception("could not apply the setting after the install")

    def cancel(self) -> bool:
        with self._lock:
            event = self._cancel
            if self.phase not in ("preflight", "downloading") or event is None:
                return False
            event.set()
            if self.phase == "preflight":
                self._reset()
            return True

    # ----- uninstall
    def component_in_use(self, component: str) -> bool:
        """Would the running voice service (if it is on) need this component?"""
        key, use_gpu = self._selection()
        if component == "engine":
            return True
        if component == "cuda":
            return self.veng.device_for(key, use_gpu) == "cuda"
        return component == key

    def uninstall(self, component: str) -> bool:
        if component not in COMPONENTS:
            raise ValueError("unknown component")
        with self._lock:
            if self.phase != "idle":
                return False
            self._reset()
            self.error = self.notice = ""
            info = self.veng.component_info(component)
            text = self.tr("voice_confirm_remove_component", name=self.tr(f"voice_comp_{component}"),
                           size=mb_label(info.size_mb))
            if self.engine.cfg.get("voice_enabled") and self.component_in_use(component):
                text += "\n\n" + self.tr("voice_remove_stops_voice")
            self.phase, self.kind, self.component, self.text = "confirm", "remove", component, text
        return True

    def _remove_worker(self, component: str):
        try:
            if self.engine.cfg.get("voice_enabled") and self.component_in_use(component):
                self.engine.set("voice_enabled", False)     # the service must let go of the files first
            self.engine.wait_voice_idle(60)
            try:
                result = self.veng.remove_component(component)
            finally:
                self.finished += 1
            with self._lock:
                self._reset()
                if result.left:
                    self.notice = self.tr("voice_removed_in_use", name=self.tr(f"voice_comp_{component}"),
                                          count=len(result.left))
        except Exception as ex:
            log.exception("error removing a voice component")
            with self._lock:
                self._reset()
                self.error = self.tr("voice_install_failed", err=ex)
