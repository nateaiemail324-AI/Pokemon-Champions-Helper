"""The Data tab: browse, search and edit champions.db without leaving the app."""
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import database
import damage_calc as dc
from theme import BG, PANEL, TEXT, MUTED, SLOT_DEFAULT, STATUS_COLORS, BTN, SMALL_BTN

# (label, SQL source, columns shown, editable table or None, key columns, name column for search, has format)
VIEWS = (
    ("Pokémon", "pokemon",
     ("name", "display", "type1", "type2", "hp", "atk", "def", "spa", "spd", "spe", "base_total",
      "ability", "usage_doubles", "usage_singles", "added_in"),
     "pokemon", ("name",), "name", False),
    ("Sets", "sets",
     ("id", "pokemon", "format", "rank", "name", "usage", "item", "ability", "nature", "sp_hp", "sp_atk",
      "sp_def", "sp_spa", "sp_spd", "sp_spe", "move1", "move2", "move3", "move4", "source", "edited"),
     "sets", ("id",), "pokemon", True),
    ("Usage details", "usage_detail", ("pokemon", "format", "category", "value", "percent"),
     None, (), "pokemon", True),
    ("Matchups", "all_matchups",
     ("pokemon", "opponent", "format", "score", "verdict", "my_move", "my_damage", "my_ko",
      "their_move", "their_damage", "their_ko", "faster"), None, (), "pokemon", True),
    ("Best matchups", "best_matchups",
     ("pokemon", "format", "place", "opponent", "score", "verdict", "my_move", "my_damage", "my_ko"),
     None, (), "pokemon", True),
    ("Info", "meta", ("key", "value"), "meta", ("key",), "key", False),
)
ORDER = {"pokemon": "usage_doubles DESC, name", "sets": "pokemon, format, rank",
         "usage_detail": "pokemon, format, category, percent DESC",
         "all_matchups": "pokemon, format, score DESC", "best_matchups": "pokemon, format, place",
         "meta": "key"}
INT_COLS = {"hp", "atk", "def", "spa", "spd", "spe", "base_total", "rank", "is_mega", "edited",
            "sp_hp", "sp_atk", "sp_def", "sp_spa", "sp_spd", "sp_spe"}
REAL_COLS = {"usage", "usage_doubles", "usage_singles", "weight_kg"}
MAX_ROWS = 1000


class DataPage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=BG, padx=16, pady=2)
        self.app = app
        self.view = VIEWS[0]
        self._job = None
        self._progress = ""

        top = tk.Frame(self, bg=PANEL, padx=10, pady=8)
        top.pack(fill="x")
        self.view_buttons = {}
        for v in VIEWS:
            b = tk.Button(top, text=v[0], command=lambda v=v: self.show(v), **SMALL_BTN)
            b.pack(side="left", padx=(0, 4))
            self.view_buttons[v[0]] = b
        tk.Label(top, text="Search", bg=PANEL, fg=TEXT, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(16, 4))
        self.search = tk.StringVar()
        e = tk.Entry(top, textvariable=self.search, width=18, font=("Segoe UI", 10), relief="flat")
        e.pack(side="left")
        self.search.trace_add("write", lambda *_: self._schedule())
        self.fmt = tk.StringVar(value="both")
        for val, text in (("both", "Both"), ("doubles", "Doubles"), ("singles", "Singles")):
            tk.Radiobutton(top, text=text, value=val, variable=self.fmt, command=self.refresh, bg=PANEL, fg=TEXT,
                           selectcolor="#4a4f5e", activebackground=PANEL, activeforeground=TEXT,
                           font=("Segoe UI", 9), highlightthickness=0).pack(side="left", padx=(8 if val == "both" else 0, 0))

        bar = tk.Frame(self, bg=BG, pady=6)
        bar.pack(fill="x")
        self.recalc_btn = tk.Button(bar, text="Recalculate matchups", command=self.recalculate, **SMALL_BTN)
        self.recalc_btn.pack(side="left")
        tk.Button(bar, text="Open data folder", command=self.open_folder, **SMALL_BTN).pack(side="left", padx=6)
        tk.Button(bar, text="Reset to built-in data", command=self.reset, **SMALL_BTN).pack(side="left")
        self.status = tk.Label(bar, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.status.pack(side="left", padx=12, fill="x", expand=True)

        style = ttk.Style(self)
        style.configure("Data.Treeview", rowheight=22, font=("Segoe UI", 9))
        style.configure("Data.Treeview.Heading", font=("Segoe UI", 9, "bold"))
        frame = tk.Frame(self, bg=BG)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, show="headings", style="Data.Treeview")
        ys = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tree.bind("<Double-1>", self._edit)
        self.tree.bind("<Return>", self._edit)
        self.hint = tk.Label(self, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left")
        self.hint.pack(fill="x", pady=(4, 0))
        self._sched = None
        self.show(VIEWS[0])

    # -- table ----------------------------------------------------------------
    def show(self, view):
        self.view = view
        for label, b in self.view_buttons.items():
            b.configure(bg="#4c8bf5" if label == view[0] else SMALL_BTN["bg"])
        self.refresh()

    def _schedule(self):
        if self._sched:
            self.after_cancel(self._sched)
        self._sched = self.after(250, self.refresh)

    def refresh(self):
        self._sched = None
        db = self.app.db
        label, source, cols, editable, keys, name_col, has_fmt = self.view
        self.tree.delete(*self.tree.get_children())
        self.tree.configure(columns=cols)
        for c in cols:
            self.tree.heading(c, text=c)
            wide = c in ("name", "display", "pokemon", "opponent", "source", "value", "item", "ability") or "move" in c
            self.tree.column(c, width=150 if c == "source" else 120 if wide else 70, stretch=False,
                             anchor="w" if wide or c in ("verdict", "nature", "format") else "center")
        if db is None:
            return
        where, args = [], []
        q = self.search.get().strip()
        if q:
            where.append("(%s LIKE ? %s)" % (name_col, "OR display LIKE ?" if source == "pokemon" else ""))
            args += ["%" + q + "%"] * (2 if source == "pokemon" else 1)
        if has_fmt and self.fmt.get() != "both":
            where.append("format = ?")
            args.append(self.fmt.get())
        sql = "SELECT %s FROM %s %s ORDER BY %s LIMIT %d" % (
            ", ".join(cols), source, ("WHERE " + " AND ".join(where)) if where else "", ORDER[source], MAX_ROWS + 1)
        try:
            rows = db.con.execute(sql, args).fetchall()
        except Exception as e:
            self.hint.configure(text="Couldn't read the table: %s" % e)
            return
        for r in rows[:MAX_ROWS]:
            vals = []
            for c in cols:
                v = r[c]
                vals.append("" if v is None else ("%.2f" % v if isinstance(v, float) else v))
            self.tree.insert("", "end", values=vals)
        more = " (first %d shown - search to narrow it down)" % MAX_ROWS if len(rows) > MAX_ROWS else ""
        tips = {
            "pokemon": "Double-click a Pokémon to edit its base stats, types, default ability or usage %.",
            "sets": "Rank 1 is the set the damage calc uses (Smogon's most used). Double-click to edit; "
                    "your edits are kept when the data is rebuilt.",
            "usage_detail": "Smogon's ladder usage behind each set: items, abilities, spreads, moves, teammates.",
            "all_matchups": "Every Pokémon vs every Pokémon from the damage calc (score -2 ... +2).",
            "best_matchups": "Each Pokémon's 10 best matchups.",
            "meta": "Where the data came from.",
        }
        self.hint.configure(text="%d rows%s.  %s  File: %s" % (min(len(rows), MAX_ROWS), more,
                                                              tips.get(source, ""), db.path))

    # -- editing ----------------------------------------------------------------
    def _edit(self, _=None):
        label, source, cols, editable, keys, name_col, has_fmt = self.view
        sel = self.tree.focus()
        if not sel:
            return
        if editable is None:
            messagebox.showinfo("Data", "%s is calculated, not typed in.\nEdit Pokémon or Sets, then click "
                                        "“Recalculate matchups”." % label)
            return
        values = dict(zip(cols, self.tree.item(sel, "values")))
        EditDialog(self, editable, cols, keys, values)

    def save_row(self, table, keys, cols, old, new):
        changed = {}
        for c in cols:
            if c in keys or str(new[c]) == str(old[c]):
                continue
            v = new[c].strip()
            if c in INT_COLS:
                v = int(float(v or 0))
            elif c in REAL_COLS:
                v = float(v or 0)
            changed[c] = v
        if not changed:
            return
        if table == "pokemon" and any(c in changed for c in ("hp", "atk", "def", "spa", "spd", "spe")):
            r = {c: int(float(new[c] or 0)) for c in ("hp", "atk", "def", "spa", "spd", "spe")}
            changed["base_total"] = sum(r.values())
        self.app.db.update_row(table, {k: old[k] for k in keys}, changed)
        self.app.db_changed()
        self.refresh()
        self.status.configure(text="Saved. Click “Recalculate matchups” to update the matchup tables too.",
                              fg=STATUS_COLORS["neutral"])

    # -- actions ----------------------------------------------------------------
    def recalculate(self):
        if self._job is not None:
            self._cancel = True
            return
        db = self.app.db
        if db is None:
            return
        self._cancel = False
        self._progress = "Starting…"
        self.recalc_btn.configure(text="Cancel")
        path = db.path
        calc_json = dc.bundled_path("champions_data.json")

        def work():
            try:
                ok = database.recompute_matchups(path, calc_json, progress=self._set_progress,
                                                 cancel=lambda: self._cancel)
                self._progress = "Matchups recalculated." if ok else "Cancelled."
            except Exception as e:
                self._progress = "Failed: %s" % e
            self._done = True

        self._done = False
        self._job = threading.Thread(target=work, daemon=True)
        self._job.start()
        self._poll()

    def _set_progress(self, text):
        self._progress = text

    def _poll(self):
        self.status.configure(text=self._progress, fg=MUTED)
        if self._done:
            self._job = None
            self.recalc_btn.configure(text="Recalculate matchups")
            self.app.db_changed()
            self.refresh()
            return
        self.after(400, self._poll)

    def open_folder(self):
        folder = os.path.dirname(self.app.db.path) if self.app.db else ""
        try:
            if sys.platform.startswith("win"):
                os.startfile(folder)  # noqa: S606 - opens Explorer on the data folder
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception:
            messagebox.showinfo("Data", "The data is in:\n" + folder)

    def reset(self):
        if messagebox.askyesno("Data", "Replace your database with the built-in one?\n"
                                       "Any edits you made to it will be lost."):
            self.app.reset_db()
            self.refresh()


class EditDialog(tk.Toplevel):
    def __init__(self, page, table, cols, keys, values):
        super().__init__(page)
        self.page, self.table, self.cols, self.keys, self.old = page, table, cols, keys, values
        self.title("Edit %s" % table)
        self.configure(bg=PANEL, padx=14, pady=12)
        self.transient(page.winfo_toplevel())
        self.vars = {}
        for i, c in enumerate(cols):
            r, col = i % 12, (i // 12) * 2
            tk.Label(self, text=c, bg=PANEL, fg=MUTED if c in keys else TEXT,
                     font=("Segoe UI", 9)).grid(row=r, column=col, sticky="w", padx=(0 if col == 0 else 16, 6), pady=2)
            var = tk.StringVar(value=values[c])
            e = tk.Entry(self, textvariable=var, width=28 if c in ("source", "name", "display") else 18,
                         font=("Segoe UI", 10), relief="flat")
            if c in keys or c in ("base_total", "edited"):
                e.configure(state="readonly")
            e.grid(row=r, column=col + 1, sticky="w", pady=2)
            self.vars[c] = var
        bar = tk.Frame(self, bg=PANEL)
        bar.grid(row=13, column=0, columnspan=4, sticky="w", pady=(10, 0))
        tk.Button(bar, text="Save", command=self._save, **dict(BTN, bg=STATUS_COLORS["bring"])).pack(side="left")
        tk.Button(bar, text="Cancel", command=self.destroy, **BTN).pack(side="left", padx=8)
        self.grab_set()

    def _save(self):
        new = {c: v.get() for c, v in self.vars.items()}
        try:
            self.page.save_row(self.table, self.keys, self.cols, self.old, new)
        except Exception as e:
            messagebox.showerror("Data", "Couldn't save: %s" % e, parent=self)
            return
        self.destroy()
