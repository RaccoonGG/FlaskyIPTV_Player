"""Live calibration of where the hero portraits are in Dota's top bar. Tk thread only.

One capture of the top strip of the Dota window is taken; when the sliders move only the boxes and crops over that
capture are redrawn, so the adjustment is instant."""
import tkinter as tk
from tkinter import messagebox

from PIL import Image, ImageStat, ImageTk

from . import APP_NAME, portraits
from .gsi import SLOT_COLORS
from .i18n import t
from .tktheme import BG, CARD, FIELD, GOLD, MUTED, TEXT, button, font, label

VIEW_W = 900          # width of the preview in pixels
VIEW_HALF_SPAN = 470  # half the visible width around the centre (at 1080 px)


def changed_from_default(values: dict) -> dict:
    """Only what differs from the defaults is saved."""
    return {k: v for k, v in values.items() if portraits.DEFAULT_TOPBAR.get(k) != v}


def keep_minimum_height(values: dict) -> bool:
    """Pushes 'bottom' down when it got too close to 'top'; True if it was moved."""
    if values["bottom"] <= values["top"] + 5:
        values["bottom"] = values["top"] + 6
        return True
    return False


class PortraitCalibrator:
    def __init__(self, root, engine):
        self.engine = engine
        self.win = tk.Toplevel(root, bg=BG)
        self.win.title(t("capture_title"))
        self.win.resizable(False, False)
        self.strip = None   # (image, client rectangle)
        self._photos: list = []
        self.values = {**portraits.DEFAULT_TOPBAR, **(engine.cfg.get("topbar") or {})}

        label(self.win, t("capture_help"), color=MUTED, bg=BG, wraplength=VIEW_W, justify="left").grid(
            row=0, column=0, padx=18, pady=(16, 10), sticky="w")
        self.view = tk.Canvas(self.win, width=VIEW_W, height=90, bg=CARD, highlightthickness=0)
        self.view.grid(row=1, column=0, padx=18)
        self.tiles = tk.Canvas(self.win, width=VIEW_W, height=76, bg=BG, highlightthickness=0)
        self.tiles.grid(row=2, column=0, padx=18, pady=(8, 6))

        box = tk.Frame(self.win, bg=CARD)
        box.grid(row=3, column=0, padx=18, pady=8, sticky="ew")
        self.sliders: dict[str, tk.Scale] = {}
        for i, (key, (lo, hi)) in enumerate(portraits.CALIBRATION_RANGES.items()):
            r, c = divmod(i, 2)
            label(box, t(f"cal_{key}")).grid(row=r, column=c * 2, padx=(14, 6), pady=4, sticky="w")
            s = tk.Scale(box, from_=lo, to=hi, orient="horizontal", length=260, font=font(9), fg=TEXT, bg=CARD,
                         troughcolor=FIELD, activebackground=GOLD, highlightthickness=0, borderwidth=0,
                         sliderrelief="flat", command=lambda v, k=key: self._on_slider(k, v))
            s.set(self.values[key])
            s.grid(row=r, column=c * 2 + 1, padx=(0, 14), pady=4, sticky="ew")
            self.sliders[key] = s

        bar = tk.Frame(self.win, bg=BG)
        bar.grid(row=4, column=0, padx=18, pady=(6, 16), sticky="ew")
        self.btn_capture = button(bar, t("calib_capture"), lambda: self._capture(3), primary=True)
        self.btn_capture.pack(side="left")
        button(bar, t("calib_save"), self._save, primary=True).pack(side="right")
        button(bar, t("calib_reset"), self._reset).pack(side="right", padx=8)
        self._redraw()
        self.win.after(100, self.show)

    def exists(self) -> bool:
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    def show(self):
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def destroy(self):
        if self.exists():
            self.win.destroy()

    # ---------- capture ----------
    def _capture(self, n: int):
        if not self.exists():
            return                       # closed during the countdown
        if n > 0:
            self.btn_capture.configure(text=t("capture_countdown", n=n), state="disabled")
            self.win.after(1000, lambda: self._capture(n - 1))
            return
        self.btn_capture.configure(text=t("calib_capture"), state="normal")
        strip = portraits.capture_strip()
        self.show()
        if strip is None:
            messagebox.showwarning(APP_NAME, t("capture_none"), parent=self.win)
            return
        if ImageStat.Stat(strip[0].convert("L")).mean[0] < 3:
            messagebox.showwarning(APP_NAME, t("capture_black"), parent=self.win)
        self.strip = strip
        self._redraw()

    # ---------- settings ----------
    def _on_slider(self, key: str, value):
        self.values[key] = int(round(float(value)))
        if keep_minimum_height(self.values) and "bottom" in self.sliders:
            self.sliders["bottom"].set(self.values["bottom"])
        self._redraw()

    def _reset(self):
        self.values = dict(portraits.DEFAULT_TOPBAR)
        for key, slider in self.sliders.items():
            slider.set(self.values[key])
        self._redraw()

    def _save(self):
        self.engine.set("topbar", changed_from_default(self.values))
        messagebox.showinfo(APP_NAME, t("calib_saved"), parent=self.win)

    # ---------- drawing ----------
    def _redraw(self):
        self.view.delete("all")
        self.tiles.delete("all")
        self._photos = []
        if self.strip is None:
            self.view.create_text(VIEW_W // 2, 45, text=t("calib_waiting"), fill=MUTED, font=font(11))
            return
        img, client = self.strip
        w, h = client[2], client[3]
        span = VIEW_HALF_SPAN * (h / 1080.0)
        left = max(0, int(w / 2 - span))
        crop = img.crop((left, 0, min(img.width, int(w / 2 + span)), img.height))
        k = VIEW_W / crop.width
        view_h = max(1, int(crop.height * k))
        self.view.configure(height=view_h)
        photo = ImageTk.PhotoImage(crop.resize((VIEW_W, view_h), Image.LANCZOS), master=self.win)
        self._photos.append(photo)
        self.view.create_image(0, 0, image=photo, anchor="nw")
        x = 6
        for pid in range(10):
            box = portraits.tile_box(pid, client, self.values)
            color = SLOT_COLORS[pid][1]
            self.view.create_rectangle((box[0] - left) * k, box[1] * k, (box[2] - left) * k, box[3] * k,
                                       outline=color, width=2)
            tile = img.crop(box)
            if tile.width > 0 and tile.height > 0:
                th = 46
                tw = min(84, max(1, round(tile.width * th / tile.height)))
                tp = ImageTk.PhotoImage(tile.resize((tw, th), Image.LANCZOS), master=self.win)
                self._photos.append(tp)
                self.tiles.create_image(x, 4, image=tp, anchor="nw")
                self.tiles.create_rectangle(x - 1, 3, x + tw, 4 + th, outline=color, width=2)
                self.tiles.create_text(x + tw // 2, 64, text=str(pid), fill=color, font=font(10, "bold"))
                x += tw + (14 if pid == 4 else 6)
