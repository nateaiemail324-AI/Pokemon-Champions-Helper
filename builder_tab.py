"""The Team Builder tab: saved teams, Showdown paste, threats, coverage and speed tiers."""
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import analysis
import damage_calc as dc
import teams as teamlib
from theme import BG, PANEL, TEXT, MUTED, SLOT_DEFAULT, STATUS_COLORS, BTN, SMALL_BTN, CELL_GOOD, CELL_BAD

META_SIZE = 50  # how many of the most used Pokemon to compare against
MULT_TEXT = {0: "0", 0.25: "¼", 0.5: "½", 1: "", 1.25: "1¼", 2: "2×", 4: "4×"}
MULT_COLOR = {0: "#3f6fb5", 0.25: "#2f7d4c", 0.5: "#3d8f5a", 1: SLOT_DEFAULT, 1.25: "#8a5a26",
              2: "#a8452f", 4: "#c42f2f"}


class BuilderPage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=BG, padx=16, pady=2)
        self.app = app
        self._pending = None
        self.section = "threats"

        # -- team bar ---------------------------------------------------------
        bar = tk.Frame(self, bg=PANEL, padx=10, pady=8)
        bar.pack(fill="x")
        tk.Label(bar, text="Team", bg=PANEL, fg=TEXT, font=("Segoe UI", 10, "bold")).pack(side="left")
        self.team_var = tk.StringVar()
        self.team_menu = tk.OptionMenu(bar, self.team_var, "")
        self.team_menu.configure(relief="flat", font=("Segoe UI", 10), bg="#4a4f5e", fg=TEXT, width=18,
                                 highlightthickness=0, activebackground="#5a6072", activeforeground=TEXT)
        self.team_menu.pack(side="left", padx=(6, 10))
        for text, cmd in (("New", self.new_team), ("Save", self.save_team), ("Rename", self.rename_team),
                          ("Duplicate", self.duplicate_team), ("Delete", self.delete_team),
                          ("Import paste", self.import_paste), ("Export paste", self.export_paste)):
            tk.Button(bar, text=text, command=cmd, **SMALL_BTN).pack(side="left", padx=2)
        self.saved_note = tk.Label(bar, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        self.saved_note.pack(side="left", padx=10)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, pady=(8, 0))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # -- members ------------------------------------------------------------
        left = tk.Frame(body, bg=PANEL, padx=10, pady=8, width=400)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.grid_propagate(False)
        tk.Label(left, text="Full sets", bg=PANEL, fg=TEXT, font=("Segoe UI", 12, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(left, text="Change Pokémon and items on Team Preview; Edit for moves, nature, stat points.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=370).pack(fill="x", pady=(0, 6))
        self.cards = []
        for i in range(6):
            card = tk.Frame(left, bg=SLOT_DEFAULT, padx=8, pady=5)
            card.pack(fill="x", pady=2)
            title = tk.Label(card, text="", bg=SLOT_DEFAULT, fg=TEXT, font=("Segoe UI", 10, "bold"), anchor="w")
            title.grid(row=0, column=0, sticky="w")
            tk.Button(card, text="Edit", command=lambda i=i: self.app.edit_set(self.app.my_slots[i]),
                      **dict(SMALL_BTN, pady=1)).grid(row=0, column=1, sticky="e")
            body_lbl = tk.Label(card, text="", bg=SLOT_DEFAULT, fg="#dfe3ea", font=("Segoe UI", 8),
                                anchor="w", justify="left", wraplength=360)
            body_lbl.grid(row=1, column=0, columnspan=2, sticky="w")
            card.columnconfigure(0, weight=1)
            self.cards.append((title, body_lbl))

        # -- analysis -------------------------------------------------------------
        right = tk.Frame(body, bg=PANEL, padx=10, pady=8)
        right.grid(row=0, column=1, sticky="nsew")
        tabs = tk.Frame(right, bg=PANEL)
        tabs.pack(fill="x")
        self.section_buttons = {}
        for key, text in (("threats", "Threats"), ("coverage", "Coverage & weaknesses"), ("speed", "Speed tiers")):
            b = tk.Button(tabs, text=text, command=lambda k=key: self.show_section(k), **SMALL_BTN)
            b.pack(side="left", padx=(0, 4))
            self.section_buttons[key] = b
        self.speed_mode = tk.StringVar(value="normal")
        self.speed_opts = tk.Frame(tabs, bg=PANEL)
        for val, text in (("normal", "Normal order"), ("tr", "Trick Room order")):
            tk.Radiobutton(self.speed_opts, text=text, value=val, variable=self.speed_mode,
                           command=self.refresh, bg=PANEL, fg=TEXT, selectcolor="#4a4f5e",
                           activebackground=PANEL, activeforeground=TEXT, font=("Segoe UI", 9),
                           highlightthickness=0).pack(side="left")
        self.explain = tk.Label(right, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w",
                                justify="left")
        self.explain.pack(fill="x", pady=(6, 4))
        self.explain.bind("<Configure>", lambda e: self.explain.configure(wraplength=max(200, e.width - 4)))

        self.holder = tk.Frame(right, bg=PANEL)
        self.holder.pack(fill="both", expand=True)
        style = ttk.Style(self)
        style.configure("Builder.Treeview", rowheight=22, font=("Segoe UI", 9))
        style.configure("Builder.Treeview.Heading", font=("Segoe UI", 9, "bold"))

        self.threat_tree = self._make_tree(
            ("rank", "pokemon", "usage", "threat", "beats", "worst", "move", "answer"),
            {"rank": ("#", 34), "pokemon": ("Pokémon", 140), "usage": ("Usage %", 70), "threat": ("Threat", 60),
             "beats": ("Beats", 50), "worst": ("Your worst matchup", 170), "move": ("Their best move", 130),
             "answer": ("Your best answer", 170)})
        self.speed_tree = self._make_tree(
            ("pokemon", "who", "speed", "scarf", "tailwind", "para"),
            {"pokemon": ("Pokémon", 170), "who": ("", 90), "speed": ("Speed", 70), "scarf": ("Scarf ×1.5", 80),
             "tailwind": ("Tailwind ×2", 90), "para": ("Paralyzed", 80)})
        self.speed_tree.tag_configure("mine", background="#2e6b45", foreground="#ffffff")
        self.cov_frame = tk.Frame(self.holder, bg=PANEL)
        self.show_section("threats")

    def _make_tree(self, cols, spec):
        frame = tk.Frame(self.holder, bg=PANEL)
        tree = ttk.Treeview(frame, columns=cols, show="headings", style="Builder.Treeview")
        for c in cols:
            title, width = spec[c]
            tree.heading(c, text=title)
            tree.column(c, width=width, stretch=c in ("worst", "answer", "pokemon"),
                        anchor="w" if c in ("pokemon", "worst", "answer", "move", "who") else "center")
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tree.frame = frame
        return tree

    # -- sections ----------------------------------------------------------------
    def show_section(self, key):
        self.section = key
        for k, b in self.section_buttons.items():
            b.configure(bg="#4c8bf5" if k == key else SMALL_BTN["bg"])
        for w in (self.threat_tree.frame, self.speed_tree.frame, self.cov_frame):
            w.pack_forget()
        if key == "speed":
            self.speed_opts.pack(side="left", padx=14)
        else:
            self.speed_opts.pack_forget()
        {"threats": self.threat_tree.frame, "speed": self.speed_tree.frame,
         "coverage": self.cov_frame}[key].pack(fill="both", expand=True)
        self.refresh()

    def schedule(self):
        if self._pending:
            self.after_cancel(self._pending)
        self._pending = self.after(300, self.refresh)

    def refresh(self):
        self._pending = None
        self._refresh_team_menu()
        self._refresh_cards()
        if not self.winfo_ismapped() or self.app.calc is None:
            return
        team = self._team()
        if not team:
            self.explain.configure(text="Enter your team on the Team Preview tab (or import a Showdown paste).")
            for t in (self.threat_tree, self.speed_tree):
                t.delete(*t.get_children())
            for w in self.cov_frame.winfo_children():
                w.destroy()
            return
        getattr(self, "_refresh_" + self.section)(team)

    def _team(self):
        out = []
        for slot in self.app.my_slots:
            m = self.app._build_mon(slot, True, fresh=True)
            if m:
                out.append((slot.name(), m["poke"], m["moves"]))
        return out

    def _meta(self):
        app = self.app
        fmt = app.fmt()
        out, usage = [], {}
        for species in app.db.top_pokemon(fmt, META_SIZE) if app.db else []:
            if species not in app.calc.species:
                continue
            st = app.calc.default_set(species, fmt == "doubles")
            try:
                p = dc.Pokemon(app.calc, species, st["nature"], st["sps"], st["ability"], st["item"])
            except Exception:
                continue
            label = app.db.display(species)
            out.append((label, p, st["moves"]))
            usage[label] = app.db.usage(species, fmt)
        return out, usage

    def _refresh_threats(self, team):
        meta, usage = self._meta()
        field = dc.Field(doubles=self.app.doubles())
        rows = analysis.threats(self.app.calc, field, team, meta, usage)
        tree = self.threat_tree
        tree.delete(*tree.get_children())
        for n, r in enumerate(rows, 1):
            tree.insert("", "end", values=(
                n, r["species"], "%.1f" % r["usage"], "%.1f" % r["threat"],
                "%d of %d" % (r["beats"], len(team)),
                "%s (%+.1f)" % (r["worst_mon"], r["worst_score"]), r["worst_move"],
                "%s (%+.1f)" % (r["best_mon"], r["best_score"])))
        self.explain.configure(text=(
            "The %d most used Pokémon in %s, ranked by threat = usage %% × how badly your worst matchup "
            "against it goes (score -2 … +2 from the damage calc, using their most used set). "
            "\"Beats\" counts how many of yours it wins against; \"Your best answer\" is who handles it best."
            % (len(meta), "Doubles" if self.app.doubles() else "Singles")))

    def _refresh_coverage(self, team):
        rows = analysis.coverage(self.app.calc, team)
        for w in self.cov_frame.winfo_children():
            w.destroy()
        g = self.cov_frame
        heads = ["Attack type"] + [label for label, _, _ in team] + ["Weak", "Resist", "Your best hit on it"]
        for c, h in enumerate(heads):
            tk.Label(g, text=h, bg=PANEL, fg=TEXT, font=("Segoe UI", 9, "bold"), wraplength=90).grid(
                row=0, column=c, sticky="nsew", padx=1, pady=1)
            g.columnconfigure(c, weight=1, uniform="cov")
        for r, row in enumerate(rows, 1):
            tk.Label(g, text=row["type"], bg=PANEL, fg=TEXT, font=("Segoe UI", 9), anchor="w").grid(
                row=r, column=0, sticky="nsew", padx=1, pady=1)
            for c, m in enumerate(row["cells"], 1):
                key = min(MULT_COLOR, key=lambda k: abs(k - m))
                tk.Label(g, text=MULT_TEXT.get(key, "%g×" % m), bg=MULT_COLOR[key], fg="#ffffff",
                         font=("Segoe UI", 9, "bold")).grid(row=r, column=c, sticky="nsew", padx=1, pady=1)
            weak, res = row["weak"], row["resist"]
            tk.Label(g, text=str(weak), bg=CELL_BAD if weak >= 3 else PANEL, fg=TEXT,
                     font=("Segoe UI", 9, "bold")).grid(row=r, column=len(team) + 1, sticky="nsew", padx=1, pady=1)
            tk.Label(g, text=str(res), bg=CELL_GOOD if res >= 2 else PANEL, fg=TEXT,
                     font=("Segoe UI", 9)).grid(row=r, column=len(team) + 2, sticky="nsew", padx=1, pady=1)
            best = row["best_attack"]
            tk.Label(g, text={0: "none", 0.25: "¼×", 0.5: "½×", 1: "1×", 2: "2×", 4: "4×"}.get(best, "%g×" % best),
                     bg=CELL_GOOD if best >= 2 else CELL_BAD if best < 1 else PANEL, fg=TEXT,
                     font=("Segoe UI", 9)).grid(row=r, column=len(team) + 3, sticky="nsew", padx=1, pady=1)
        self.explain.configure(text=(
            "Defense: how much each attacking type hurts each of your Pokémon (abilities like Levitate and "
            "Flash Fire included). Red Weak = 3+ of your team are weak to it. \"Your best hit\" = the best "
            "your moves do against a Pokémon of that type."))

    def _refresh_speed(self, team):
        meta, usage = self._meta()
        field = dc.Field(doubles=self.app.doubles())
        rows = analysis.speed_tiers(self.app.calc, field, team, meta[:40], usage)
        tr = self.speed_mode.get() == "tr"
        rows.sort(key=lambda r: (r["speed"], not r["mine"]) if tr else (-r["speed"], not r["mine"]))
        tree = self.speed_tree
        tree.delete(*tree.get_children())
        for r in rows:
            who = "YOURS" if r["mine"] else ("%.1f%% used" % r["usage"])
            name = r["label"] + ("  (Scarf)" if r["holds_scarf"] else "")
            tree.insert("", "end", values=(name, who, r["speed"], r["scarf"], r["tailwind"], r["paralyzed"]),
                        tags=("mine",) if r["mine"] else ())
        self.explain.configure(text=(
            "Your Pokémon (green) against the 40 most used, with their most common spread. Speed = no item "
            "boost; the Scarf and Tailwind columns show the boosted speed. "
            + ("Trick Room order: SLOWEST moves first." if tr else "Fastest first. Choose \"Trick Room order\" "
               "to see who moves first under Trick Room.")))

    # -- team members ----------------------------------------------------------------
    def _refresh_cards(self):
        for (title, body), slot in zip(self.cards, self.app.my_slots):
            if not slot.name():
                title.configure(text="(empty)")
                body.configure(text="")
                continue
            m = self.app._build_mon(slot, True, fresh=True)
            if not m:
                title.configure(text=slot.name())
                body.configure(text="not in the damage calc")
                continue
            title.configure(text="%s @ %s" % (slot.name(), m["item"] or "no item"))
            sps = " / ".join("%d %s" % (v, teamlib.STAT_NAMES[k]) for k, v in m["sps"].items() if v)
            body.configure(text="%s · %s · %s\n%s%s" % (
                m["poke"].ability, m["nature"], sps or "no stat points", " / ".join(m["moves"]),
                "" if m["edited"] or not m["item_assumed"] else "   (default set)"))

    def _refresh_team_menu(self):
        store = self.app.team_store
        menu = self.team_menu["menu"]
        menu.delete(0, "end")
        for name in store.names():
            menu.add_command(label=name, command=lambda n=name: self.switch_team(n))
        self.team_var.set(store.current or "(unsaved)")

    # -- team actions ------------------------------------------------------------------
    def switch_team(self, name):
        store = self.app.team_store
        if store.current and store.current != name:
            store.put(store.current, self.app.team_members())
        store.current = name
        self.app.load_members(store.get(name)["members"])
        store.save()
        self.saved_note.configure(text="Switched to " + name)
        self.refresh()

    def save_team(self):
        store = self.app.team_store
        if not store.current:
            return self.new_team(from_current=True)
        store.put(store.current, self.app.team_members())
        store.save()
        self.saved_note.configure(text="Saved " + store.current)

    def new_team(self, from_current=False):
        store = self.app.team_store
        name = simpledialog.askstring("New team", "Name for the new team:", parent=self)
        if not name:
            return
        name = store.unique_name(name.strip())
        if store.current and not from_current:
            store.put(store.current, self.app.team_members())
            members = []
        else:
            members = self.app.team_members()
        store.put(name, members)
        store.current = name
        self.app.load_members(members)
        store.save()
        self.refresh()

    def rename_team(self):
        store = self.app.team_store
        if not store.current:
            return
        name = simpledialog.askstring("Rename team", "New name:", initialvalue=store.current, parent=self)
        if name and name.strip() != store.current:
            store.rename(store.current, store.unique_name(name.strip()))
            store.save()
            self.refresh()

    def duplicate_team(self):
        store = self.app.team_store
        name = store.unique_name((store.current or "Team") + " copy")
        store.put(name, self.app.team_members())
        store.current = name
        store.save()
        self.refresh()

    def delete_team(self):
        store = self.app.team_store
        if not store.current or not messagebox.askyesno("Delete team", "Delete %s?" % store.current, parent=self):
            return
        store.delete(store.current)
        if store.current:
            self.app.load_members(store.get(store.current)["members"])
        store.save()
        self.refresh()

    def import_paste(self):
        PasteDialog(self, "Import Showdown paste", "", self._do_import)

    def _do_import(self, text):
        members, warnings = teamlib.import_paste(text, self.app.calc)
        if not members:
            messagebox.showerror("Import", "No Pokémon found in that paste.\n" + "\n".join(warnings), parent=self)
            return False
        store = self.app.team_store
        if store.current:
            store.put(store.current, self.app.team_members())
        name = simpledialog.askstring("Import", "Save the imported team as:", parent=self,
                                      initialvalue=store.unique_name("Imported team"))
        if not name:
            return False
        name = store.unique_name(name.strip())
        store.put(name, members)
        store.current = name
        self.app.load_members(members)
        store.save()
        self.refresh()
        if warnings:
            messagebox.showwarning("Import", "Imported with notes:\n" + "\n".join(warnings[:15]), parent=self)
        return True

    def export_paste(self):
        members = self.app.team_members()
        full = [self.app._build_mon(s, True, fresh=True) for s in self.app.my_slots]
        text = teamlib.export_paste(members, full)
        PasteDialog(self, "Export Showdown paste (copied to clipboard)", text, None)
        self.clipboard_clear()
        self.clipboard_append(text)


class PasteDialog(tk.Toplevel):
    def __init__(self, page, title, text, on_ok):
        super().__init__(page)
        self.title(title)
        self.configure(bg=PANEL, padx=12, pady=10)
        self.transient(page.winfo_toplevel())
        self.on_ok = on_ok
        tk.Label(self, text=("Paste a team from Pokémon Showdown below." if on_ok else
                             "This is already on your clipboard - paste it into Showdown's teambuilder."),
                 bg=PANEL, fg=TEXT, font=("Segoe UI", 10)).pack(anchor="w")
        self.box = tk.Text(self, width=60, height=26, font=("Consolas", 10), relief="flat")
        self.box.pack(fill="both", expand=True, pady=8)
        self.box.insert("1.0", text)
        bar = tk.Frame(self, bg=PANEL)
        bar.pack(fill="x")
        if on_ok:
            tk.Button(bar, text="Import", command=self._ok, **dict(BTN, bg=STATUS_COLORS["bring"])).pack(side="left")
        tk.Button(bar, text="Close" if not on_ok else "Cancel", command=self.destroy, **BTN).pack(side="left", padx=8)
        self.box.focus_set()
        self.grab_set()

    def _ok(self):
        if self.on_ok(self.box.get("1.0", "end")):
            self.destroy()
