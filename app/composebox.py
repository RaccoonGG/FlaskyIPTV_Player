"""The box to type to your team from the game: the hotkey shows it over Dota, Enter translates what you typed into
the chosen language and sends it to Dota's chat. It has the focus only while it is open. Tk thread only."""
import ctypes
import tkinter as tk

from . import portraits, winkeys
from .i18n import LANGUAGES, lang_from_label, lang_label, t
from .tktheme import ALL, BG, CARD, CRIMSON_HOVER, FIELD, GOLD, MUTED, TEAM, TEXT, font, label, option_menu


def language_choice(code: str) -> str:
    """The text of the drop-down for a saved language code ('auto' is "the team's language")."""
    return t("auto_team") if code == "auto" else lang_label(code)


def chosen_language(text: str) -> str:
    return "auto" if text == t("auto_team") else lang_from_label(text)


class ComposeBox:
    def __init__(self, root, engine, win=None):
        self.engine = engine
        self.mode = "team"
        self.win = win if win is not None else tk.Toplevel(root, bg=BG)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.withdraw()
        frame = tk.Frame(self.win, bg=CARD, highlightthickness=2, highlightbackground=GOLD, highlightcolor=GOLD)
        frame.pack(fill="both", expand=True)
        self.chip = label(frame, size=10, weight="bold", bg=FIELD, width=9, pady=4)
        self.chip.grid(row=0, column=0, padx=(12, 6), pady=(12, 4))
        self.entry = tk.Entry(frame, width=40, font=font(13), fg=TEXT, bg=FIELD, insertbackground=TEXT,
                              relief="flat", highlightthickness=1, highlightbackground=FIELD,
                              highlightcolor=CRIMSON_HOVER)
        self.entry.grid(row=0, column=1, pady=(12, 4), ipady=6)
        self.v_lang = tk.StringVar(self.win)
        self.menu = option_menu(frame, self.v_lang, [t("auto_team")] + [lang_label(c) for c, _ in LANGUAGES],
                                command=self._remember_lang)
        self.menu.grid(row=0, column=2, padx=(6, 12), pady=(12, 4))
        label(frame, t("box_hint"), size=9, color=MUTED).grid(row=1, column=0, columnspan=3, padx=14, pady=(0, 8),
                                                            sticky="w")
        self.entry.bind("<Return>", lambda _e: self._submit())
        self.entry.bind("<KP_Enter>", lambda _e: self._submit())
        self.entry.bind("<Escape>", lambda _e: self.close())
        self.win.bind("<Escape>", lambda _e: self.close())

    def open(self, mode: str):
        self.mode = mode
        self.chip.configure(text=t("ch_team") if mode == "team" else t("ch_all"), fg=TEAM if mode == "team" else ALL)
        self.v_lang.set(language_choice(self.engine.cfg.get("outgoing_lang", "auto")))
        self.entry.delete(0, "end")
        self.win.update_idletasks()
        w = self.win.winfo_reqwidth()
        hwnd = winkeys.dota_hwnd()
        client = portraits._client_rect(hwnd) if hwnd else None
        if client:
            x0, y0, cw, ch = client
            x, y = x0 + (cw - w) // 2, y0 + int(ch * 0.62)
        else:
            x, y = (self.win.winfo_screenwidth() - w) // 2, int(self.win.winfo_screenheight() * 0.62)
        self.win.geometry(f"+{x}+{y}")
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
        self.win.after(10, self._grab_focus)

    def _remember_lang(self, value: str):
        """The language chosen here becomes 'Translate my messages into' (saved, as from the main window)."""
        self.engine.set("outgoing_lang", chosen_language(value))
        self.win.after(10, self.entry.focus_set)   # keep typing without clicking again

    def _grab_focus(self):
        hwnd = ctypes.windll.user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        winkeys.focus_window(hwnd)
        self.win.focus_force()
        self.entry.focus_set()

    def close(self):
        self.win.withdraw()
        winkeys.focus_window(winkeys.dota_hwnd())   # focus returns to the game

    def _submit(self):
        text = self.entry.get().strip()
        choice = self.v_lang.get()
        self.close()
        if text:
            lang = chosen_language(choice)
            self.engine.compose(text, None if lang == "auto" else lang, self.mode)

    def destroy(self):
        self.win.destroy()
