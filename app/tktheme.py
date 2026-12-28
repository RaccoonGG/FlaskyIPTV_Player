"""Colours and widget styles of the few Tk windows (typing box, portrait calibrator): the same black, crimson and
gold as the main window (app/webui)."""
import tkinter as tk

BG, CARD, FIELD = "#140d0e", "#1d1214", "#2a181b"
TEXT, MUTED = "#f2ece6", "#b3a49d"
GOLD, CRIMSON, CRIMSON_HOVER = "#c9a45c", "#8e1f2b", "#b02a37"
TEAM, ALL = "#5FCF80", "#FFB74D"


def font(size: int = 11, weight: str = "normal") -> tuple:
    return ("Segoe UI", size, weight)


def label(parent, text="", *, size=10, color=TEXT, weight="normal", bg=CARD, **kw) -> tk.Label:
    return tk.Label(parent, text=text, font=font(size, weight), fg=color, bg=bg, **kw)


def button(parent, text, command, *, primary=False) -> tk.Button:
    base = CRIMSON if primary else FIELD
    return tk.Button(parent, text=text, command=command, font=font(10), fg=TEXT, bg=base, activeforeground=TEXT,
                     activebackground=CRIMSON_HOVER, relief="flat", borderwidth=0, padx=14, pady=5, cursor="hand2")


def option_menu(parent, variable, values, command=None, width=22) -> tk.OptionMenu:
    menu = tk.OptionMenu(parent, variable, *values, command=command)
    menu.configure(font=font(10), fg=TEXT, bg=FIELD, activeforeground=TEXT, activebackground=CRIMSON, relief="flat",
                   borderwidth=0, highlightthickness=0, width=width, anchor="w")
    menu["menu"].configure(font=font(10), fg=TEXT, bg=FIELD, activeforeground=TEXT, activebackground=CRIMSON,
                           borderwidth=0)
    return menu
