"""
Champions Team Planner
----------------------
A desktop app for planning which of your 6 Pokemon to bring against an
opponent's team, using the matchup data in champions_mc_matchups.xlsx.

Run:   double-click team_planner.pyw (or: python team_planner.pyw)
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
from tkinter import filedialog, messagebox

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
        self.entry = tk.Entry(
            self, textvariable=self.var, font=("Segoe UI", 13),
            bg="#ffffff", fg="#111111", relief="flat",
            insertbackground="#111111", highlightthickness=2,
            highlightcolor="#4c8bf5", highlightbackground="#555a66",
        )
        self.entry.pack(fill="x", ipady=5)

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
        lb.place(x=x, y=y, width=self.entry.winfo_width())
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
class Slot(tk.Frame):
    def __init__(self, master, root, number, get_names, with_status, on_change):
        super().__init__(master, bg=SLOT_DEFAULT, padx=10, pady=8,
                         highlightthickness=0)
        self.status = None
        self.on_change = on_change
        self.number = tk.Label(self, text=str(number), font=("Segoe UI", 14, "bold"),
                               bg=SLOT_DEFAULT, fg=TEXT, width=2)
        self.number.grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 8))

        self.entry = AutocompleteEntry(self, root, get_names, on_change=on_change,
                                       bg=SLOT_DEFAULT)
        self.entry.grid(row=0, column=1, sticky="ew")
        self.columnconfigure(1, weight=1)

        self.hint = tk.Label(self, text="", font=("Segoe UI", 9), bg=SLOT_DEFAULT,
                             fg=TEXT, anchor="w", justify="left")
        # Wrap long "beats / loses to" notes onto a second line instead of cutting them off
        self.hint.bind("<Configure>", lambda e: self.hint.configure(wraplength=max(e.width - 4, 100)))
        self.hint.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(3, 0))

        self.badge = None
        if with_status:
            self.badge = tk.Label(self, text="", width=12, font=("Segoe UI", 10, "bold"),
                                  bg=SLOT_DEFAULT, fg="#ffffff", padx=6, pady=4)
            self.badge.grid(row=0, column=2, sticky="e", padx=(8, 0))
        self._paint()

    def set_status(self, key, badge_text=""):
        self.status = key
        if self.badge is not None:
            self.badge.configure(text=badge_text)
        self._paint()

    def _paint(self):
        color = STATUS_COLORS.get(self.status, SLOT_DEFAULT)
        for w in (self, self.number, self.hint, self.entry):
            w.configure(bg=color)
        if self.badge is not None:
            # Darker chip on the colored box so the label stands out
            self.badge.configure(bg=_darken(color) if self.badge.cget("text") else color)


def _darken(hex_color, factor=0.72):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (int(r * factor), int(g * factor), int(b * factor))


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        # As tall as needed, but never taller than the screen (leave room for the taskbar)
        height = min(820, self.winfo_screenheight() - 80)
        self.geometry(f"1200x{height}")
        self.minsize(980, 620)
        self.data = MatchupData()

        self._build_toolbar()
        self._build_columns()
        self._load_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._watch_path = None
        self._watch_stamp = None
        self.after(50, self._initial_load)
        self.after(WATCH_INTERVAL_MS, self._watch_file)

    # -- layout -----------------------------------------------------------
    def _build_toolbar(self):
        bar = tk.Frame(self, bg=BG, padx=16, pady=10)
        bar.pack(fill="x")
        btn = dict(relief="flat", font=("Segoe UI", 10, "bold"), padx=12, pady=5,
                   cursor="hand2", bg="#3d4250", fg=TEXT, activebackground="#4c5262",
                   activeforeground=TEXT)
        tk.Button(bar, text="Load matchup file…", command=self.choose_file, **btn).pack(side="left")
        tk.Button(bar, text="Clear opponent", command=self.clear_opponent, **btn).pack(side="left", padx=8)
        tk.Button(bar, text="Clear all", command=self.clear_all, **btn).pack(side="left")
        tk.Label(bar, text="Bring:", bg=BG, fg=TEXT, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(24, 6))
        self.bring_var = tk.StringVar(value=BRING_OPTIONS[0])
        menu = tk.OptionMenu(bar, self.bring_var, *BRING_OPTIONS, command=lambda _: self._on_change())
        menu.configure(relief="flat", font=("Segoe UI", 10), bg="#3d4250", fg=TEXT,
                       activebackground="#4c5262", activeforeground=TEXT, highlightthickness=0,
                       cursor="hand2")
        menu["menu"].configure(font=("Segoe UI", 10))
        menu.pack(side="left")
        self.file_label = tk.Label(self, text="Loading matchup data…", bg=BG, fg=MUTED,
                                   font=("Segoe UI", 9), anchor="w", padx=16)
        self.file_label.pack(fill="x", pady=(0, 6))

    def _build_columns(self):
        body = tk.Frame(self, bg=BG, padx=16, pady=4)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1, uniform="col")
        body.columnconfigure(1, weight=1, uniform="col")

        self.my_slots, self.opp_slots = [], []
        for col, (title, slots, with_status) in enumerate(
            (("My Team", self.my_slots, True), ("Opponent", self.opp_slots, False))
        ):
            panel = tk.Frame(body, bg=PANEL, padx=12, pady=12)
            panel.grid(row=0, column=col, sticky="nsew", padx=(0, 8) if col == 0 else (8, 0))
            tk.Label(panel, text=title, font=("Segoe UI", 16, "bold"), bg=PANEL,
                     fg=TEXT, anchor="w").pack(fill="x", pady=(0, 4))
            banner = tk.Label(panel, text="", font=("Segoe UI", 11, "bold"), bg=PANEL,
                              fg=TEXT if col == 0 else MUTED, anchor="w", justify="left")
            banner.pack(fill="x", pady=(0, 6))
            if col == 0:
                self.banner = banner
            else:
                banner.configure(text="Enter their 6 Pokémon here", font=("Segoe UI", 10))
            for i in range(6):
                s = Slot(panel, self, i + 1, lambda: self.data.names,
                         with_status, self._on_change)
                s.pack(fill="x", pady=4)
                slots.append(s)
        body.rowconfigure(0, weight=1)

        legend = tk.Frame(self, bg=BG, padx=16, pady=8)
        legend.pack(fill="x")
        for key, meaning in (("bring", "Bring (LEAD / BACK = order)"), ("neutral", "Bench (even matchups)"),
                             ("leave", "Leave (unfavored)")):
            tk.Label(legend, text="  ", bg=STATUS_COLORS[key]).pack(side="left", padx=(0, 4))
            tk.Label(legend, text=meaning, bg=BG, fg=MUTED,
                     font=("Segoe UI", 9)).pack(side="left", padx=(0, 16))
        tk.Label(legend, text="Type to search · Up/Down to choose · Enter or Tab to pick",
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="right")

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
        if path == self._builtin_path():
            self.file_label.configure(
                text=f"Built-in matchup data · {stats} · use “Load matchup file…” for a live file")
        else:
            self.file_label.configure(
                text=f"● Live: {os.path.basename(path)} · {stats} · "
                     f"updated {time.strftime('%I:%M:%S %p').lstrip('0')}")
        self._on_change()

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

    # -- behaviour --------------------------------------------------------
    def _matchup_summary(self, mine):
        """Return (total_score, n_known, details) for one of my Pokemon vs the opponent team."""
        total, known, good, bad = 0.0, 0, [], []
        self._fine = 0.0
        for opp in self.opp_slots:
            name = opp.entry.get()
            if not name:
                continue
            s = self.data.score(mine, name)
            if s is None:
                continue
            known += 1
            total += s
            self._fine += self.data.fine_score(mine, name) or 0.0
            label = name + (" (strongly)" if abs(s) >= 2 else "")
            if s > 0:
                good.append(label)
            elif s < 0:
                bad.append(label)
        return total, known, good, bad

    def _bring_count(self):
        return int(self.bring_var.get().split()[0])

    def _on_change(self):
        """Re-rank my team against the opponent every time anything changes."""
        opponents = [o.entry.get() for o in self.opp_slots if o.entry.get()]
        rows = []
        for idx, slot in enumerate(self.my_slots):
            name = slot.entry.get()
            text = ""
            total, known, good, bad = 0.0, 0, [], []
            if name and self.data.matchups:
                total, known, good, bad = self._matchup_summary(name)
                if known:
                    parts = []
                    if good:
                        parts.append("beats " + ", ".join(good))
                    if bad:
                        parts.append("loses to " + ", ".join(bad))
                    text = "%+g  ·  %s" % (total, "; ".join(parts) or "even matchups")
                elif opponents:
                    text = "no matchup data vs. this opponent"
            slot.hint.configure(text=text)
            fine = getattr(self, "_fine", 0.0) if known else 0.0
            if name:
                rows.append((idx, name, total, known, len(good), len(bad), fine))

        have_data = any(r[3] for r in rows)
        if not opponents or not have_data:
            for slot in self.my_slots:
                slot.set_status(None, "")
            if not self.data.matchups:
                msg = "Load the matchup spreadsheet to get recommendations"
            elif not rows:
                msg = "Enter your 6 Pokémon below"
            elif not opponents:
                msg = "Enter the opponent's team → I'll pick who to bring"
            else:
                msg = "No matchup data for these Pokémon yet"
            self.banner.configure(text=msg, fg=MUTED)
            return

        # Best total score first; ties go to the finer score (e.g. Net_Score),
        # then more wins, then fewer losses, then team order
        ranked = sorted(rows, key=lambda r: (-r[2], -round(r[6], 6), -r[4], r[5], r[0]))
        n = self._bring_count()
        picks = ranked[:n]
        order = self._battle_order([r[1] for r in picks], opponents)
        leads = 2 if n >= 4 else 1
        slot_of = {}
        for r in picks:
            slot_of[r[0]] = order.index(r[1])

        for idx, slot in enumerate(self.my_slots):
            row = next((r for r in rows if r[0] == idx), None)
            if row is None:
                slot.set_status(None, "")
            elif idx in slot_of:
                pos = slot_of[idx]
                if leads == 2:
                    label = ("LEAD  %d" if pos < 2 else "BACK  %d") % (pos + 1)
                else:
                    label = "LEAD" if pos == 0 else ("2nd", "3rd", "4th", "5th", "6th")[pos - 1]
                slot.set_status("bring", label)
            elif row[2] < 0:
                slot.set_status("leave", "LEAVE")
            else:
                slot.set_status("neutral", "BENCH")

        if leads == 2:
            text = "Lead:  %s  +  %s" % (order[0], order[1])
            if len(order) > 2:
                text += "      Back:  " + ",  ".join(order[2:])
        else:
            text = "Lead:  " + order[0]
            if len(order) > 1:
                text += "      then  " + ",  ".join(order[1:])
        self.banner.configure(text=text, fg=STATUS_COLORS["bring"])

    def _battle_order(self, picks, opponents):
        """Put the chosen Pokemon in team-preview order.

        Doubles (bring 4): the lead pair is the two picks that best cover the
        opponent's team together - for each opposing Pokemon (weighted by how
        often it's used, i.e. how likely they bring it) take the better of the two
        leads' matchups, with a small penalty when both leads lose to it.
        The other two go in the back, stronger one first.
        Singles (bring 3): the lead is the pick with the best usage-weighted
        matchups; the rest follow in pick order."""
        if len(picks) <= 1:
            return list(picks)
        weights = {o: self.data.threat_weight(o) for o in opponents}

        def sc(me, opp):
            v = self.data.score(me, opp)
            return 0.0 if v is None else v

        def solo(me):
            return sum(w * sc(me, o) for o, w in weights.items())

        if len(picks) >= 4:
            best, best_val = None, None
            for i in range(len(picks)):
                for j in range(i + 1, len(picks)):
                    a, b = picks[i], picks[j]
                    val = 0.0
                    for o, w in weights.items():
                        x, y = sc(a, o), sc(b, o)
                        val += w * (max(x, y) + 0.25 * min(x, y))
                    # ties: prefer the pair made of higher-ranked picks
                    key = (round(val, 6), -(i + j))
                    if best_val is None or key > best_val:
                        best, best_val = (a, b), key
            lead = sorted(best, key=lambda m: (-solo(m), picks.index(m)))
            back = [m for m in picks if m not in best]
            return lead + back

        lead = max(picks, key=lambda m: (round(solo(m), 6), -picks.index(m)))
        return [lead] + [m for m in picks if m != lead]

    def clear_opponent(self):
        for s in self.opp_slots:
            s.entry.set("")
        self._on_change()

    def clear_all(self):
        for s in self.my_slots + self.opp_slots:
            s.entry.set("")
        self._on_change()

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

    def _on_close(self):
        state = {
            "spreadsheet": self.data.path,
            "bring": self.bring_var.get(),
            "my_team": [{"name": s.entry.get()} for s in self.my_slots],
        }
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except OSError:
            pass
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
