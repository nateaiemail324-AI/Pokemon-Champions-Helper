"""
Champions Team Planner - data database
--------------------------------------
Everything the planner knows about the metagame lives in one SQLite file,
champions.db. It replaces the old matchup CSV and can be read and edited with
the app's Data tab, or any SQLite tool (e.g. the free "DB Browser for SQLite").

Tables
  pokemon        one row per Pokemon: types, base stats, usage % (Doubles / Singles),
                 and which regulation added it
  sets           the set the damage calc assumes for each Pokemon and format:
                 Smogon's MOST USED item, ability, nature + stat points and moves
                 (rank 1), followed by Smogon's written analysis sets
  usage_detail   the usage percentages behind those sets (every item, ability,
                 spread, move and teammate seen on Smogon's ladder)
  matchups       every Pokemon vs every Pokemon, computed with the damage calc
                 from the rank-1 sets (one row per pair; see the view below)
  meta           where the data came from and when it was built
Views
  all_matchups   matchups from both sides (A vs B and B vs A)
  best_matchups  each Pokemon's 10 best matchups in each format

Build it with:  python tools/build_db.py   (see that file for options)
"""
import json
import os
import re
import sqlite3
import time

import damage_calc as dc

FORMATS = ("doubles", "singles")
STAT_COLS = ("hp", "atk", "def", "spa", "spd", "spe")
SP_COLS = tuple("sp_" + s for s in STAT_COLS)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS pokemon (
    name          TEXT PRIMARY KEY,   -- name used by the damage calc, e.g. 'Charizard-Mega-Y'
    display       TEXT,               -- friendly name, e.g. 'Mega Charizard Y'
    type1         TEXT,
    type2         TEXT,
    hp INTEGER, atk INTEGER, def INTEGER, spa INTEGER, spd INTEGER, spe INTEGER,
    base_total    INTEGER,
    ability       TEXT,               -- default ability (Megas: their Mega ability)
    weight_kg     REAL,
    base_species  TEXT,
    is_mega       INTEGER DEFAULT 0,
    added_in      TEXT,               -- regulation that added it ('Reg M-D' for the newest additions)
    usage_doubles REAL DEFAULT 0,     -- % of teams on Smogon's VGC ladder
    usage_singles REAL DEFAULT 0      -- % of teams on Smogon's Battle Stadium Singles ladder
);
CREATE TABLE IF NOT EXISTS sets (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    pokemon  TEXT NOT NULL,
    format   TEXT NOT NULL,           -- 'doubles' or 'singles'
    rank     INTEGER NOT NULL,        -- 1 = the set the damage calc uses
    name     TEXT,
    usage    REAL,                    -- usage % of this Pokemon in the format
    item     TEXT, ability TEXT, nature TEXT,
    sp_hp INTEGER DEFAULT 0, sp_atk INTEGER DEFAULT 0, sp_def INTEGER DEFAULT 0,
    sp_spa INTEGER DEFAULT 0, sp_spd INTEGER DEFAULT 0, sp_spe INTEGER DEFAULT 0,
    move1 TEXT, move2 TEXT, move3 TEXT, move4 TEXT,
    source   TEXT,
    edited   INTEGER DEFAULT 0        -- 1 once you change it by hand
);
CREATE INDEX IF NOT EXISTS sets_lookup ON sets (pokemon, format, rank);
CREATE TABLE IF NOT EXISTS usage_detail (
    pokemon  TEXT NOT NULL,
    format   TEXT NOT NULL,
    category TEXT NOT NULL,           -- 'item', 'ability', 'spread', 'move', 'teammate'
    value    TEXT NOT NULL,
    percent  REAL
);
CREATE INDEX IF NOT EXISTS usage_lookup ON usage_detail (pokemon, format, category);
CREATE TABLE IF NOT EXISTS matchups (
    a        TEXT NOT NULL,           -- always sorted so a < b; see the all_matchups view
    b        TEXT NOT NULL,
    format   TEXT NOT NULL,
    score    REAL,                    -- -2 ... +2 from a's point of view
    verdict  TEXT,
    net      REAL,                    -- (a's damage % - b's damage %) / 100, tiebreaker
    a_move TEXT, a_damage TEXT, a_ko TEXT,
    b_move TEXT, b_damage TEXT, b_ko TEXT,
    faster   TEXT,
    PRIMARY KEY (a, b, format)
) WITHOUT ROWID;
CREATE VIEW IF NOT EXISTS all_matchups AS
    SELECT a AS pokemon, b AS opponent, format, score, verdict, net,
           a_move AS my_move, a_damage AS my_damage, a_ko AS my_ko,
           b_move AS their_move, b_damage AS their_damage, b_ko AS their_ko, faster
      FROM matchups
    UNION ALL
    SELECT b, a, format, -score,
           CASE verdict WHEN 'Strongly favored' THEN 'Strongly unfavored'
                        WHEN 'Favored' THEN 'Unfavored'
                        WHEN 'Unfavored' THEN 'Favored'
                        WHEN 'Strongly unfavored' THEN 'Strongly favored' ELSE verdict END,
           -net, b_move, b_damage, b_ko, a_move, a_damage, a_ko, faster
      FROM matchups;
CREATE VIEW IF NOT EXISTS best_matchups AS
    SELECT * FROM (
        SELECT pokemon, format, opponent, score, verdict, my_move, my_damage, my_ko,
               ROW_NUMBER() OVER (PARTITION BY pokemon, format ORDER BY score DESC, net DESC) AS place
          FROM all_matchups)
     WHERE place <= 10;
"""


def verdict_for(score):
    if score >= 1.5:
        return "Strongly favored"
    if score > 0.25:
        return "Favored"
    if score <= -1.5:
        return "Strongly unfavored"
    if score < -0.25:
        return "Unfavored"
    return "Even"


def display_name(species):
    """'Charizard-Mega-Y' -> 'Mega Charizard Y', 'Meowstic-M-Mega' -> 'Mega Meowstic'."""
    m = re.match(r"^(.*?)-(?:M-|F-)?Mega(?:-([XYZ]))?$", species)
    if m:
        return "Mega " + m.group(1) + (" " + m.group(2) if m.group(2) else "")
    m = re.match(r"^(.*?)-(\w+)-Mega$", species)  # e.g. Tatsugiri-Curly-Mega
    if m:
        return "Mega %s-%s" % (m.group(1), m.group(2))
    return species


def connect(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


# ---------------------------------------------------------------------------
# Reading (used by the app)
# ---------------------------------------------------------------------------
class Database:
    def __init__(self, path):
        self.path = path
        self.con = connect(path)
        self.reload()

    def reload(self):
        con = self.con
        self.pokemon = {r["name"]: dict(r) for r in con.execute("SELECT * FROM pokemon")}
        self.by_display = {}
        for name, r in self.pokemon.items():
            self.by_display[dc.toid(r["display"] or name)] = name
            self.by_display.setdefault(dc.toid(name), name)
        self._sets = {}
        for r in con.execute("SELECT * FROM sets ORDER BY rank, id"):
            self._sets.setdefault((r["pokemon"], r["format"]), []).append(dict(r))
        self._match = {}
        self._net = {}
        for r in con.execute("SELECT a, b, format, score, net FROM matchups"):
            self._match[(r["a"], r["b"], r["format"])] = r["score"]
            self._net[(r["a"], r["b"], r["format"])] = r["net"] or 0.0
        self.meta = {r["key"]: r["value"] for r in con.execute("SELECT * FROM meta")}

    def close(self):
        self.con.close()

    # -- names ----------------------------------------------------------
    @property
    def names(self):
        """Friendly names for the search boxes."""
        return sorted((r["display"] or n for n, r in self.pokemon.items()), key=str.lower)

    def resolve(self, name):
        if not name:
            return None
        return self.by_display.get(dc.toid(name))

    def display(self, species):
        r = self.pokemon.get(species)
        return (r["display"] if r else None) or species

    # -- usage / matchups ---------------------------------------------------
    def usage(self, species, fmt):
        r = self.pokemon.get(species)
        return (r["usage_" + fmt] or 0.0) if r else 0.0

    def threat_weight(self, species, fmt):
        """How likely the opponent is to bring it: 1x unused ... 3x the most used."""
        top = max((r["usage_" + fmt] or 0.0) for r in self.pokemon.values()) or 1.0
        return 1.0 + 2.0 * self.usage(species, fmt) / top

    def score(self, a, b, fmt):
        if a is None or b is None:
            return None
        if a == b:
            return 0.0
        if a < b:
            return self._match.get((a, b, fmt))
        s = self._match.get((b, a, fmt))
        return None if s is None else -s

    def net(self, a, b, fmt):
        if a is None or b is None or a == b:
            return 0.0
        return self._net.get((a, b, fmt), 0.0) if a < b else -self._net.get((b, a, fmt), 0.0)

    def detail(self, species, fmt, category, limit=10):
        return [(r["value"], r["percent"]) for r in self.con.execute(
            "SELECT value, percent FROM usage_detail WHERE pokemon=? AND format=? AND category=? "
            "ORDER BY percent DESC LIMIT ?", (species, fmt, category, limit))]

    def top_pokemon(self, fmt, limit=50):
        rows = sorted(self.pokemon.values(), key=lambda r: -(r["usage_" + fmt] or 0.0))
        return [r["name"] for r in rows[:limit] if (r["usage_" + fmt] or 0) > 0]

    # -- sets -----------------------------------------------------------------
    def sets_for(self, species, fmt):
        return self._sets.get((species, fmt), [])

    def default_set(self, species, doubles=True):
        """Rank-1 set in the format, else the other format's; None if the DB has none."""
        fmts = ("doubles", "singles") if doubles else ("singles", "doubles")
        for fmt in fmts:
            rows = self.sets_for(species, fmt)
            if rows:
                r = rows[0]
                sps = {s: int(r["sp_" + s] or 0) for s in STAT_COLS if r["sp_" + s]}
                moves = [r["move%d" % i] for i in range(1, 5) if r["move%d" % i]]
                src = r["source"] or "database"
                if fmt != fmts[0]:
                    src += " (%s set)" % fmt
                return {"nature": r["nature"] or "Serious", "sps": sps, "ability": r["ability"] or "",
                        "item": r["item"] or "", "moves": moves, "source": src,
                        "usage": r["usage"] or 0.0}
        return None

    def apply_to(self, calc):
        """Make the damage calc use this database: its base stats/types and its sets."""
        for name, r in self.pokemon.items():
            sp = calc.species.get(name)
            if sp is None:
                continue
            sp["bs"] = {"hp": r["hp"], "at": r["atk"], "df": r["def"], "sa": r["spa"],
                        "sd": r["spd"], "sp": r["spe"]}
            sp["types"] = [t for t in (r["type1"], r["type2"]) if t]
            if r["weight_kg"]:
                sp["weightkg"] = r["weight_kg"]
            if r["ability"]:
                sp.setdefault("abilities", {})["0"] = r["ability"]

        def source(species, doubles):
            found = self.default_set(species, doubles)
            if found:
                found = dict(found)
                found["moves"] = [m for m in (calc.move_name(x) for x in found["moves"]) if m]
                found["ability"] = calc.ability_name(found["ability"]) or found["ability"]
                if "-Mega" in species:  # a Mega always has its own ability
                    found["ability"] = calc.species[species].get("abilities", {}).get("0", found["ability"])
            return found
        calc.set_source = source

    # -- editing --------------------------------------------------------------
    def update_row(self, table, key, values):
        """Write edited cells. `key` is {column: value} identifying the row."""
        if table not in ("pokemon", "sets", "meta"):
            raise ValueError("table is read-only: " + table)
        cols = ", ".join("%s=?" % c for c in values)
        where = " AND ".join("%s=?" % c for c in key)
        if table == "sets" and "edited" not in values:
            cols += ", edited=1"
        self.con.execute("UPDATE %s SET %s WHERE %s" % (table, cols, where),
                         list(values.values()) + list(key.values()))
        self.con.commit()


# ---------------------------------------------------------------------------
# Building (tools/build_db.py and the app's "Recalculate matchups" button)
# ---------------------------------------------------------------------------
def _pct_table(block, total):
    rows = sorted(block.items(), key=lambda kv: -kv[1])
    return [(k, 100.0 * v / total) for k, v in rows if total and v > 0]


def import_usage(con, calc, fmt, chaos_path, label):
    """Load one Smogon 'chaos' usage file: usage %, the most-used set, and the details."""
    with open(chaos_path, encoding="utf-8") as f:
        chaos = json.load(f)
    con.execute("DELETE FROM usage_detail WHERE format=?", (fmt,))
    con.execute("DELETE FROM sets WHERE format=? AND rank=1 AND edited=0", (fmt,))
    con.execute("UPDATE pokemon SET usage_%s=0" % fmt)
    by_id_item = {dc.toid(i): i for i in calc.items}
    count = 0
    for raw_name, d in chaos["data"].items():
        species = calc.species_name(raw_name)
        if not species:
            continue
        total = sum(d.get("Abilities", {}).values()) or sum(d.get("Items", {}).values()) or 1.0
        usage = 100.0 * d.get("usage", 0.0)
        con.execute("UPDATE pokemon SET usage_%s=? WHERE name=?" % fmt, (usage, species))
        details = []
        items = [(by_id_item.get(k, k), p) for k, p in _pct_table(d.get("Items", {}), total)
                 if k not in ("nothing", "")]
        abilities = [(calc.ability_name(k) or k, p) for k, p in _pct_table(d.get("Abilities", {}), total)]
        moves = [(calc.move_name(k) or k, p) for k, p in _pct_table(d.get("Moves", {}), total) if k]
        spreads = _pct_table(d.get("Spreads", {}), total)
        mates = [(calc.species_name(k) or k, p) for k, p in _pct_table(d.get("Teammates", {}), total)]
        for cat, rows, keep in (("item", items, 15), ("ability", abilities, 5), ("move", moves, 20),
                                ("spread", spreads, 15), ("teammate", mates, 20)):
            details += [(species, fmt, cat, v, round(p, 3)) for v, p in rows[:keep]]
        con.executemany("INSERT INTO usage_detail VALUES (?,?,?,?,?)", details)

        # Most used set: top item, ability, spread and the 4 most used damaging/utility moves
        if con.execute("SELECT 1 FROM sets WHERE pokemon=? AND format=? AND rank=1 AND edited=1",
                       (species, fmt)).fetchone():
            count += 1
            continue
        nature, sps = "Serious", [0] * 6
        if spreads:
            nat, nums = spreads[0][0].split(":")
            nature = nat
            sps = [int(x) for x in nums.split("/")]
        top_moves = [m for m, _ in moves if m in calc.moves][:4]
        con.execute(
            "INSERT INTO sets (pokemon, format, rank, name, usage, item, ability, nature, "
            + ", ".join(SP_COLS) + ", move1, move2, move3, move4, source) "
            "VALUES (?,?,1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (species, fmt, "Most used (%s)" % label, round(usage, 3),
             items[0][0] if items else "", abilities[0][0] if abilities else "", nature, *sps,
             *(top_moves + [""] * 4)[:4], "Smogon usage stats: " + label))
        count += 1
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", ("usage_" + fmt, label))
    return count


def build(db_path, calc_json, usage_files, new_species=(), progress=print):
    """Create champions.db from the calc data, Smogon usage files and Smogon analysis sets.

    usage_files: {'doubles': (path, label), 'singles': (path, label)}"""
    if os.path.exists(db_path):
        os.remove(db_path)
    calc = dc.Data(calc_json)
    con = connect(db_path)
    new_species = set(new_species)
    rows = []
    for name, sp in calc.species.items():
        bs = {dc.SHORT[k]: v for k, v in sp["bs"].items() if k in dc.SHORT}
        types = list(sp["types"]) + [None]
        rows.append((name, display_name(name), types[0], types[1], *[bs.get(s, 0) for s in STAT_COLS],
                     sum(bs.get(s, 0) for s in STAT_COLS), sp.get("abilities", {}).get("0", ""),
                     sp.get("weightkg"), sp.get("baseSpecies") or "", 1 if "-Mega" in name else 0,
                     "Reg M-D" if name in new_species else ""))
    con.executemany("INSERT INTO pokemon (name, display, type1, type2, hp, atk, def, spa, spd, spe, "
                    "base_total, ability, weight_kg, base_species, is_mega, added_in) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    progress("pokemon: %d" % len(rows))

    for fmt, (path, label) in usage_files.items():
        n = import_usage(con, calc, fmt, path, label)
        progress("%s usage sets: %d" % (fmt, n))

    # Smogon's written analysis sets as rank 2+ (and rank 1 where there are no usage stats)
    for species, sets in calc.sets.items():
        if species not in calc.species:
            continue
        for fmt, prefixes in (("doubles", ("VGC",)), ("singles", ("BSS", "OU"))):
            rank = 2 if con.execute("SELECT 1 FROM sets WHERE pokemon=? AND format=? AND rank=1",
                                    (species, fmt)).fetchone() else 1
            for set_name, s in sets.items():
                if not set_name.startswith(prefixes):
                    continue
                c = calc._clean_set(species, s, "Smogon analysis: " + set_name)
                con.execute(
                    "INSERT INTO sets (pokemon, format, rank, name, usage, item, ability, nature, "
                    + ", ".join(SP_COLS) + ", move1, move2, move3, move4, source) "
                    "VALUES (" + ",".join("?" * 19) + ")",
                    (species, fmt, rank, set_name, None, c["item"], c["ability"], c["nature"],
                     *[c["sps"].get(x, 0) for x in STAT_COLS], *(c["moves"] + [""] * 4)[:4], c["source"]))
                rank += 1

    # Everything else gets a generated set so the calc always has something
    for species in calc.species:
        for fmt in FORMATS:
            if con.execute("SELECT 1 FROM sets WHERE pokemon=? AND format=?", (species, fmt)).fetchone():
                continue
            g = calc._generated_set(species)
            con.execute(
                "INSERT INTO sets (pokemon, format, rank, name, usage, item, ability, nature, "
                + ", ".join(SP_COLS) + ", move1, move2, move3, move4, source) "
                "VALUES (?,?,1,?,0,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (species, fmt, "Generated", g["item"], g["ability"], g["nature"],
                 *[g["sps"].get(x, 0) for x in STAT_COLS], *(g["moves"] + [""] * 4)[:4],
                 "Generated from base stats and learnset (no Smogon data yet)"))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('built', ?)", (time.strftime("%Y-%m-%d %H:%M"),))
    con.commit()
    con.close()
    recompute_matchups(db_path, calc_json, progress=progress)
    con = sqlite3.connect(db_path)
    con.execute("VACUUM")
    con.close()


def recompute_matchups(db_path, calc_json, formats=FORMATS, progress=print, cancel=lambda: False):
    """Every Pokemon vs every Pokemon with the damage calc, using each one's rank-1 set."""
    db = Database(db_path)
    calc = dc.Data(calc_json)
    db.apply_to(calc)
    names = sorted(n for n in db.pokemon if n in calc.species)
    con = db.con
    for fmt in formats:
        doubles = fmt == "doubles"
        field = dc.Field(doubles=doubles)
        mons = {}
        for n in names:
            st = calc.default_set(n, doubles)
            try:
                mons[n] = (dc.Pokemon(calc, n, st["nature"], st["sps"], st["ability"], st["item"]), st["moves"])
            except Exception:
                pass
        keys = sorted(mons)
        rows, total, done = [], len(keys) * (len(keys) - 1) // 2, 0
        t0 = time.time()
        for i, a in enumerate(keys):
            pa, ma = mons[a]
            for b in keys[i + 1:]:
                pb, mb = mons[b]
                try:
                    d = dc.duel(calc, pa, ma, pb, mb, field)
                except Exception:
                    continue
                mine, theirs = d["mine"], d["theirs"]

                def dmg(r):
                    if r is None:
                        return "", "0%", "no damage", 0.0
                    lo, hi = r.percent_range()
                    n, ch = r.ko_chance()
                    if n == 0:
                        ko = "5+ hits"
                    else:
                        label = "OHKO" if n == 1 else "%dHKO" % n
                        ko = label if ch >= 0.9995 else "%d%% %s" % (min(99, max(1, round(ch * 100))), label)
                    return r.move.name, "%.1f-%.1f%%" % (lo, hi), ko, (lo + hi) / 2
                am, ad, ak, aavg = dmg(mine)
                bm, bd, bk, bavg = dmg(theirs)
                faster = a if d["first"] > 0 else b if d["first"] < 0 else "tie"
                rows.append((a, b, fmt, round(d["score"], 3), verdict_for(d["score"]),
                             round((aavg - bavg) / 100, 4), am, ad, ak, bm, bd, bk, faster))
            done += len(keys) - i - 1
            if cancel():
                db.close()
                return False
            if i % 20 == 0:
                progress("%s matchups: %d / %d (%.0fs)" % (fmt, done, total, time.time() - t0))
        con.execute("DELETE FROM matchups WHERE format=?", (fmt,))
        con.executemany("INSERT INTO matchups VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)",
                    ("matchups_" + fmt, time.strftime("%Y-%m-%d %H:%M")))
        con.commit()
        progress("%s matchups: %d rows" % (fmt, len(rows)))
    db.close()
    return True
