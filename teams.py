"""Saved teams (teams.json in the data folder) and Showdown paste import / export.

A team member is stored exactly like a box on the Team Preview tab:
    {"name": "Garchomp", "item": "Life Orb",
     "set": {"nature": "Jolly", "sps": {"atk": 32, "spe": 32, "hp": 2},
             "ability": "Rough Skin", "moves": ["Earthquake", ...]}  or None for the default set}
"""
import json
import os
import re

import damage_calc as dc

STAT_NAMES = {"hp": "HP", "atk": "Atk", "def": "Def", "spa": "SpA", "spd": "SpD", "spe": "Spe"}
STAT_BY_NAME = {v.lower(): k for k, v in STAT_NAMES.items()}


class TeamStore:
    def __init__(self, path):
        self.path = path
        self.teams = []      # [{"name": str, "members": [member x6]}]
        self.current = None  # name of the team on the Team Preview tab
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            self.teams = [t for t in data.get("teams", []) if isinstance(t, dict) and t.get("name")]
            self.current = data.get("current")
        except (OSError, ValueError):
            self.teams, self.current = [], None

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"current": self.current, "teams": self.teams}, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def names(self):
        return [t["name"] for t in self.teams]

    def get(self, name):
        return next((t for t in self.teams if t["name"] == name), None)

    def put(self, name, members):
        t = self.get(name)
        if t is None:
            t = {"name": name}
            self.teams.append(t)
        t["members"] = [dict(m) for m in members][:6]
        return t

    def unique_name(self, base):
        name, n = base, 2
        while self.get(name):
            name, n = "%s (%d)" % (base, n), n + 1
        return name

    def rename(self, old, new):
        t = self.get(old)
        if t:
            t["name"] = new
            if self.current == old:
                self.current = new

    def delete(self, name):
        self.teams = [t for t in self.teams if t["name"] != name]
        if self.current == name:
            self.current = self.teams[0]["name"] if self.teams else None


# ---------------------------------------------------------------------------
# Showdown paste format
# ---------------------------------------------------------------------------
def export_paste(members, full_sets):
    """members: team member dicts; full_sets: the effective set for each (from the app) or None."""
    blocks = []
    for m, st in zip(members, full_sets):
        if not m.get("name"):
            continue
        species = (st or {}).get("species") or m["name"]
        if "-Mega" in species and (st or {}).get("base_species"):
            species = st["base_species"]  # Showdown teams list the base form holding the stone
        item = (st or {}).get("item") or m.get("item") or ""
        lines = [species + (" @ " + item if item else "")]
        if st:
            if st.get("ability"):
                lines.append("Ability: " + st["ability"])
            lines.append("Level: 50")
            sps = [(k, st["sps"].get(k, 0)) for k in STAT_NAMES if st["sps"].get(k)]
            if sps:
                # Showdown stores Champions stat points in the EVs field
                lines.append("EVs: " + " / ".join("%d %s" % (v, STAT_NAMES[k]) for k, v in sps))
            if st.get("nature"):
                lines.append(st["nature"] + " Nature")
            lines += ["- " + mv for mv in st.get("moves", []) if mv]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def import_paste(text, calc):
    """Parse a Showdown paste. Returns (members, warnings)."""
    members, warnings = [], []
    for block in re.split(r"\n\s*\n", text.strip().replace("\r", "")):
        lines = [l.strip() for l in block.strip().split("\n") if l.strip()]
        if not lines:
            continue
        head = lines[0]
        item = ""
        if " @ " in head:
            head, item = head.rsplit(" @ ", 1)
        head = re.sub(r"\s*\((M|F)\)\s*$", "", head.strip())
        m = re.match(r"^.*\(([^()]+)\)\s*$", head)  # "Nickname (Species)"
        species_txt = m.group(1) if m else head
        species = calc.species_name(species_txt)
        if not species:
            warnings.append("Unknown Pokémon: " + species_txt)
            continue
        ability, nature, sps, moves, evs_seen = "", "", {}, [], False
        for line in lines[1:]:
            low = line.lower()
            if low.startswith("ability:"):
                ability = calc.ability_name(line.split(":", 1)[1].strip()) or line.split(":", 1)[1].strip()
            elif low.startswith(("evs:", "sps:")):
                evs_seen = True
                for part in line.split(":", 1)[1].split("/"):
                    pm = re.match(r"\s*(\d+)\s+(\w+)", part)
                    if pm and pm.group(2).lower() in STAT_BY_NAME:
                        sps[STAT_BY_NAME[pm.group(2).lower()]] = int(pm.group(1))
            elif low.endswith(" nature"):
                nature = calc.nature_name(line[:-7].strip()) or ""
            elif line.startswith(("-", "~")):
                mv = line[1:].strip()
                mv = re.sub(r"\s*\[.*\]$", "", mv)  # "Hidden Power [Fire]"
                name = calc.move_name(mv)
                if name:
                    moves.append(name)
                else:
                    warnings.append("%s: unknown move %s" % (species, mv))
        if evs_seen and any(v > dc.MAX_SP_PER_STAT for v in sps.values()):
            # real EVs (0-252) from another game: convert to stat points (about 8 EVs each)
            sps = {k: min(dc.MAX_SP_PER_STAT, round(v / 8)) for k, v in sps.items()}
        total = sum(sps.values())
        if total > dc.MAX_SP_TOTAL:
            warnings.append("%s: %d stat points (max %d)" % (species, total, dc.MAX_SP_TOTAL))
        item_name = calc.item_name(item) or item
        if item and not calc.item_name(item):
            warnings.append("%s: item %s isn't in Champions" % (species, item))
        custom = None
        if ability or nature or evs_seen or moves:
            custom = {"nature": nature or None, "sps": sps, "ability": ability, "moves": moves[:4]}
        display = species
        if "-Mega" in species:
            display = re.sub(r"^(.*?)-(?:M-|F-)?Mega(?:-([XYZ]))?$",
                             lambda mm: "Mega " + mm.group(1) + (" " + mm.group(2) if mm.group(2) else ""), species)
        members.append({"name": display, "item": item_name, "set": custom})
        if len(members) == 6:
            break
    return members, warnings
