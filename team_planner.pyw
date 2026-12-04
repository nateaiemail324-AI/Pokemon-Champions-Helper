"""
Champions Team Planner
----------------------
A desktop app for planning which of your 6 Pokemon to bring against an
opponent's team. Picks and lead order come from a Smogon-style damage
calculator (Champions mechanics). Opponents are assumed to use Smogon's most
used sets (from the monthly usage stats), stored in the champions.db database
together with base stats, usage % and precomputed matchups.

Run:   double-click team_planner.pyw (or: python team_planner.pyw)
       damage_calc.py, database.py, champions_data.json and champions.db must be
       in the same folder.
Needs: Python 3.9+ from python.org (no extra packages).
"""

import json
import os
import re
import shutil
import sys
import threading
import time
import tkinter as tk
import unicodedata
from tkinter import messagebox, ttk

import battle
import damage_calc as dc
import database

APP_TITLE = "Champions Team Planner"
CALC_DATA = "champions_data.json"  # Pokemon/move/item data for the damage calc
DB_FILE = "champions.db"           # the editable database (copied to DATA_DIR on first run)
DATA_DIR = os.path.join(os.path.expanduser("~"), "Documents", "Champions Team Planner")
STATE_FILE = os.path.join(os.path.expanduser("~"), ".champions_team_planner.json")
MAX_SUGGESTIONS = 8
WATCH_INTERVAL_MS = 2000  # how often to check the database file for outside edits

from theme import *  # noqa: E402,F401,F403  (colors)

BATTLE_TABS = ("team", "damage")
SYNERGY_WEIGHT = 0.25  # lead pair: 1 synergy point = +0.25 on every opposing matchup
BRING_OPTIONS = ("4  (Doubles)", "3  (Singles)")
SIDE_CONDITIONS = (("tailwind", "Tailwind"), ("reflect", "Reflect"), ("light_screen", "Light Screen"),
                   ("aurora_veil", "Aurora Veil"), ("helping_hand", "Helping Hand"),
                   ("friend_guard", "Friend Guard"))
SIDE_SHORT = {"light_screen": "L. Screen", "aurora_veil": "A. Veil", "helping_hand": "H. Hand",
              "friend_guard": "F. Guard"}
CELL_GOOD, CELL_EVEN, CELL_BAD = "#2b6e40", "#7a5a22", "#7d2f2f"  # damage table backgrounds


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------
def normalize(text):
    """Lowercase, strip accents and punctuation so 'Flabébé' matches 'flabebe'."""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", text.lower())


# ---------------------------------------------------------------------------
# Google-style autocomplete entry
# ---------------------------------------------------------------------------
class AutocompleteEntry(tk.Frame):
    """An entry box that shows a dropdown of suggestions as you type.
    Up/Down to move, Enter or Tab to pick, Esc to close, click to pick."""

    def __init__(self, master, root, get_names, on_change=None, **kw):
        super().__init__(master, bg=kw.pop("bg", PANEL))
        self.root = root
        self.get_names = get_names
        self.on_change = on_change
        self.var = tk.StringVar()
        font = kw.pop("font", ("Segoe UI", 13))
        self.entry = tk.Entry(
            self, textvariable=self.var, font=font, width=kw.pop("width", 20),
            bg="#ffffff", fg="#111111", relief="flat",
            insertbackground="#111111", highlightthickness=2,
            highlightcolor="#4c8bf5", highlightbackground="#555a66",
        )
        self.entry.pack(fill="x", ipady=kw.pop("ipady", 5))
        # Grey hint text shown while the box is empty (e.g. the assumed item)
        self.placeholder = tk.Label(self.entry, text="", font=font, bg="#ffffff", fg="#9a9a9a",
                                    cursor="xterm")
        self.placeholder.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.var.trace_add("write", lambda *_: self._update_placeholder())

        self.listbox = None
        self.suggestions = []
        self._suppress = False

        self.var.trace_add("write", self._on_type)
        self.entry.bind("<Down>", self._move_down)
        self.entry.bind("<Up>", self._move_up)
        self.entry.bind("<Return>", self._accept)
        self.entry.bind("<Tab>", self._accept_tab)
        self.entry.bind("<Escape>", lambda e: self.hide())
        self.entry.bind("<FocusOut>", lambda e: self.after(150, self._focus_out))
        self.entry.bind("<FocusIn>", lambda e: self._on_type())

    # -- public -----------------------------------------------------------
    def set_placeholder(self, text):
        if self.placeholder.cget("text") != text:
            self.placeholder.configure(text=text)
        self._update_placeholder()

    def _update_placeholder(self):
        if self.placeholder.cget("text") and not self.var.get():
            self.placeholder.place(x=3, rely=0.5, anchor="w")
        else:
            self.placeholder.place_forget()

    def get(self):
        return self.var.get().strip()

    def set(self, value):
        self._suppress = True
        self.var.set(value)
        self._suppress = False
        self.entry.icursor("end")
        if self.on_change:
            self.on_change()

    # -- matching ---------------------------------------------------------
    def _matches(self, typed):
        q = normalize(typed)
        if not q:
            return []
        starts, word_starts, contains = [], [], []
        for name in self.get_names():
            n = normalize(name)
            if n == q and name.lower() == typed.strip().lower():
                starts.insert(0, name)
            elif n.startswith(q):
                starts.append(name)
            elif any(normalize(w).startswith(q) for w in re.split(r"[\s\-_.()]+", name)):
                word_starts.append(name)
            elif q in n:
                contains.append(name)
        return (starts + word_starts + contains)[:MAX_SUGGESTIONS]

    # -- dropdown ---------------------------------------------------------
    def _on_type(self, *_):
        if self._suppress:
            return
        if self.on_change:
            self.on_change()
        if self.root.focus_get() is not self.entry:
            return
        self.suggestions = self._matches(self.var.get())
        if not self.suggestions or (
            len(self.suggestions) == 1 and self.suggestions[0] == self.var.get().strip()
        ):
            self.hide()
            return
        self._show()

    def _show(self):
        if self.listbox is None:
            self.listbox = tk.Listbox(
                self.root, font=("Segoe UI", 12), activestyle="none",
                bg="#ffffff", fg="#111111", selectbackground="#4c8bf5",
                selectforeground="#ffffff", relief="solid", borderwidth=1,
                highlightthickness=0, exportselection=False,
            )
            self.listbox.bind("<ButtonRelease-1>", self._click)
            self.listbox.bind("<Motion>", self._hover)
        lb = self.listbox
        lb.delete(0, "end")
        for s in self.suggestions:
            lb.insert("end", "  " + s)
        lb.configure(height=len(self.suggestions))

        x = self.entry.winfo_rootx() - self.root.winfo_rootx()
        y = self.entry.winfo_rooty() - self.root.winfo_rooty() + self.entry.winfo_height()
        # Flip above the box if it would run off the bottom of the window
        row_h = 24
        needed = row_h * len(self.suggestions) + 4
        if y + needed > self.root.winfo_height():
            y = self.entry.winfo_rooty() - self.root.winfo_rooty() - needed
        lb.place(x=x, y=y, width=max(self.entry.winfo_width(), 190))
        lb.lift()

    def hide(self):
        if self.listbox is not None:
            self.listbox.place_forget()

    def _visible(self):
        return self.listbox is not None and self.listbox.winfo_ismapped()

    def _focus_out(self):
        if self.root.focus_get() is not self.entry:
            self.hide()

    def _select_index(self, i):
        lb = self.listbox
        lb.selection_clear(0, "end")
        lb.selection_set(i)
        lb.see(i)

    def _current_index(self):
        sel = self.listbox.curselection()
        return sel[0] if sel else -1

    def _move_down(self, _):
        if not self._visible():
            self._on_type()
            return "break"
        i = min(self._current_index() + 1, len(self.suggestions) - 1)
        self._select_index(i)
        return "break"

    def _move_up(self, _):
        if self._visible():
            i = max(self._current_index() - 1, 0)
            self._select_index(i)
        return "break"

    def _pick(self, i):
        if 0 <= i < len(self.suggestions):
            self.set(self.suggestions[i])
        self.hide()

    def _accept(self, _=None):
        if self._visible():
            i = self._current_index()
            self._pick(i if i >= 0 else 0)  # Enter with nothing highlighted takes the top match
        self.entry.tk_focusNext().focus_set()
        return "break"

    def _accept_tab(self, _):
        if self._visible():
            i = self._current_index()
            self._pick(i if i >= 0 else 0)
        self.entry.tk_focusNext().focus_set()
        return "break"

    def _click(self, event):
        i = self.listbox.nearest(event.y)
        self._pick(i)
        self.entry.focus_set()

    def _hover(self, event):
        self._select_index(self.listbox.nearest(event.y))


# ---------------------------------------------------------------------------
# Team slot boxes
# ---------------------------------------------------------------------------
STATUS_CHOICES = (("Healthy", ""), ("Burned", "brn"), ("Paralyzed", "par"), ("Poisoned", "psn"),
                  ("Badly poisoned", "tox"), ("Asleep", "slp"), ("Frozen", "frz"))
BOOST_STATS = (("atk", "Atk"), ("def", "Def"), ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe"))


def new_battle_state():
    # mega: False = still in its base form (hasn't Mega Evolved yet this battle)
    return {"hp": 100, "status": "", "boosts": {s: 0 for s, _ in BOOST_STATS}, "mega": True}


class Slot(tk.Frame):
    def __init__(self, master, root, number, get_names, mine, on_change, on_edit, get_items=None,
                 on_mega=None, on_field=None):
        super().__init__(master, bg=SLOT_DEFAULT, padx=10, pady=4, highlightthickness=0)
        self.status = None
        self.on_change = on_change
        self.custom = None                 # your own set edits (nature, stat points, ability, moves...)
        self.battle = new_battle_state()   # live HP / status / stat boosts
        self.number = tk.Label(self, text=str(number), font=("Segoe UI", 14, "bold"),
                               bg=SLOT_DEFAULT, fg=TEXT, width=2)
        self.number.grid(row=0, column=0, rowspan=3, sticky="n", padx=(0, 8))

        self.entry = AutocompleteEntry(self, root, get_names, on_change=on_change, bg=SLOT_DEFAULT,
                                       font=("Segoe UI", 12), ipady=3)
        self.entry.grid(row=0, column=1, sticky="ew")
        self.columnconfigure(1, weight=1)

        self.item = None
        if mine:
            self.item = AutocompleteEntry(self, root, get_items, on_change=on_change, bg=SLOT_DEFAULT,
                                          font=("Segoe UI", 10), width=15, ipady=5)
            self.item.grid(row=0, column=2, sticky="ew", padx=(6, 0))

        self.edit_btn = tk.Button(self, text="Set", command=lambda: on_edit(self), relief="flat",
                                  font=("Segoe UI", 9, "bold"), padx=8, pady=5, cursor="hand2",
                                  bg="#4a4f5e", fg=TEXT, activebackground="#5a6072", activeforeground=TEXT)
        self.edit_btn.grid(row=0, column=3, sticky="e", padx=(6, 0))

        # Mega Evolve / base form (only shown for Pokemon that can Mega Evolve)
        self.mega_btn = tk.Button(self, text="Mega", command=lambda: on_mega(self), relief="flat",
                                  font=("Segoe UI", 9, "bold"), padx=6, pady=5, cursor="hand2", width=7,
                                  bg=MEGA_ON, fg=TEXT, activebackground=MEGA_ON, activeforeground=TEXT)
        self.mega_btn.grid(row=0, column=5, sticky="e", padx=(6, 0))
        self.mega_btn.grid_remove()
        # On the field right now (for the 2 vs 2 panel)
        self.on_field = False
        self.field_btn = tk.Button(self, text="Field", command=lambda: on_field(self), relief="flat",
                                   font=("Segoe UI", 9, "bold"), padx=6, pady=5, cursor="hand2",
                                   bg="#4a4f5e", fg=TEXT, activebackground="#5a6072", activeforeground=TEXT)
        self.field_btn.grid(row=0, column=6, sticky="e", padx=(6, 0))

        self.compact = False
        self._setline_text = self._hint_text = ""
        self.badge = None
        if mine:
            self.badge = tk.Label(self, text="", width=10, font=("Segoe UI", 10, "bold"),
                                  bg=SLOT_DEFAULT, fg="#ffffff", padx=6, pady=4)
            self.badge.grid(row=0, column=4, sticky="e", padx=(8, 0))

        self.hint = tk.Label(self, text="", font=("Segoe UI", 9), bg=SLOT_DEFAULT,
                             fg=TEXT, anchor="w", justify="left")
        # Wrap long "beats / loses to" notes onto a second line instead of cutting them off
        self.hint.bind("<Configure>", lambda e: self.hint.configure(wraplength=max(e.width - 4, 100)))
        self.hint.grid(row=1, column=1, columnspan=6, sticky="ew", pady=(3, 0))
        self.setline = tk.Label(self, text="", font=("Segoe UI", 8), bg=SLOT_DEFAULT,
                                fg="#dfe3ea", anchor="w", justify="left")
        self.setline.bind("<Configure>", lambda e: self.setline.configure(wraplength=max(e.width - 4, 100)))
        self.setline.grid(row=2, column=1, columnspan=6, sticky="ew")
        self.set_hint("")
        self.set_setline("")
        self._paint()

    def set_hint(self, text):
        """Matchup notes; the row disappears when there's nothing to say."""
        self._hint_text = text
        self._show_line(self.hint, "" if self.compact else text)

    def set_setline(self, text):
        """The set being used (item, ability, nature, moves)."""
        self._setline_text = text
        self._show_line(self.setline, "" if self.compact else text)

    def set_compact(self, on):
        """Compact: hide the notes and set line (makes room for the On the field panel)."""
        if on != self.compact:
            self.compact = on
            self.set_setline(self._setline_text)
            self.set_hint(self._hint_text)

    @staticmethod
    def _show_line(label, text):
        if label.cget("text") != text:
            label.configure(text=text)
        if text:
            label.grid()
        else:
            label.grid_remove()

    def name(self):
        return self.entry.get()

    def item_text(self):
        return self.item.get() if self.item is not None else ""

    def reset_battle(self):
        self.battle = new_battle_state()

    def set_mega(self, can_mega, label=""):
        """Show the Mega button for Pokemon that can Mega Evolve; label is the form in use."""
        if not can_mega:
            self.mega_btn.grid_remove()
            return
        on = self.battle.get("mega", True)
        self.mega_btn.configure(text="Mega" if on else "Base form", bg=MEGA_ON if on else "#4a4f5e",
                                activebackground=MEGA_ON if on else "#5a6072")
        self.mega_btn.grid()

    def set_on_field(self, on):
        self.on_field = on
        self.field_btn.configure(text="On field" if on else "Field", bg=FIELD_ON if on else "#4a4f5e",
                                 activebackground=FIELD_ON if on else "#5a6072")

    def set_status(self, key, badge_text=""):
        if self.status == key and (self.badge is None or self.badge.cget("text") == badge_text):
            return
        self.status = key
        if self.badge is not None:
            self.badge.configure(text=badge_text)
        self._paint()

    def _paint(self):
        color = STATUS_COLORS.get(self.status, SLOT_DEFAULT)
        widgets = [self, self.number, self.hint, self.setline, self.entry]
        if self.item is not None:
            widgets.append(self.item)
        for w in widgets:
            w.configure(bg=color)
        if self.badge is not None:
            # Darker chip on the colored box so the label stands out
            self.badge.configure(bg=_darken(color) if self.badge.cget("text") else color)


def _darken(hex_color, factor=0.72):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (int(r * factor), int(g * factor), int(b * factor))


def _ko_short(result):
    """'OHKO', '2HKO', '44% OHKO' ... for a damage result."""
    if result is None:
        return "no damage"
    n, chance = result.ko_chance()
    if n == 0:
        return "5+ hits"
    label = "OHKO" if n == 1 else "%dHKO" % n
    return label if chance >= 0.9995 else "%d%% %s" % (min(99, max(1, round(chance * 100))), label)


def _pct(result):
    if result is None:
        return "0%"
    lo, hi = result.percent_range()
    return "%.0f-%.0f%%" % (lo, hi)


# ---------------------------------------------------------------------------
# Live battle state for one Pokemon (HP, status, stat boosts)
# ---------------------------------------------------------------------------
class StateBox(tk.Frame):
    def __init__(self, master, title, on_change, on_edit):
        super().__init__(master, bg=SLOT_DEFAULT, padx=10, pady=8)
        self.on_change = on_change
        self.on_edit = on_edit
        self.slot = None
        self._bound = None
        self._loading = False
        self.title = tk.Label(self, text=title, font=("Segoe UI", 10, "bold"), bg=SLOT_DEFAULT,
                              fg=TEXT, anchor="w")
        self.title.grid(row=0, column=0, columnspan=6, sticky="ew")

        spin = dict(width=4, font=("Segoe UI", 10), bg="#ffffff", fg="#111111", relief="flat",
                    buttonbackground="#4a4f5e", justify="center")
        tk.Label(self, text="HP %", bg=SLOT_DEFAULT, fg=MUTED, font=("Segoe UI", 9)).grid(
            row=1, column=0, sticky="w", pady=(6, 0))
        self.hp = tk.StringVar(value="100")
        tk.Spinbox(self, from_=0, to=100, increment=5, textvariable=self.hp, **spin).grid(
            row=1, column=1, sticky="w", pady=(6, 0))
        tk.Label(self, text="Status", bg=SLOT_DEFAULT, fg=MUTED, font=("Segoe UI", 9)).grid(
            row=1, column=2, sticky="e", pady=(6, 0), padx=(10, 4))
        self.status = tk.StringVar(value=STATUS_CHOICES[0][0])
        om = tk.OptionMenu(self, self.status, *[c[0] for c in STATUS_CHOICES])
        om.configure(relief="flat", font=("Segoe UI", 9), bg="#4a4f5e", fg=TEXT, highlightthickness=0,
                     activebackground="#5a6072", activeforeground=TEXT, width=12)
        om.grid(row=1, column=3, columnspan=3, sticky="w", pady=(6, 0))

        self.boosts = {}
        for col, (key, label) in enumerate(BOOST_STATS):
            tk.Label(self, text=label, bg=SLOT_DEFAULT, fg=MUTED, font=("Segoe UI", 9)).grid(
                row=2, column=col, pady=(8, 0))
            var = tk.StringVar(value="0")
            tk.Spinbox(self, from_=-6, to=6, textvariable=var, **spin).grid(row=3, column=col, padx=2)
            self.boosts[key] = var

        btns = tk.Frame(self, bg=SLOT_DEFAULT)
        btns.grid(row=4, column=0, columnspan=6, sticky="ew", pady=(8, 0))
        b = dict(relief="flat", font=("Segoe UI", 9, "bold"), padx=8, pady=3, cursor="hand2",
                 bg="#4a4f5e", fg=TEXT, activebackground="#5a6072", activeforeground=TEXT)
        tk.Button(btns, text="Edit set (moves, item...)", command=self._edit, **b).pack(side="left")
        tk.Button(btns, text="Reset HP / boosts", command=self._reset, **b).pack(side="left", padx=6)

        for var in [self.hp, self.status] + list(self.boosts.values()):
            var.trace_add("write", lambda *_: self._changed())
        self.slot = 0  # force the first load
        self.bind_slot(None, title)

    def bind_slot(self, slot, title):
        self.title.configure(text=title)
        st = slot.battle if slot else None
        if slot is self.slot and st is self._bound:
            return  # same Pokemon - don't overwrite what you're typing
        self.slot, self._bound = slot, st
        st = st or new_battle_state()
        self._loading = True
        self.hp.set(str(st["hp"]))
        self.status.set(next(c[0] for c in STATUS_CHOICES if c[1] == st["status"]))
        for k, var in self.boosts.items():
            var.set(str(st["boosts"].get(k, 0)))
        self._loading = False

    @staticmethod
    def _int(text, lo, hi, default):
        try:
            return max(lo, min(hi, int(float(text))))
        except ValueError:
            return default

    def _changed(self):
        if self._loading or self.slot is None:
            return
        st = self.slot.battle
        st["hp"] = self._int(self.hp.get(), 0, 100, st["hp"])
        st["status"] = dict(STATUS_CHOICES).get(self.status.get(), "")
        for k, var in self.boosts.items():
            st["boosts"][k] = self._int(var.get(), -6, 6, st["boosts"].get(k, 0))
        self.on_change()

    def _reset(self):
        if self.slot is not None:
            self.slot.reset_battle()
            self.on_change()

    def _edit(self):
        if self.slot is not None:
            self.on_edit(self.slot)


# ---------------------------------------------------------------------------
# Set editor (nature, stat points, ability, item, moves)
# ---------------------------------------------------------------------------
class SetDialog(tk.Toplevel):
    def __init__(self, app, slot, mine):
        super().__init__(app)
        self.app, self.slot, self.mine = app, slot, mine
        calc = app.calc
        self.species = calc.species_name(slot.name())
        base = calc.default_set(self.species, app.doubles())
        self.base = base
        cur = app.effective_set(slot, mine)
        self.title(("Your " if mine else "Their ") + self.species + " - set")
        self.configure(bg=PANEL, padx=16, pady=12)
        self.resizable(False, False)
        self.transient(app)

        lab = dict(bg=PANEL, fg=TEXT, font=("Segoe UI", 10))
        tk.Label(self, text=self.species, bg=PANEL, fg=TEXT, font=("Segoe UI", 14, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w")
        tk.Label(self, text="Default: " + base["source"] +
                 ("" if mine else "  (assumed - change anything you see in battle)"),
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=1, column=0, columnspan=4, sticky="w",
                                                                 pady=(0, 10))

        def labelled(row, text):
            tk.Label(self, text=text, **lab).grid(row=row, column=0, sticky="w", pady=3)

        labelled(2, "Item")
        self.item = ttk.Combobox(self, values=[""] + calc.items, width=28)
        self.item.set(cur["item"])
        self.item.grid(row=2, column=1, columnspan=3, sticky="w")

        labelled(3, "Ability")
        abil = sorted(set(calc.abilities) | {cur["ability"]})
        self.ability = ttk.Combobox(self, values=abil, width=28)
        self.ability.set(cur["ability"])
        self.ability.grid(row=3, column=1, columnspan=3, sticky="w")

        labelled(4, "Nature")
        self._nature_labels = {}
        for n, (plus, minus) in sorted(calc.natures.items()):
            txt = n if plus == minus else "%s  (+%s, -%s)" % (n, dc.STAT_LABEL[plus], dc.STAT_LABEL[minus])
            self._nature_labels[txt] = n
        self.nature = ttk.Combobox(self, values=list(self._nature_labels), width=28, state="readonly")
        self.nature.set(next((t for t, n in self._nature_labels.items() if n == cur["nature"]), "Serious"))
        self.nature.grid(row=4, column=1, columnspan=3, sticky="w")
        self.nature.bind("<<ComboboxSelected>>", lambda e: self._update_stats())

        tk.Label(self, text="Stat points (max %d each, %d total)" % (dc.MAX_SP_PER_STAT, dc.MAX_SP_TOTAL),
                 **lab).grid(row=5, column=0, columnspan=4, sticky="w", pady=(10, 2))
        self.sps, self.stat_labels = {}, {}
        for i, s in enumerate(dc.STATS):
            r = 6 + i
            tk.Label(self, text=dc.STAT_LABEL[s], **lab).grid(row=r, column=0, sticky="w")
            var = tk.StringVar(value=str(cur["sps"].get(s, 0)))
            tk.Spinbox(self, from_=0, to=dc.MAX_SP_PER_STAT, textvariable=var, width=5,
                       font=("Segoe UI", 10)).grid(row=r, column=1, sticky="w")
            var.trace_add("write", lambda *_: self._update_stats())
            self.sps[s] = var
            self.stat_labels[s] = tk.Label(self, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 10))
            self.stat_labels[s].grid(row=r, column=2, sticky="w", padx=8)
        self.total = tk.Label(self, text="", **lab)
        self.total.grid(row=12, column=1, columnspan=3, sticky="w")

        tk.Label(self, text="Moves", **lab).grid(row=13, column=0, sticky="w", pady=(10, 2))
        learn = calc.learnset_names(self.species)
        self.moves = []
        for i in range(4):
            cb = ttk.Combobox(self, values=[""] + learn, width=28)
            cb.set(cur["moves"][i] if i < len(cur["moves"]) else "")
            cb.grid(row=14 + i, column=1, columnspan=3, sticky="w", pady=2)
            self.moves.append(cb)

        bar = tk.Frame(self, bg=PANEL)
        bar.grid(row=18, column=0, columnspan=4, sticky="ew", pady=(14, 0))
        b = dict(relief="flat", font=("Segoe UI", 10, "bold"), padx=12, pady=4, cursor="hand2",
                 fg=TEXT, activeforeground=TEXT)
        tk.Button(bar, text="Save", command=self._save, bg=STATUS_COLORS["bring"],
                  activebackground="#3cb862", **b).pack(side="left")
        tk.Button(bar, text="Reset to default set", command=self._reset, bg="#4a4f5e",
                  activebackground="#5a6072", **b).pack(side="left", padx=8)
        tk.Button(bar, text="Cancel", command=self.destroy, bg="#4a4f5e",
                  activebackground="#5a6072", **b).pack(side="left")
        self._update_stats()
        self.update_idletasks()  # open centered over the main window
        x = app.winfo_rootx() + (app.winfo_width() - self.winfo_reqwidth()) // 2
        y = app.winfo_rooty() + max(0, (app.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry("+%d+%d" % (max(0, x), max(0, y)))
        self.grab_set()
        self.item.focus_set()

    def _read_sps(self):
        out = {}
        for s, var in self.sps.items():
            try:
                out[s] = max(0, min(dc.MAX_SP_PER_STAT, int(var.get() or 0)))
            except ValueError:
                out[s] = 0
        return out

    def _update_stats(self):
        sps = self._read_sps()
        try:
            p = dc.Pokemon(self.app.calc, self.species, self._nature_labels.get(self.nature.get(), "Serious"),
                           sps, "", "")
            for s in dc.STATS:
                self.stat_labels[s].configure(text="= %d" % p.raw_stats[s])
        except Exception:
            pass
        total = sum(sps.values())
        self.total.configure(text="Total: %d / %d" % (total, dc.MAX_SP_TOTAL),
                             fg=STATUS_COLORS["leave"] if total > dc.MAX_SP_TOTAL else MUTED)

    def _save(self):
        calc = self.app.calc
        item_txt = self.item.get().strip()
        custom = {
            "nature": self._nature_labels.get(self.nature.get(), "Serious"),
            "sps": self._read_sps(),
            "ability": calc.ability_name(self.ability.get()) or self.ability.get().strip(),
            "moves": [calc.move_name(c.get()) or c.get().strip() for c in self.moves if c.get().strip()],
        }
        if self.mine:
            self.slot.item.set(calc.item_name(item_txt) or item_txt)
        else:
            custom["item"] = calc.item_name(item_txt) or item_txt
        self.slot.custom = custom
        self.destroy()
        self.app.schedule()

    def _reset(self):
        self.slot.custom = None
        if self.mine:
            self.slot.item.set("")
        self.destroy()
        self.app.schedule()


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        # As tall as needed, but never taller than the screen (leave room for the taskbar)
        height = min(900, self.winfo_screenheight() - 80)
        self.geometry(f"1280x{height}")
        self.minsize(1100, 640)
        self.calc = None
        self.db = None
        self.calc_error = ""
        try:
            self.calc = dc.Data(dc.bundled_path(CALC_DATA))
        except Exception as e:
            self.calc_error = str(e)
        self._names = []
        self._duels = {}
        self._mons = ([None] * 6, [None] * 6)
        self._pending = None
        self.sel = (0, 0)
        self._lead_note = ""
        self._bring_chance = {}
        self._syn_cache = {}

        self.team_store = TeamStore(os.path.join(DATA_DIR, "teams.json"))
        self._build_toolbar()
        self._build_field_bar()
        self._build_tabs()
        self._load_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._watch_stamp = None
        self.after(50, self._initial_load)
        self.after(WATCH_INTERVAL_MS, self._watch_file)

    # -- layout -----------------------------------------------------------
    BTN = dict(relief="flat", font=("Segoe UI", 10, "bold"), padx=12, pady=5,
               cursor="hand2", bg="#3d4250", fg=TEXT, activebackground="#4c5262",
               activeforeground=TEXT)

    def _build_toolbar(self):
        bar = tk.Frame(self, bg=BG, padx=16, pady=10)
        bar.pack(fill="x")
        btn = self.BTN
        self.tab_buttons = {}
        for key, text in (("team", "Team Preview"), ("damage", "Damage Calc"), ("builder", "Team Builder"),
                          ("data", "Data")):
            b = tk.Button(bar, text=text, command=lambda k=key: self.show_tab(k), **btn)
            b.pack(side="left", padx=(0, 4))
            self.tab_buttons[key] = b
        tk.Frame(bar, bg=BG, width=20).pack(side="left")
        tk.Button(bar, text="New battle", command=self.clear_opponent, **btn).pack(side="left", padx=8)
        tk.Button(bar, text="Clear all", command=self.clear_all, **btn).pack(side="left")
        tk.Label(bar, text="Bring:", bg=BG, fg=TEXT, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(24, 6))
        self.bring_var = tk.StringVar(value=BRING_OPTIONS[0])
        menu = tk.OptionMenu(bar, self.bring_var, *BRING_OPTIONS, command=lambda _: self.schedule())
        menu.configure(relief="flat", font=("Segoe UI", 10), bg="#3d4250", fg=TEXT,
                       activebackground="#4c5262", activeforeground=TEXT, highlightthickness=0,
                       cursor="hand2")
        menu["menu"].configure(font=("Segoe UI", 10))
        menu.pack(side="left")
        self.file_label = tk.Label(self, text="Loading data…", bg=BG, fg=MUTED,
                                   font=("Segoe UI", 9), anchor="w", padx=16)
        self.file_label.pack(fill="x", pady=(0, 4))

    def _build_field_bar(self):
        """Weather, terrain and side conditions - change them as the battle goes on."""
        bar = tk.Frame(self, bg=PANEL, padx=12, pady=6)
        bar.pack(fill="x", padx=16, pady=(0, 6))
        self.field_bar = bar
        lab = dict(bg=PANEL, fg=TEXT, font=("Segoe UI", 9, "bold"))
        om = dict(relief="flat", font=("Segoe UI", 9), bg="#4a4f5e", fg=TEXT, highlightthickness=0,
                  activebackground="#5a6072", activeforeground=TEXT, cursor="hand2")
        chk = dict(bg=PANEL, fg=TEXT, selectcolor="#4a4f5e", activebackground=PANEL,
                   activeforeground=TEXT, font=("Segoe UI", 9), cursor="hand2", highlightthickness=0)

        row1 = tk.Frame(bar, bg=PANEL)
        row1.pack(fill="x")
        tk.Label(row1, text="Weather", **lab).pack(side="left")
        self.weather = tk.StringVar(value="None")
        w = tk.OptionMenu(row1, self.weather, *dc.WEATHERS, command=lambda _: self.schedule())
        w.configure(width=6, **om)
        w.pack(side="left", padx=(4, 14))
        tk.Label(row1, text="Terrain", **lab).pack(side="left")
        self.terrain = tk.StringVar(value="None")
        t = tk.OptionMenu(row1, self.terrain, *dc.TERRAINS, command=lambda _: self.schedule())
        t.configure(width=8, **om)
        t.pack(side="left", padx=(4, 14))
        self.trick_room = tk.BooleanVar(value=False)
        tk.Checkbutton(row1, text="Trick Room", variable=self.trick_room, command=self.schedule,
                       **chk).pack(side="left")
        tk.Button(row1, text="Reset field", command=self.reset_field, **dict(self.BTN, pady=2,
                  font=("Segoe UI", 9, "bold"))).pack(side="right")
        self.field_note = tk.Label(row1, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        self.field_note.pack(side="left", padx=14)

        self.side_vars = ({}, {})
        row = tk.Frame(bar, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        for which, title in ((0, "Your side:"), (1, "Their side:")):
            tk.Label(row, text=title, anchor="w", **lab).pack(side="left", padx=(0 if which == 0 else 24, 4))
            for key, text in SIDE_CONDITIONS:
                var = tk.BooleanVar(value=False)
                tk.Checkbutton(row, text=SIDE_SHORT.get(key, text), variable=var, command=self.schedule,
                               **chk).pack(side="left", padx=(0, 2))
                self.side_vars[which][key] = var

    def _build_tabs(self):
        self.pages = {}
        self.pages["team"] = self._build_team_page()
        self.pages["damage"] = self._build_damage_page()
        self.pages["builder"] = BuilderPage(self, self)
        self.pages["data"] = DataPage(self, self)
        self.show_tab("team")

    def show_tab(self, key):
        for k, page in self.pages.items():
            page.pack_forget()
            self.tab_buttons[k].configure(bg="#3d4250" if k != key else "#4c8bf5")
        # the battle field bar only matters on the battle tabs
        if key in BATTLE_TABS:
            if not self.field_bar.winfo_ismapped():
                self.field_bar.pack(fill="x", padx=16, pady=(0, 6))
        else:
            self.field_bar.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.tab = key
        if key == "builder":
            self.update_idletasks()
            self.pages["builder"].refresh()

    def _build_team_page(self):
        page = tk.Frame(self, bg=BG)
        body = tk.Frame(page, bg=BG, padx=16, pady=2)
        body.pack(fill="both", expand=True)
        self.team_body = body
        body.columnconfigure(0, weight=1, uniform="col")
        body.columnconfigure(1, weight=1, uniform="col")

        self.my_slots, self.opp_slots = [], []
        for col, (title, slots, mine) in enumerate(
            (("My Team", self.my_slots, True), ("Opponent", self.opp_slots, False))
        ):
            panel = tk.Frame(body, bg=PANEL, padx=12, pady=8)
            panel.grid(row=0, column=col, sticky="nsew", padx=(0, 8) if col == 0 else (8, 0))
            head = tk.Frame(panel, bg=PANEL)
            head.pack(fill="x")
            tk.Label(head, text=title, font=("Segoe UI", 16, "bold"), bg=PANEL,
                     fg=TEXT, anchor="w").pack(side="left")
            tk.Label(head, text=("Pokémon  ·  held item (blank = Smogon's)" if mine
                                 else "Pokémon  ·  Set = what you've seen (item, moves...)"),
                     font=("Segoe UI", 9), bg=PANEL, fg=MUTED).pack(side="right")
            banner = tk.Label(panel, text="", font=("Segoe UI", 11, "bold"), bg=PANEL,
                              fg=TEXT if col == 0 else MUTED, anchor="w", justify="left")
            banner.pack(fill="x", pady=(2, 4))
            banner.bind("<Configure>", lambda e, b=banner: b.configure(wraplength=max(e.width - 4, 200)))
            if col == 0:
                self.banner = banner
            else:
                self.opp_banner = banner
                banner.configure(text="Enter their 6 Pokémon here", font=("Segoe UI", 10))
            for i in range(6):
                s = Slot(panel, self, i + 1, lambda: self._names, mine, self.schedule,
                         self.edit_set, get_items=lambda: self.calc.items if self.calc else [],
                         on_mega=self.toggle_mega, on_field=self.toggle_field)
                s.pack(fill="x", pady=2)
                slots.append(s)
        body.rowconfigure(0, weight=1)

        # The Pokemon on the field right now: their matchups and who moves first
        self.field_panel = tk.Frame(page, bg=PANEL, padx=12, pady=8)
        self.field_panel_page = page
        self.on_field = ([], [])  # slot indexes, oldest first

        legend = tk.Frame(page, bg=BG, padx=16, pady=6)
        self.legend = legend
        legend.pack(fill="x")
        for key, meaning in (("bring", "Bring (LEAD / BACK = order)"), ("neutral", "Bench (even matchups)"),
                             ("leave", "Leave (unfavored)")):
            tk.Label(legend, text="  ", bg=STATUS_COLORS[key]).pack(side="left", padx=(0, 4))
            tk.Label(legend, text=meaning, bg=BG, fg=MUTED,
                     font=("Segoe UI", 9)).pack(side="left", padx=(0, 16))
        tk.Label(legend, text="Field = on the field now (2 vs 2 panel) · Mega = toggle Mega form · "
                              "Type to search, Enter or Tab to pick",
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="right")
        return page

    def _build_damage_page(self):
        page = tk.Frame(self, bg=BG, padx=16, pady=2)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)

        grid = tk.Frame(page, bg=PANEL, padx=10, pady=10)
        grid.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.calc_msg = tk.Label(grid, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w",
                                 justify="left")
        self.calc_msg.grid(row=0, column=0, columnspan=7, sticky="ew", pady=(0, 6))
        self.calc_msg.bind("<Configure>", lambda e: self.calc_msg.configure(wraplength=max(e.width - 4, 200)))
        tk.Label(grid, text="You  vs.  Them", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="nsew")
        for c in range(7):
            grid.columnconfigure(c, weight=1, uniform="dmg")
        self.col_heads, self.row_heads, self.cells = [], [], {}
        for j in range(6):
            h = tk.Label(grid, text="", bg=PANEL, fg=TEXT, font=("Segoe UI", 9, "bold"), justify="center",
                         wraplength=120)
            h.grid(row=1, column=j + 1, sticky="nsew", padx=2, pady=2)
            h.bind("<Button-1>", lambda e, j=j: self.select(self.sel[0], j))
            self.col_heads.append(h)
        for i in range(6):
            grid.rowconfigure(i + 2, weight=1)
            h = tk.Label(grid, text="", bg=PANEL, fg=TEXT, font=("Segoe UI", 9, "bold"), justify="left",
                         anchor="w", wraplength=110)
            h.grid(row=i + 2, column=0, sticky="nsew", padx=2, pady=2)
            h.bind("<Button-1>", lambda e, i=i: self.select(i, self.sel[1]))
            self.row_heads.append(h)
            for j in range(6):
                cell = tk.Frame(grid, bg=SLOT_DEFAULT, highlightthickness=2, highlightbackground=PANEL,
                                cursor="hand2")
                cell.grid(row=i + 2, column=j + 1, sticky="nsew", padx=2, pady=2)
                top = tk.Label(cell, text="", bg=SLOT_DEFAULT, fg=TEXT, font=("Segoe UI", 8, "bold"),
                               justify="center")
                bot = tk.Label(cell, text="", bg=SLOT_DEFAULT, fg="#e6e6e6", font=("Segoe UI", 8),
                               justify="center")
                top.pack(expand=True, fill="both", pady=(4, 0))
                bot.pack(expand=True, fill="both", pady=(0, 4))
                for w in (cell, top, bot):
                    w.bind("<Button-1>", lambda e, i=i, j=j: self.select(i, j))
                self.cells[(i, j)] = (cell, top, bot)

        side = tk.Frame(page, bg=PANEL, padx=10, pady=10, width=390)
        side.grid(row=0, column=1, sticky="nsew")
        side.grid_propagate(False)
        side.columnconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)
        self.detail_title = tk.Label(side, text="", bg=PANEL, fg=TEXT, font=("Segoe UI", 12, "bold"),
                                     anchor="w")
        self.detail_title.grid(row=0, column=0, sticky="ew")
        self.detail = tk.Text(side, bg=PANEL, fg=TEXT, font=("Segoe UI", 9), relief="flat", wrap="word",
                              height=10, highlightthickness=0, cursor="arrow", padx=2)
        self.detail.grid(row=1, column=0, sticky="nsew", pady=(4, 6))
        self.detail.tag_configure("h", font=("Segoe UI", 10, "bold"), spacing1=6)
        self.detail.tag_configure("good", foreground="#6fdc8c")
        self.detail.tag_configure("bad", foreground="#ff7b7b")
        self.detail.tag_configure("muted", foreground=MUTED)
        self.detail.configure(state="disabled")
        self.my_box = StateBox(side, "Your Pokémon", self.schedule, self.edit_set)
        self.my_box.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.opp_box = StateBox(side, "Their Pokémon", self.schedule, self.edit_set)
        self.opp_box.grid(row=3, column=0, sticky="ew")
        return page

    # -- database -----------------------------------------------------------
    @property
    def db_path(self):
        return os.path.join(DATA_DIR, DB_FILE)

    def _initial_load(self):
        """Use the database in Documents/Champions Team Planner (copying the built-in one there
        the first time, so it's easy to find, back up and edit)."""
        builtin = dc.bundled_path(DB_FILE)
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            if not os.path.isfile(self.db_path) and os.path.isfile(builtin):
                shutil.copyfile(builtin, self.db_path)
        except OSError as e:
            messagebox.showerror(APP_TITLE, "Couldn't create the data folder:\n%s\n\n%s" % (DATA_DIR, e))
        path = self.db_path if os.path.isfile(self.db_path) else builtin
        self.load_db(path)

    def reset_db(self):
        """Replace your database with the one that shipped with the app."""
        builtin = dc.bundled_path(DB_FILE)
        if self.db is not None:
            self.db.close()
            self.db = None
        shutil.copyfile(builtin, self.db_path)
        self.load_db(self.db_path)

    @staticmethod
    def _stamp(path):
        st = os.stat(path)
        return (st.st_mtime, st.st_size)

    def load_db(self, path, quiet=False):
        try:
            stamp = self._stamp(path)
            if self.db is not None and self.db.path == path:
                self.db.reload()
            else:
                if self.db is not None:
                    self.db.close()
                self.db = database.Database(path)
            if self.calc:
                self.calc = dc.Data(dc.bundled_path(CALC_DATA))  # fresh copy, then the DB's stats/sets on top
                self.db.apply_to(self.calc)
        except Exception as e:
            if quiet:
                self.file_label.configure(text="champions.db is busy (being edited?) - retrying…")
                return
            messagebox.showerror(APP_TITLE, "Couldn't open the database:\n%s\n\n%s" % (path, e))
            return
        self._watch_stamp = stamp
        meta = self.db.meta
        usage = meta.get("usage_doubles", "?").split(" ")[0]
        self.file_label.configure(
            text="Data: %s · %d Pokémon · Smogon usage %s · matchups built %s · updated %s" % (
                path, len(self.db.pokemon), usage, meta.get("matchups_doubles", "?"),
                time.strftime("%I:%M:%S %p").lstrip("0")))
        self._refresh_names()
        self.pages["data"].refresh()
        self.recalc()

    def _watch_file(self):
        """Reload the database automatically when another program (e.g. DB Browser) saves it."""
        try:
            if self.db is not None:
                try:
                    stamp = self._stamp(self.db.path)
                except OSError:
                    stamp = None
                if stamp is not None and stamp != self._watch_stamp:
                    self.load_db(self.db.path, quiet=True)
        finally:
            self.after(WATCH_INTERVAL_MS, self._watch_file)

    def db_changed(self):
        """Called after an edit inside the app."""
        try:
            self._watch_stamp = self._stamp(self.db.path)
        except OSError:
            pass
        self.db.reload()
        if self.calc:
            self.calc = dc.Data(dc.bundled_path(CALC_DATA))
            self.db.apply_to(self.calc)
        self._refresh_names()
        self.recalc()

    def fmt(self):
        return "doubles" if self.doubles() else "singles"

    def species(self, name):
        """Calc/database species for a typed name."""
        if not name:
            return None
        return (self.calc.species_name(name) if self.calc else None) or (self.db.resolve(name) if self.db else None)

    def _refresh_names(self):
        """Search list: every Pokemon in the sheet, plus any the damage calc knows that the sheet doesn't."""
        names = list(self.db.names) if self.db else []
        if self.calc:
            covered = {self.calc.species_name(n) for n in names}
            names += [n for n in self.calc.species if n not in covered]
        seen, out = set(), []
        for n in names:
            if normalize(n) not in seen:
                seen.add(normalize(n))
                out.append(n)
        self._names = sorted(out, key=lambda s: s.lower())

    # -- damage calc --------------------------------------------------------
    def doubles(self):
        return self._bring_count() >= 4

    def _bring_count(self):
        return int(self.bring_var.get().split()[0])

    def effective_set(self, slot, mine):
        """The set used for a slot: your edits / typed item on top of the default (Smogon) set."""
        species = self.calc.species_name(slot.name())
        base = self.calc.default_set(species, self.doubles())
        c = slot.custom or {}
        typed_item = slot.item_text() if mine else ""
        if mine:
            item = self.calc.item_name(typed_item) or typed_item or base["item"]
        else:
            item = c["item"] if "item" in c else base["item"]
        moves = [m for m in (c.get("moves") or []) if m] or base["moves"]
        sps = c.get("sps") or base["sps"]
        return {"species": species, "nature": c.get("nature") or base["nature"], "sps": sps,
                "ability": c.get("ability") or base["ability"], "item": item or "",
                "moves": [m for m in moves if m in self.calc.moves], "source": base["source"],
                "edited": bool(c), "item_assumed": mine and not typed_item, "base_item": base["item"],
                "base_species": self.calc.species[species].get("baseSpecies") or species}

    def _build_mon(self, slot, mine, fresh=False):
        """The Pokemon for a box. fresh=True ignores live HP / status / boosts (team analysis)."""
        if not self.calc or not slot.name():
            return None
        species = self.calc.species_name(slot.name())
        if not species:
            return None
        st = self.effective_set(slot, mine)
        b = new_battle_state() if fresh else slot.battle
        st["can_mega"] = "-Mega" in species or bool(self.calc.mega_form(species, st["item"]))
        st["mega_off"] = st["can_mega"] and not b.get("mega", True)
        ability = st["ability"]
        if st["mega_off"] and "-Mega" in species:
            # still in its base form: same set, the base Pokemon's stats, types and ability
            species = st["base_species"]
            abilities = self.calc.species.get(species, {}).get("abilities", {})
            if ability not in abilities.values():
                ability = abilities.get("0", "")
        poke = dc.Pokemon(self.calc, species, st["nature"], st["sps"], ability, st["item"],
                          boosts=b["boosts"], status=b["status"], hp_percent=b["hp"],
                          mega=not st["mega_off"])
        st["poke"] = poke
        return st

    def _field(self):
        sides = [dc.Side(**{k: v.get() for k, v in vars_.items()}) for vars_ in self.side_vars]
        return dc.Field(self.doubles(), self.weather.get(), self.terrain.get(), sides[0], sides[1],
                        self.trick_room.get())

    def _duel(self, me, opp, field):
        return dc.duel(self.calc, me["poke"], me["moves"], opp["poke"], opp["moves"], field)

    def schedule(self, *_):
        """Recalculate shortly (so typing a name doesn't recalc on every key)."""
        if self._pending is not None:
            self.after_cancel(self._pending)
        self._pending = self.after(120, self.recalc)

    def recalc(self):
        self._pending = None
        my = [self._build_mon(s, True) for s in self.my_slots]
        th = [self._build_mon(s, False) for s in self.opp_slots]
        self._mons = (my, th)
        self._duels = {}
        self._syn_cache = {}
        self._sync_field()
        if self.calc:
            field = self._field()
            for i, a in enumerate(my):
                for j, b in enumerate(th):
                    if a and b:
                        try:
                            self._duels[(i, j)] = self._duel(a, b, field)
                        except Exception:
                            pass
        for slots, mons, mine in ((self.my_slots, my, True), (self.opp_slots, th, False)):
            for slot, m in zip(slots, mons):
                self._set_line(slot, m, mine)
        self._update_field_note()
        self._update_prediction()
        self._update_preview()
        self._update_field_panel()
        self._update_damage_page()
        if "builder" in self.pages:
            self.pages["builder"].schedule()

    def _set_line(self, slot, m, mine):
        if slot.item is not None:
            slot.item.set_placeholder(("item: " + m["base_item"]) if m and m["base_item"] else "item")
        slot.set_mega(bool(m and m["can_mega"]))
        if not slot.name():
            slot.set_setline("")
            return
        if m is None:
            slot.set_setline("Not in the damage calc - using the matchup sheet only"
                                   if self.calc else "")
            return
        b = slot.battle
        state = []
        if b["hp"] < 100:
            state.append("%d%% HP" % b["hp"])
        if b["status"]:
            state.append(dict((v, k) for k, v in STATUS_CHOICES)[b["status"]])
        boosts = ["%+d %s" % (v, dict(BOOST_STATS)[k]) for k, v in b["boosts"].items() if v]
        state += boosts
        who = m["poke"].name
        lead = ("" if who == slot.name() else who + " · ")
        if m["mega_off"]:
            lead = who + " (base form, not Mega Evolved yet) · "
        item = m["item"] or "no item"
        if mine:
            text = "%s%s · %s · %s · %s" % (lead, item, m["poke"].ability, m["nature"], " / ".join(m["moves"]))
        else:
            text = "%sAssumed: %s · %s · %s · %s" % (lead, item, m["poke"].ability, m["nature"],
                                                    " / ".join(m["moves"]))
        if state:
            text += "   [" + ", ".join(state) + "]"
        slot.set_setline(text)

    def _update_field_note(self):
        bits = []
        if self.weather.get() != "None":
            bits.append(self.weather.get())
        if self.terrain.get() != "None":
            bits.append(self.terrain.get() + " Terrain")
        if self.trick_room.get():
            bits.append("Trick Room")
        for which, who in ((0, "you"), (1, "them")):
            on = [t for k, t in SIDE_CONDITIONS if self.side_vars[which][k].get()]
            if on:
                bits.append(who + ": " + ", ".join(on))
        mode = "Doubles" if self.doubles() else "Singles"
        self.field_note.configure(text=mode + " calc" + (" · " + " · ".join(bits) if bits else ""))

    # -- recommendations ----------------------------------------------------
    def _score(self, i, j):
        """My slot i vs their slot j: from the damage calc when possible, else the matchup sheet."""
        d = self._duels.get((i, j))
        if d is not None:
            return d["score"]
        if self.db is None:
            return None
        a, b = self.species(self.my_slots[i].name()), self.species(self.opp_slots[j].name())
        return self.db.score(a, b, self.fmt())

    def _live_opponents(self):
        """Their Pokemon that are entered and not fainted."""
        return [j for j, s in enumerate(self.opp_slots) if s.name() and s.battle["hp"] > 0]

    def _update_preview(self):
        """Re-rank my team against the opponent every time anything changes."""
        opps = self._live_opponents()
        rows = []
        for i, slot in enumerate(self.my_slots):
            name = slot.name()
            if not name:
                slot.set_hint("")
                continue
            total, known, good, bad, fine = 0.0, 0, [], [], 0.0
            for j in opps:
                s = self._score(i, j)
                if s is None:
                    continue
                known += 1
                total += s
                if self.db is not None:
                    fine += self.db.net(self.species(name), self.species(self.opp_slots[j].name()), self.fmt())
                label = self.opp_slots[j].name()
                d = self._duels.get((i, j))
                if d and s > 0.25:
                    label += " (%s)" % _ko_short(d["mine"])
                elif d and s < -0.25:
                    label += " (%s)" % _ko_short(d["theirs"])
                elif not d and abs(s) >= 2:
                    label += " (strongly)"
                if s > 0.25:
                    good.append(label)
                elif s < -0.25:
                    bad.append(label)
            text = ""
            if known:
                parts = []
                if good:
                    parts.append("beats " + ", ".join(good))
                if bad:
                    parts.append("loses to " + ", ".join(bad))
                text = "%+.1f  ·  %s" % (total, "; ".join(parts) or "even matchups")
            elif opps:
                text = "no damage calc or sheet data vs. this opponent"
            slot.set_hint(text)
            rows.append((i, name, total, known, len(good), len(bad), fine))

        have_data = any(r[3] for r in rows)
        if not opps or not have_data:
            for slot in self.my_slots:
                slot.set_status(None, "")
            if not rows:
                msg = "Enter your 6 Pokémon below"
            elif not opps:
                msg = "Enter the opponent's team → I'll pick who to bring"
            else:
                msg = "No matchup data for these Pokémon yet"
            self.banner.configure(text=msg, fg=MUTED)
            return

        # Best total score first; ties go to the matchup sheet's finer score,
        # then more wins, then fewer losses, then team order
        ranked = sorted(rows, key=lambda r: (-round(r[2], 6), -round(r[6], 6), -r[4], r[5], r[0]))
        n = self._bring_count()
        picks = ranked[:n]
        order = self._battle_order([r[0] for r in picks], opps)
        leads = 2 if n >= 4 else 1
        pos_of = {i: order.index(i) for i in order}

        for i, slot in enumerate(self.my_slots):
            row = next((r for r in rows if r[0] == i), None)
            if row is None:
                slot.set_status(None, "")
            elif i in pos_of:
                pos = pos_of[i]
                if leads == 2:
                    label = ("LEAD  %d" if pos < 2 else "BACK  %d") % (pos + 1)
                else:
                    label = "LEAD" if pos == 0 else ("2nd", "3rd", "4th", "5th", "6th")[pos - 1]
                slot.set_status("bring", label)
            elif row[2] < 0:
                slot.set_status("leave", "LEAVE")
            else:
                slot.set_status("neutral", "BENCH")

        names = [self.my_slots[i].name() for i in order]
        if leads == 2:
            text = "Lead:  %s  +  %s" % (names[0], names[1]) if len(names) > 1 else "Lead:  " + names[0]
            if len(names) > 2:
                text += "      Back:  " + ",  ".join(names[2:])
            if self._lead_note:
                text += "\nTogether: " + self._lead_note
        else:
            text = "Lead:  " + names[0]
            if len(names) > 1:
                text += "      then  " + ",  ".join(names[1:])
        self.banner.configure(text=text, fg=STATUS_COLORS["bring"])

    def _synergy(self, a, b):
        """Lead-pair synergy of my slots a and b: (points, reasons)."""
        my = self._mons[0]
        if not self.calc or my[a] is None or my[b] is None:
            return 0.0, []
        key = (a, b, id(my[a]), id(my[b]))
        hit = self._syn_cache.get(key)
        if hit is None:
            hit = battle.pair_synergy(self.calc, my[a]["poke"], my[a]["moves"], my[b]["poke"], my[b]["moves"])
            self._syn_cache[key] = hit
        return hit

    def _opp_weight(self, j):
        """How much their slot j matters when picking leads: how likely they bring it (1 ... 2.9)."""
        p = self._bring_chance.get(j)
        if p is not None:
            return 1.0 + 2.0 * p
        return self.db.threat_weight(self.species(self.opp_slots[j].name()), self.fmt()) if self.db else 1.0

    def _update_prediction(self):
        """Given their 6, which ones they'll most likely bring (usage x how well it does vs my team)."""
        self._bring_chance = {}
        entered = [j for j, s in enumerate(self.opp_slots) if s.name()]
        if not entered:
            self.opp_banner.configure(text="Enter their 6 Pokémon here", font=("Segoe UI", 10), fg=MUTED)
            for s in self.opp_slots:
                s.set_hint("")
            return
        n = self._bring_count()
        mine = [i for i, s in enumerate(self.my_slots) if s.name()]
        entries, seen = [], set()
        for j in entered:
            slot = self.opp_slots[j]
            b = slot.battle
            if slot.on_field or b["hp"] < 100 or b["status"] or any(b["boosts"].values()):
                seen.add(j)  # they've already shown it this battle
            scores = [v for v in (self._score(i, j) for i in mine) if v is not None]
            avg = sum(scores) / len(scores) if scores else None
            w = self.db.threat_weight(self.species(slot.name()), self.fmt()) if self.db else 1.0
            entries.append((j, w, avg))
        avg_of = {j: a for j, _, a in entries}
        ranked = battle.predict_bring(entries, n)
        # Pokemon they've already shown come first
        ranked.sort(key=lambda r: (r[0] not in seen, r[2]))
        picks = [j for j, _, _ in ranked[:n]]
        for rank, (j, p, _) in enumerate(ranked):
            p = 1.0 if j in seen else p
            self._bring_chance[j] = p
            slot = self.opp_slots[j]
            bits = []
            if j in seen:
                bits.append("brought (seen this battle)")
            elif j in picks:
                bits.append("★ likely brought  (#%d, ~%d%%)" % (rank + 1, round(p * 100)))
            else:
                bits.append("probably left home  (~%d%%)" % round(p * 100))
            if self.db is not None:
                u = self.db.usage(self.species(slot.name()), self.fmt())
                if u:
                    bits.append("%.1f%% usage" % u)
            if avg_of[j] is not None:
                bits.append("your team averages %+.1f vs it" % avg_of[j])
            slot.set_hint("  ·  ".join(bits))
        if len(entered) <= n:
            text = "They bring all %d entered" % len(entered) if len(entered) == n else "Enter their 6 Pokémon here"
        else:
            text = "Likely brings:  " + ",  ".join(self.opp_slots[j].name() for j in picks)
        self.opp_banner.configure(text=text, font=("Segoe UI", 11, "bold"), fg=TEXT)

    def _battle_order(self, picks, opps):
        """Put the chosen Pokemon (slot indexes) in team-preview order.

        Doubles (bring 4): the lead pair is the two picks that best cover the
        opponent's team together - for each opposing Pokemon (weighted by how
        often it's used, i.e. how likely they bring it) take the better of the two
        leads' matchups, with a small penalty when both leads lose to it.
        The other two go in the back, stronger one first.
        Singles (bring 3): the lead is the pick with the best usage-weighted
        matchups; the rest follow in pick order."""
        self._lead_note = ""
        if len(picks) <= 1:
            return list(picks)
        weights = {j: self._opp_weight(j) for j in opps}
        total_w = sum(weights.values()) or 1.0

        def sc(i, j):
            v = self._score(i, j)
            return 0.0 if v is None else v

        def solo(i):
            return sum(w * sc(i, j) for j, w in weights.items())

        if len(picks) >= 4:
            best, best_val = None, None
            for x in range(len(picks)):
                for y in range(x + 1, len(picks)):
                    a, b = picks[x], picks[y]
                    val = 0.0
                    for j, w in weights.items():
                        p, q = sc(a, j), sc(b, j)
                        val += w * (max(p, q) + 0.25 * min(p, q))
                    # lead synergy: about +1 point = +0.25 on every matchup
                    val += SYNERGY_WEIGHT * self._synergy(a, b)[0] * total_w
                    # ties: prefer the pair made of higher-ranked picks
                    key = (round(val, 6), -(x + y))
                    if best_val is None or key > best_val:
                        best, best_val = (a, b), key
            lead = sorted(best, key=lambda m: (-solo(m), picks.index(m)))
            back = [m for m in picks if m not in best]
            self._lead_note = battle.synergy_text(self._synergy(*best)[1])
            return lead + back

        lead = max(picks, key=lambda m: (round(solo(m), 6), -picks.index(m)))
        return [lead] + [m for m in picks if m != lead]

    # -- on the field (2 vs 2) -----------------------------------------------
    def toggle_field(self, slot):
        mine = slot in self.my_slots
        slots = self.my_slots if mine else self.opp_slots
        lst = self.on_field[0 if mine else 1]
        i = slots.index(slot)
        if i in lst:
            lst.remove(i)
        elif slot.name():
            lst.append(i)
            while len(lst) > (2 if self.doubles() else 1):
                lst.pop(0)  # the one that was out longest switches out
        self.schedule()

    def toggle_mega(self, slot):
        slot.battle["mega"] = not slot.battle.get("mega", True)
        self.schedule()

    def _sync_field(self):
        """Drop empty / fainted boxes from the field and keep at most 2 (Doubles) or 1 per side."""
        limit = 2 if self.doubles() else 1
        for slots, lst in zip((self.my_slots, self.opp_slots), self.on_field):
            lst[:] = [i for i in lst if slots[i].name() and slots[i].battle["hp"] > 0][-limit:]
            for i, slot in enumerate(slots):
                if slot.on_field != (i in lst):
                    slot.set_on_field(i in lst)

    def _update_field_panel(self):
        panel = self.field_panel
        for w in panel.winfo_children():
            w.destroy()
        mine_on, theirs_on = self.on_field
        compact = bool(mine_on or theirs_on)
        for slot in self.my_slots + self.opp_slots:
            slot.set_compact(compact)
        if not compact:
            panel.pack_forget()
            return
        if not panel.winfo_ismapped():
            panel.pack(fill="x", padx=16, pady=(0, 6), before=self.team_body)
        my, th = self._mons
        field = self._field()
        lab = dict(bg=PANEL, fg=TEXT)

        row = tk.Frame(panel, bg=PANEL)
        row.pack(fill="x")
        tk.Label(row, text="On the field", font=("Segoe UI", 12, "bold"), **lab).pack(side="left", padx=(0, 14))
        tk.Button(row, text="Clear", command=self.clear_field, **SMALL_BTN).pack(side="right")

        # speed order
        entries = [(self.my_slots[i].name(), True, my[i]["poke"]) for i in mine_on if my[i]]
        entries += [(self.opp_slots[j].name(), False, th[j]["poke"]) for j in theirs_on if th[j]]
        tr = self.trick_room.get()
        tk.Label(row, text="Speed order%s:" % (" (Trick Room: slowest first)" if tr else ""),
                 font=("Segoe UI", 9, "bold"), bg=PANEL, fg=MUTED).pack(side="left", padx=(0, 6))
        order = battle.speed_order(entries, field)
        for k, (name, mine, spe) in enumerate(order):
            if k:
                tie = order[k - 1][2] == spe
                tk.Label(row, text="=" if tie else "→", font=("Segoe UI", 10, "bold"),
                         bg=PANEL, fg=MUTED).pack(side="left", padx=4)
            tk.Label(row, text="%s %s %d" % ("You:" if mine else "Them:", name, spe), font=("Segoe UI", 10, "bold"),
                     bg=STATUS_COLORS["bring"] if mine else STATUS_COLORS["leave"], fg="#ffffff",
                     padx=6, pady=2).pack(side="left")
        if order:
            tk.Label(row, text="  (priority moves go first)", font=("Segoe UI", 8),
                     bg=PANEL, fg=MUTED).pack(side="left")
        if len(mine_on) == 2:
            note = battle.synergy_text(self._synergy(*mine_on)[1], limit=4)
            if note:
                tk.Label(panel, text="Your pair: " + note, font=("Segoe UI", 9), anchor="w", justify="left",
                         wraplength=1100, **lab).pack(fill="x")

        if not mine_on or not theirs_on:
            tk.Label(panel, text="Mark %s with the Field button to see the matchups."
                     % ("your Pokémon" if not mine_on else "theirs"),
                     font=("Segoe UI", 9), bg=PANEL, fg=MUTED, anchor="w").pack(fill="x", pady=(4, 0))
            return
        grid = tk.Frame(panel, bg=PANEL)
        grid.pack(fill="x", pady=(4, 0))
        grid.columnconfigure(0, weight=0)
        for c in range(len(theirs_on)):
            grid.columnconfigure(c + 1, weight=1, uniform="onf")
            tk.Label(grid, text="vs " + self.opp_slots[theirs_on[c]].name(), font=("Segoe UI", 9, "bold"),
                     **lab).grid(row=0, column=c + 1, sticky="ew")
        for r, i in enumerate(mine_on):
            tk.Label(grid, text=self.my_slots[i].name(), font=("Segoe UI", 10, "bold"), anchor="e",
                     **lab).grid(row=r + 1, column=0, sticky="e", padx=(0, 8))
            for c, j in enumerate(theirs_on):
                d = self._duels.get((i, j))
                if d is None:
                    txt, bg = "no damage calc data", SLOT_DEFAULT
                else:
                    mv = d["mine"].move.name if d["mine"] else "-"
                    tv = d["theirs"].move.name if d["theirs"] else "-"
                    first = ("you move first" if d["first"] > 0 else "they move first" if d["first"] < 0
                             else "speed tie")
                    txt = "You: %s %s (%s)  ·  %s  ·  %+.1f\nThem: %s %s (%s)" % (
                        mv, _pct(d["mine"]), _ko_short(d["mine"]), first, d["score"],
                        tv, _pct(d["theirs"]), _ko_short(d["theirs"]))
                    s = d["score"]
                    bg = CELL_GOOD if s > 0.25 else CELL_BAD if s < -0.25 else CELL_EVEN
                cell = tk.Label(grid, text=txt, bg=bg, fg=TEXT, font=("Segoe UI", 9), justify="left",
                                anchor="w", padx=8, pady=2, cursor="hand2")
                cell.grid(row=r + 1, column=c + 1, sticky="nsew", padx=2, pady=2)
                cell.bind("<Button-1>", lambda e, i=i, j=j: (self.show_tab("damage"), self.select(i, j)))

    def clear_field(self):
        for lst in self.on_field:
            lst.clear()
        self.schedule()

    # -- damage page ----------------------------------------------------------
    def select(self, i, j):
        self.sel = (i, j)
        self._update_damage_page()

    def _update_damage_page(self):
        my, th = self._mons
        if not self.calc:
            self.calc_msg.configure(text="Damage calc data couldn't be loaded: " + self.calc_error)
        else:
            self.calc_msg.configure(
                text="Each box: your best move vs. them (top, bold) and their best move vs. you (bottom). "
                     "Green = you win the exchange, red = they do. Click a box for every move.")
        for j, slot in enumerate(self.opp_slots):
            m = th[j]
            txt = slot.name() or "-"
            if m:
                txt += "\nSpe %d" % dc.final_speed(m["poke"], self._field(), self._field().defender_side)
                if slot.battle["hp"] == 0:
                    txt += " · fainted"
            self.col_heads[j].configure(text=txt, fg=TEXT if j == self.sel[1] else MUTED)
        for i, slot in enumerate(self.my_slots):
            m = my[i]
            txt = slot.name() or "-"
            if m:
                txt += "\n%s\nSpe %d" % (m["item"] or "no item",
                                         dc.final_speed(m["poke"], self._field(), self._field().attacker_side))
            self.row_heads[i].configure(text=txt, fg=TEXT if i == self.sel[0] else MUTED)
        for (i, j), (cell, top, bot) in self.cells.items():
            d = self._duels.get((i, j))
            if d is None:
                top.configure(text="")
                bot.configure(text="")
                bg = SLOT_DEFAULT
            else:
                mv = d["mine"].move.name if d["mine"] else "-"
                tv = d["theirs"].move.name if d["theirs"] else "-"
                top.configure(text="%s\n%s\n%s" % (mv, _pct(d["mine"]), _ko_short(d["mine"])))
                bot.configure(text="%s\n%s\n%s" % (tv, _pct(d["theirs"]), _ko_short(d["theirs"])))
                s = d["score"]
                bg = CELL_GOOD if s > 0.25 else CELL_BAD if s < -0.25 else CELL_EVEN
            for w in (cell, top, bot):
                w.configure(bg=bg)
            cell.configure(highlightbackground="#ffffff" if (i, j) == self.sel else PANEL)
        self._update_detail()

    def _update_detail(self):
        i, j = self.sel
        my, th = self._mons
        mine, theirs = self.my_slots[i], self.opp_slots[j]
        a, b = my[i], th[j]
        self.my_box.bind_slot(mine if mine.name() else None, "Your " + (mine.name() or "Pokémon (pick a row)"))
        self.opp_box.bind_slot(theirs if theirs.name() else None,
                               "Their " + (theirs.name() or "Pokémon (pick a column)"))
        t = self.detail
        t.configure(state="normal")
        t.delete("1.0", "end")
        d = self._duels.get((i, j))
        if not (a and b and d):
            self.detail_title.configure(text="Pick a matchup")
            if mine.name() and not a:
                t.insert("end", mine.name() + " isn't in the damage calc data.\n", "muted")
            if theirs.name() and not b:
                t.insert("end", theirs.name() + " isn't in the damage calc data.\n", "muted")
            if not (mine.name() and theirs.name()):
                t.insert("end", "Enter both teams on the Team Preview tab, then click a box.", "muted")
            t.configure(state="disabled")
            return
        self.detail_title.configure(text="%s  vs  %s" % (a["poke"].name, b["poke"].name))
        tr = " (Trick Room)" if self.trick_room.get() else ""
        if d["first"] > 0:
            order = "You move first" + tr
        elif d["first"] < 0:
            order = "They move first" + tr
        else:
            order = "Speed tie"
        t.insert("end", "Speed: you %d, them %d  ·  %s\n" % (d["spe_me"], d["spe_opp"], order))
        verdict = ("Favored" if d["score"] > 0.25 else "Unfavored" if d["score"] < -0.25 else "Even")
        t.insert("end", "Verdict: %s (%+.1f)" % (verdict, d["score"]),
                 "good" if d["score"] > 0.25 else "bad" if d["score"] < -0.25 else "")
        if self.db is not None:
            u = self.db.usage(b["poke"].name, self.fmt()) or self.db.usage(self.species(theirs.name()), self.fmt())
            if u:
                t.insert("end", "   ·   their usage %.1f%%" % u, "muted")
        t.insert("end", "\n")
        for title, results, tag in (("Your moves", d["mine_all"], "good"),
                                    ("Their moves (assumed)", d["theirs_all"], "bad")):
            t.insert("end", title + "\n", "h")
            shown = False
            for r in sorted(results, key=lambda r: -sum(r.rolls())):
                lo, hi = r.range()
                if hi == 0:
                    note = r.note if r.note and r.note != "no effect" else ""
                    t.insert("end", "  %s: no effect%s\n" % (r.move.name, (" (" + note + ")") if note else ""),
                             "muted")
                else:
                    plo, phi = r.percent_range()
                    t.insert("end", "  %s: %d-%d (%.1f-%.1f%%)  " % (r.move.name, lo, hi, plo, phi))
                    t.insert("end", r.ko_text() + "\n", tag)
                shown = True
            if not shown:
                t.insert("end", "  no damaging moves\n", "muted")
        t.insert("end", "Their assumed set\n", "h")
        t.insert("end", "  %s @ %s · %s · %s\n  %s\n  (%s)\n" % (
            b["poke"].name, b["item"] or "no item", b["poke"].ability, b["nature"],
            " / ".join("%d %s" % (v, dc.STAT_LABEL[k]) for k, v in b["sps"].items() if v) or "no stat points",
            "your edits" if b["edited"] else b["source"]), "muted")
        t.configure(state="disabled")

    # -- actions --------------------------------------------------------------
    def edit_set(self, slot):
        mine = slot in self.my_slots
        if not slot.name():
            messagebox.showinfo(APP_TITLE, "Enter a Pokémon in this box first.")
            return
        if not self.calc or not self.calc.species_name(slot.name()):
            messagebox.showinfo(APP_TITLE, "%s isn't in the damage calc data, so its set can't be edited."
                                % slot.name())
            return
        SetDialog(self, slot, mine)

    def reset_field(self):
        self.weather.set("None")
        self.terrain.set("None")
        self.trick_room.set(False)
        for vars_ in self.side_vars:
            for v in vars_.values():
                v.set(False)
        self.schedule()

    def clear_opponent(self):
        """New battle: clear their team, their set edits, HP/boosts and the field."""
        for s in self.opp_slots:
            s.custom = None
            s.reset_battle()
            s.entry.set("")
        for s in self.my_slots:
            s.reset_battle()
        for lst in self.on_field:
            lst.clear()
        self.reset_field()

    def clear_all(self):
        for s in self.my_slots + self.opp_slots:
            s.custom = None
            s.reset_battle()
            s.entry.set("")
            if s.item is not None:
                s.item.set("")
        for lst in self.on_field:
            lst.clear()
        self.reset_field()

    # -- persistence (remembers your team between runs) -------------------
    # -- teams --------------------------------------------------------------
    def team_members(self):
        """The team on the Team Preview tab, in the saved-team format."""
        return [{"name": s.name(), "item": s.item_text(), "set": s.custom} for s in self.my_slots]

    def load_members(self, members):
        members = list(members or [])
        for i, slot in enumerate(self.my_slots):
            m = members[i] if i < len(members) else {}
            slot.custom = m.get("set") if isinstance(m.get("set"), dict) else None
            slot.reset_battle()
            slot.entry.set(m.get("name", ""))
            slot.item.set(m.get("item", ""))
        self.schedule()

    def _load_state(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        if state.get("bring") in BRING_OPTIONS:
            self.bring_var.set(state["bring"])
        store = self.team_store
        if store.current and store.get(store.current):
            self.load_members(store.get(store.current)["members"])
        elif any(m.get("name") for m in state.get("my_team", [])):
            # first run after the Team Builder update: keep the team you already had
            self.load_members(state["my_team"])
            store.put("My Team", state["my_team"])
            store.current = "My Team"
            try:
                store.save()
            except OSError:
                pass

    def _on_close(self):
        state = {
            "bring": self.bring_var.get(),
            "my_team": self.team_members(),
        }
        store = self.team_store
        try:
            if store.current:
                store.put(store.current, self.team_members())
            elif any(m["name"] for m in self.team_members()):
                store.put("My Team", self.team_members())
                store.current = "My Team"
            store.save()
        except OSError:
            pass
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except OSError:
            pass
        if self.db is not None:
            self.db.close()
        self.destroy()


from builder_tab import BuilderPage  # noqa: E402
from data_tab import DataPage  # noqa: E402
from teams import TeamStore  # noqa: E402

if __name__ == "__main__":
    App().mainloop()
