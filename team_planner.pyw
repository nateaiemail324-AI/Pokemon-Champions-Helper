"""
Champions Team Planner
----------------------
A desktop app for planning which of your 6 Pokemon to bring against an
opponent's team. Picks and lead order come from a Smogon-style damage
calculator (Champions mechanics) with Smogon's most common sets assumed for
the opponent, plus the matchup sheet (champions_mc_all_matchups.csv) as a
fallback and tiebreaker.

Run:   double-click team_planner.pyw (or: python team_planner.pyw)
       damage_calc.py and champions_data.json must be in the same folder.
Needs: Python 3.9+ from python.org. The openpyxl package is installed
       automatically the first time the app opens.
"""

import csv
import json
import time
import os
import re
import sys
import tkinter as tk
import unicodedata
from tkinter import filedialog, messagebox, ttk

import damage_calc as dc

try:
    import openpyxl
except ImportError:
    # First run: install openpyxl automatically, then try again
    import subprocess
    try:
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            exe = exe[:-len("pythonw.exe")] + "python.exe"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        pip = [exe, "-m", "pip", "install", "--quiet", "openpyxl"]
        if subprocess.run(pip[:4] + ["--user"] + pip[4:], creationflags=flags).returncode:
            subprocess.run(pip, check=True, creationflags=flags)
        import importlib, site
        importlib.invalidate_caches()
        user_site = site.getusersitepackages()
        if user_site not in sys.path:
            sys.path.append(user_site)
        import openpyxl
    except Exception:
        openpyxl = None

APP_TITLE = "Champions Team Planner"
DEFAULT_FILENAMES = ("champions_mc_all_matchups.csv", "champions_mc_matchups.xlsx")
BUILTIN_DATA = "champions_mc_all_matchups.csv"  # copy packed inside the .exe as a fallback
CALC_DATA = "champions_data.json"  # Pokemon/move/item data + Smogon sets for the damage calc
STATE_FILE = os.path.join(os.path.expanduser("~"), ".champions_team_planner.json")
MAX_SUGGESTIONS = 8
WATCH_INTERVAL_MS = 2000  # how often to check the spreadsheet for changes

# Colors
BG = "#1e1f24"
PANEL = "#2a2c33"
TEXT = "#f2f2f2"
MUTED = "#9aa0aa"
SLOT_DEFAULT = "#34363e"
STATUS_COLORS = {
    "bring": "#2e9e4f",    # green
    "neutral": "#e08a1e",  # orange
    "leave": "#c93838",    # red
}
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


POSITIVE_WORDS = ("win", "favor", "good", "strong", "advantage", "bring", "yes", "counter")
NEGATIVE_WORDS = ("lose", "loss", "unfavor", "bad", "weak", "disadvantage", "leave", "no", "countered")
NEUTRAL_WORDS = ("even", "neutral", "draw", "tie", "mixed", "ok", "-")


def value_to_score(value):
    """Turn a spreadsheet cell into a number: >0 good for me, <0 bad, 0 even.
    Returns None when the cell doesn't look like a matchup result."""
    if value is None:
        return None
    if isinstance(value, bool):
        return 1.0 if value else -1.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().lower()
    if not s:
        return None
    # Percentages like "65%" -> centered on 50
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*%", s)
    if m:
        return float(m.group(1)) - 50.0
    try:
        return float(s)
    except ValueError:
        pass
    if s in ("w", "+", "++", "+1"):
        return 1.0
    if s in ("l", "--", "-1"):
        return -1.0
    if s in ("=", "e", "n", "0", "-"):
        return 0.0
    # "Strongly favored" / "very unfavored" count double
    strength = 2.0 if re.search(r"\b(strongly|very|hard|heavily)\b", s) else 1.0
    # Check negative words first ("unfavored" contains "favor")
    if any(w in s for w in NEGATIVE_WORDS):
        return -strength
    if any(w in s for w in POSITIVE_WORDS):
        return strength
    if any(w in s for w in NEUTRAL_WORDS):
        return 0.0
    return None


def _csv_cell(text):
    text = text.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return text


def looks_like_name(value):
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not (2 <= len(s) <= 30):
        return False
    if not re.search(r"[A-Za-z]", s):
        return False
    return value_to_score(s) is None


# ---------------------------------------------------------------------------
# Spreadsheet loading
# ---------------------------------------------------------------------------
class MatchupData:
    """Reads the workbook and builds (a) a list of Pokemon names for the search
    box and (b) a lookup of matchup scores between Pokemon.

    Two layouts are understood:
      * Grid: Pokemon down column A, Pokemon across row 1, result in each cell.
      * List: each row has two Pokemon names plus a result cell.
    """

    def __init__(self):
        self.names = []                 # display names, sorted
        self.matchups = {}              # (norm_a, norm_b) -> score (from a's view)
        self.tiebreak = {}              # (norm_a, norm_b) -> finer-grained score, if the file has one
        self.usage = {}                 # norm name -> usage % (how often it's brought), if known
        self.path = None

    @staticmethod
    def _read_tables(path):
        """Yield each table in the file as a list of rows."""
        if path.lower().endswith((".csv", ".txt")):
            with open(path, encoding="utf-8-sig", newline="") as f:
                sample = f.read(4096)
                f.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
                except csv.Error:
                    dialect = csv.excel
                yield [[_csv_cell(c) for c in r] for r in csv.reader(f, dialect)]
            return
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        try:
            for ws in wb.worksheets:
                yield [list(r) for r in ws.iter_rows(values_only=True)]
        finally:
            wb.close()

    @staticmethod
    def _find_col(header, *keywords):
        for j, h in enumerate(header):
            h = str(h or "").lower()
            if any(k in h for k in keywords):
                return j
        return None

    def _parse_named_columns(self, header, body, names, matchups, tiebreak, usage):
        """Matchup list with labelled columns, e.g.
        Attacker, Defender_Meta_Threat, ..., Net_Score, Verdict"""
        a_col = self._find_col(header, "attacker", "my pokemon", "my pokémon", "user", "pokemon_a", "mine")
        d_col = self._find_col(header, "defender", "opponent", "threat", "target", "vs", "pokemon_b")
        if a_col is None or d_col is None or a_col == d_col:
            return False
        v_col = self._find_col(header, "verdict", "result", "outcome", "rating")
        n_col = self._find_col(header, "net_score", "net score", "net", "score", "diff")
        u_col = self._find_col(header, "usage")
        if v_col is None and n_col is None:
            return False
        found = 0
        for r in body:
            if max(a_col, d_col) >= len(r):
                continue
            a, d = r[a_col], r[d_col]
            if not (isinstance(a, str) and a.strip() and isinstance(d, str) and d.strip()):
                continue
            main = value_to_score(r[v_col]) if v_col is not None and v_col < len(r) else None
            fine = value_to_score(r[n_col]) if n_col is not None and n_col < len(r) else None
            if main is None:
                main = fine
            if main is None:
                continue
            key = (normalize(a), normalize(d))
            matchups[key] = main
            if fine is not None:
                tiebreak[key] = fine
            names.setdefault(key[0], a.strip())
            names.setdefault(key[1], d.strip())
            if u_col is not None and u_col < len(r) and isinstance(r[u_col], float):
                usage[key[1]] = r[u_col]
            found += 1
        return found > 0

    def load(self, path):
        names = {}
        matchups = {}
        tiebreak = {}
        usage = {}
        tables = list(self._read_tables(path))

        for rows in tables:
            rows = [r for r in rows if any(c not in (None, "") for c in r)]
            if not rows:
                continue

            # Labelled matchup list (e.g. the champions_mc_all_matchups.csv layout)
            if self._parse_named_columns(rows[0], rows[1:], names, matchups, tiebreak, usage):
                continue

            # Find the header row: the first row in the top few with several name-like cells
            header_idx = 0
            for i, r in enumerate(rows[:5]):
                if sum(looks_like_name(c) for c in r[1:]) >= 2:
                    header_idx = i
                    break
            header = rows[header_idx]
            body = rows[header_idx + 1:]

            # Which column holds row names? The first column with mostly name-like values.
            name_col = 0
            for c in range(min(3, max(len(r) for r in body) if body else 0)):
                col_vals = [r[c] for r in body if c < len(r) and r[c] not in (None, "")]
                if col_vals and sum(looks_like_name(v) for v in col_vals) >= 0.6 * len(col_vals):
                    name_col = c
                    break

            row_names = [r[name_col] if name_col < len(r) else None for r in body]
            # A grid column is headed by a name and filled with results (not more names)
            col_names = {}
            for j, h in enumerate(header):
                if j == name_col or not looks_like_name(h):
                    continue
                vals = [r[j] for r in body if j < len(r) and r[j] not in (None, "")]
                if vals and sum(value_to_score(v) is not None for v in vals) >= 0.6 * len(vals):
                    col_names[j] = h

            for n in row_names:
                if looks_like_name(n):
                    names.setdefault(normalize(n), n.strip())

            grid_cells = 0
            if len(col_names) >= 2:
                for r, rn in zip(body, row_names):
                    if not looks_like_name(rn):
                        continue
                    for j, cn in col_names.items():
                        if j < len(r):
                            score = value_to_score(r[j])
                            if score is not None:
                                matchups[(normalize(rn), normalize(cn))] = score
                                grid_cells += 1

            if grid_cells:
                for cn in col_names.values():
                    names.setdefault(normalize(cn), cn.strip())
                continue

            # List layout: name, name, ..., result
            for r in body:
                cell_names = [c for c in r if looks_like_name(c)]
                scores = [value_to_score(c) for c in r if not looks_like_name(c)]
                scores = [s for s in scores if s is not None]
                if len(cell_names) >= 2 and scores:
                    a, b = cell_names[0], cell_names[1]
                    matchups[(normalize(a), normalize(b))] = scores[0]
                    names.setdefault(normalize(a), a.strip())
                    names.setdefault(normalize(b), b.strip())

        # If we found very few names, fall back to every short text cell
        if len(names) < 6:
            for rows in tables:
                for r in rows:
                    for c in r:
                        if looks_like_name(c):
                            names.setdefault(normalize(c), c.strip())

        self.names = sorted(names.values(), key=lambda s: s.lower())
        self.matchups = matchups
        self.tiebreak = tiebreak
        self.usage = usage
        self.path = path

    def threat_weight(self, name):
        """How likely the opponent is to actually bring this Pokemon:
        1x for unused ones up to 3x for the most-used, based on usage %."""
        if not self.usage:
            return 1.0
        top = max(self.usage.values()) or 1.0
        return 1.0 + 2.0 * self.usage.get(normalize(name), 0.0) / top

    def fine_score(self, mine, theirs):
        """Finer-grained score (e.g. Net_Score) used only to break ties."""
        a, b = normalize(mine), normalize(theirs)
        if (a, b) in self.tiebreak:
            return self.tiebreak[(a, b)]
        if (b, a) in self.tiebreak:
            return -self.tiebreak[(b, a)]
        return None

    def score(self, mine, theirs):
        """Score of my Pokemon vs their Pokemon (positive = good for me)."""
        a, b = normalize(mine), normalize(theirs)
        if (a, b) in self.matchups:
            return self.matchups[(a, b)]
        if (b, a) in self.matchups:
            return -self.matchups[(b, a)]
        return None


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
    return {"hp": 100, "status": "", "boosts": {s: 0 for s, _ in BOOST_STATS}}


class Slot(tk.Frame):
    def __init__(self, master, root, number, get_names, mine, on_change, on_edit, get_items=None):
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

        self.badge = None
        if mine:
            self.badge = tk.Label(self, text="", width=10, font=("Segoe UI", 10, "bold"),
                                  bg=SLOT_DEFAULT, fg="#ffffff", padx=6, pady=4)
            self.badge.grid(row=0, column=4, sticky="e", padx=(8, 0))

        self.hint = tk.Label(self, text="", font=("Segoe UI", 9), bg=SLOT_DEFAULT,
                             fg=TEXT, anchor="w", justify="left")
        # Wrap long "beats / loses to" notes onto a second line instead of cutting them off
        self.hint.bind("<Configure>", lambda e: self.hint.configure(wraplength=max(e.width - 4, 100)))
        self.hint.grid(row=1, column=1, columnspan=4, sticky="ew", pady=(3, 0))
        self.setline = tk.Label(self, text="", font=("Segoe UI", 8), bg=SLOT_DEFAULT,
                                fg="#dfe3ea", anchor="w", justify="left")
        self.setline.bind("<Configure>", lambda e: self.setline.configure(wraplength=max(e.width - 4, 100)))
        self.setline.grid(row=2, column=1, columnspan=4, sticky="ew")
        self.set_hint("")
        self.set_setline("")
        self._paint()

    def set_hint(self, text):
        """Matchup notes; the row disappears when there's nothing to say."""
        self._show_line(self.hint, text)

    def set_setline(self, text):
        """The set being used (item, ability, nature, moves)."""
        self._show_line(self.setline, text)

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
        self.data = MatchupData()
        self.calc = None
        self.calc_error = ""
        try:
            self.calc = dc.Data(dc.bundled_path(CALC_DATA))
        except Exception as e:  # the app still works from the matchup sheet alone
            self.calc_error = str(e)
        self._names = []
        self._duels = {}
        self._mons = ([None] * 6, [None] * 6)
        self._pending = None
        self.sel = (0, 0)

        self._build_toolbar()
        self._build_field_bar()
        self._build_tabs()
        self._load_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._watch_path = None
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
        for key, text in (("team", "Team Preview"), ("damage", "Damage Calc")):
            b = tk.Button(bar, text=text, command=lambda k=key: self.show_tab(k), **btn)
            b.pack(side="left", padx=(0, 4))
            self.tab_buttons[key] = b
        tk.Frame(bar, bg=BG, width=20).pack(side="left")
        tk.Button(bar, text="Load matchup file…", command=self.choose_file, **btn).pack(side="left")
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
        self.file_label = tk.Label(self, text="Loading matchup data…", bg=BG, fg=MUTED,
                                   font=("Segoe UI", 9), anchor="w", padx=16)
        self.file_label.pack(fill="x", pady=(0, 4))

    def _build_field_bar(self):
        """Weather, terrain and side conditions - change them as the battle goes on."""
        bar = tk.Frame(self, bg=PANEL, padx=12, pady=6)
        bar.pack(fill="x", padx=16, pady=(0, 6))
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
        self.show_tab("team")

    def show_tab(self, key):
        for k, page in self.pages.items():
            page.pack_forget()
            self.tab_buttons[k].configure(bg="#3d4250" if k != key else "#4c8bf5")
        self.pages[key].pack(fill="both", expand=True)
        self.tab = key

    def _build_team_page(self):
        page = tk.Frame(self, bg=BG)
        body = tk.Frame(page, bg=BG, padx=16, pady=2)
        body.pack(fill="both", expand=True)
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
            if col == 0:
                self.banner = banner
            else:
                banner.configure(text="Enter their 6 Pokémon here", font=("Segoe UI", 10))
            for i in range(6):
                s = Slot(panel, self, i + 1, lambda: self._names, mine, self.schedule,
                         self.edit_set, get_items=lambda: self.calc.items if self.calc else [])
                s.pack(fill="x", pady=2)
                slots.append(s)
        body.rowconfigure(0, weight=1)

        legend = tk.Frame(page, bg=BG, padx=16, pady=6)
        legend.pack(fill="x")
        for key, meaning in (("bring", "Bring (LEAD / BACK = order)"), ("neutral", "Bench (even matchups)"),
                             ("leave", "Leave (unfavored)")):
            tk.Label(legend, text="  ", bg=STATUS_COLORS[key]).pack(side="left", padx=(0, 4))
            tk.Label(legend, text=meaning, bg=BG, fg=MUTED,
                     font=("Segoe UI", 9)).pack(side="left", padx=(0, 16))
        tk.Label(legend, text="Type to search · Up/Down to choose · Enter or Tab to pick",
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

    # -- spreadsheet ------------------------------------------------------
    def _candidate_paths(self):
        here = os.path.dirname(os.path.abspath(sys.argv[0]))
        home = os.path.expanduser("~")
        folders = [here, os.path.join(home, "Downloads"), os.path.join(home, "Desktop"),
                   os.path.join(home, "Documents")]
        return [os.path.join(d, n) for n in DEFAULT_FILENAMES for d in folders]

    @staticmethod
    def _builtin_path():
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        p = os.path.join(base, BUILTIN_DATA)
        return p if os.path.isfile(p) else None

    def _initial_load(self):
        if openpyxl is None:
            messagebox.showerror(APP_TITLE, "The 'openpyxl' package is missing.\n\n"
                                 "Open a command prompt and run:\n    pip install openpyxl")
            return
        paths = []
        if len(sys.argv) > 1:
            paths.append(sys.argv[1])
        saved = self._saved_path
        builtin = self._builtin_path()
        # A file you picked yourself wins; otherwise prefer the all-matchups CSV
        if saved and os.path.basename(saved).lower() not in [n.lower() for n in DEFAULT_FILENAMES]:
            paths.append(saved)
        paths += self._candidate_paths()
        if saved:
            paths.append(saved)
        for p in paths:
            if p and os.path.isfile(p) and p != builtin:
                self.load_file(p)
                return
        if builtin:
            self.load_file(builtin)
            return
        self.file_label.configure(text="No matchup file found — click “Load matchup file…”")
        self._refresh_names()
        self.schedule()

    def choose_file(self):
        p = filedialog.askopenfilename(
            title="Choose the matchup spreadsheet",
            filetypes=[("Matchup files", "*.csv *.xlsx *.xlsm"), ("CSV files", "*.csv"),
                       ("Excel files", "*.xlsx *.xlsm"), ("All files", "*.*")],
        )
        if p:
            self.load_file(p)

    @staticmethod
    def _stamp(path):
        """Modified time + size; changes whenever the file is saved."""
        st = os.stat(path)
        return (st.st_mtime, st.st_size)

    def load_file(self, path, quiet=False):
        try:
            stamp = self._stamp(path)
            self.data.load(path)
        except Exception as e:
            if quiet:
                # Excel may still be writing the file - keep the old data and try again shortly
                self.file_label.configure(text=f"{os.path.basename(path)} · couldn't read latest save, retrying…")
                return
            messagebox.showerror(APP_TITLE, f"Couldn't read the spreadsheet:\n{path}\n\n{e}")
            return
        self._watch_path = path
        self._watch_stamp = stamp
        stats = f"{len(self.data.names)} Pokémon · {len(self.data.matchups):,} matchups"
        calc = " · damage calc ready" if self.calc else " · damage calc unavailable"
        if path == self._builtin_path():
            self.file_label.configure(
                text=f"Built-in matchup data · {stats}{calc} · use “Load matchup file…” for a live file")
        else:
            self.file_label.configure(
                text=f"● Live: {os.path.basename(path)} · {stats}{calc} · "
                     f"updated {time.strftime('%I:%M:%S %p').lstrip('0')}")
        self._refresh_names()
        self.recalc()

    def _watch_file(self):
        """Reload the spreadsheet automatically whenever it is saved."""
        try:
            path = self._watch_path
            if path:
                try:
                    stamp = self._stamp(path)
                except OSError:
                    stamp = None  # file briefly missing while Excel saves it
                if stamp is not None and stamp != self._watch_stamp:
                    self.load_file(path, quiet=True)
        finally:
            self.after(WATCH_INTERVAL_MS, self._watch_file)

    def _refresh_names(self):
        """Search list: every Pokemon in the sheet, plus any the damage calc knows that the sheet doesn't."""
        names = list(self.data.names)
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
                "edited": bool(c), "item_assumed": mine and not typed_item, "base_item": base["item"]}

    def _build_mon(self, slot, mine):
        if not self.calc or not slot.name():
            return None
        species = self.calc.species_name(slot.name())
        if not species:
            return None
        st = self.effective_set(slot, mine)
        b = slot.battle
        poke = dc.Pokemon(self.calc, species, st["nature"], st["sps"], st["ability"], st["item"],
                          boosts=b["boosts"], status=b["status"], hp_percent=b["hp"])
        st["poke"] = poke
        return st

    def _field(self):
        sides = [dc.Side(**{k: v.get() for k, v in vars_.items()}) for vars_ in self.side_vars]
        return dc.Field(self.doubles(), self.weather.get(), self.terrain.get(), sides[0], sides[1],
                        self.trick_room.get())

    @staticmethod
    def _turns(result):
        """Roughly how many attacks it takes to KO (a 50% OHKO counts as about 1.5)."""
        if result is None:
            return 10.0
        n, chance = result.ko_chance()
        if n:
            return n + (1.0 - chance) * 0.9
        lo, hi = result.range()
        hp = max(1, result.defender.cur_hp())
        avg = (lo + hi) / 2.0
        return min(8.0, hp / avg + 0.5) if avg > 0 else 10.0

    def _duel(self, me, opp, field):
        calc = self.calc
        mine_best, mine_all = dc.best_attack(calc, me["poke"], opp["poke"], me["moves"], field)
        their_best, their_all = dc.best_attack(calc, opp["poke"], me["poke"], opp["moves"], field.swapped())
        spe_me = dc.final_speed(me["poke"], field, field.attacker_side)
        spe_opp = dc.final_speed(opp["poke"], field, field.defender_side)
        prio_me = mine_best.move.priority if mine_best else 0
        prio_opp = their_best.move.priority if their_best else 0
        if prio_me != prio_opp:
            first = 1 if prio_me > prio_opp else -1
        elif spe_me == spe_opp:
            first = 0
        else:
            first = 1 if (spe_me > spe_opp) != field.trick_room else -1
        t_me, t_opp = self._turns(mine_best), self._turns(their_best)
        score = max(-2.0, min(2.0, t_opp - t_me + 0.5 * first))
        return {"mine": mine_best, "mine_all": mine_all, "theirs": their_best, "theirs_all": their_all,
                "spe_me": spe_me, "spe_opp": spe_opp, "first": first, "score": score}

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
        self._update_preview()
        self._update_damage_page()

    def _set_line(self, slot, m, mine):
        if slot.item is not None:
            slot.item.set_placeholder(("item: " + m["base_item"]) if m and m["base_item"] else "item")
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
        a, b = self.my_slots[i].name(), self.opp_slots[j].name()
        return self.data.score(a, b) if self.data.matchups else None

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
                fine += self.data.fine_score(name, self.opp_slots[j].name()) or 0.0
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
        else:
            text = "Lead:  " + names[0]
            if len(names) > 1:
                text += "      then  " + ",  ".join(names[1:])
        self.banner.configure(text=text, fg=STATUS_COLORS["bring"])

    def _battle_order(self, picks, opps):
        """Put the chosen Pokemon (slot indexes) in team-preview order.

        Doubles (bring 4): the lead pair is the two picks that best cover the
        opponent's team together - for each opposing Pokemon (weighted by how
        often it's used, i.e. how likely they bring it) take the better of the two
        leads' matchups, with a small penalty when both leads lose to it.
        The other two go in the back, stronger one first.
        Singles (bring 3): the lead is the pick with the best usage-weighted
        matchups; the rest follow in pick order."""
        if len(picks) <= 1:
            return list(picks)
        weights = {j: self.data.threat_weight(self.opp_slots[j].name()) for j in opps}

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
                    # ties: prefer the pair made of higher-ranked picks
                    key = (round(val, 6), -(x + y))
                    if best_val is None or key > best_val:
                        best, best_val = (a, b), key
            lead = sorted(best, key=lambda m: (-solo(m), picks.index(m)))
            back = [m for m in picks if m not in best]
            return lead + back

        lead = max(picks, key=lambda m: (round(solo(m), 6), -picks.index(m)))
        return [lead] + [m for m in picks if m != lead]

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
        sheet = self.data.score(mine.name(), theirs.name()) if self.data.matchups else None
        if sheet is not None:
            t.insert("end", "   ·   sheet says %s" % ("favored" if sheet > 0 else "unfavored" if sheet < 0
                                                      else "even"), "muted")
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
        self.reset_field()

    def clear_all(self):
        for s in self.my_slots + self.opp_slots:
            s.custom = None
            s.reset_battle()
            s.entry.set("")
            if s.item is not None:
                s.item.set("")
        self.reset_field()

    # -- persistence (remembers your team between runs) -------------------
    def _load_state(self):
        self._saved_path = None
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            return
        self._saved_path = state.get("spreadsheet")
        if state.get("bring") in BRING_OPTIONS:
            self.bring_var.set(state["bring"])
        for slot, item in zip(self.my_slots, state.get("my_team", [])):
            slot.entry.set(item.get("name", ""))
            slot.item.set(item.get("item", ""))
            if isinstance(item.get("set"), dict):
                slot.custom = item["set"]

    def _on_close(self):
        state = {
            "spreadsheet": self.data.path,
            "bring": self.bring_var.get(),
            "my_team": [{"name": s.name(), "item": s.item_text(), "set": s.custom} for s in self.my_slots],
        }
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except OSError:
            pass
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
