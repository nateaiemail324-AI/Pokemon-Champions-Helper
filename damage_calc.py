"""
Pokémon Champions damage calculator for the Team Planner.

A Python port of the Champions mechanics in Smogon's damage calculator
(@smogon/calc 0.12, src/mechanics/champions.ts + helpers), so damage numbers
follow the same formula as https://calc.pokemonshowdown.com in Champions mode:
level 50, stat points (max 32 per stat) instead of EVs, 16 damage rolls.

Data (base stats, moves, items, abilities, type chart, natures, Smogon sets and
learnsets) comes from champions_data.json, built from Smogon's data files.
"""
import json
import math
import os
import re
import sys
import unicodedata

STATS = ("hp", "atk", "def", "spa", "spd", "spe")
SHORT = {"hp": "hp", "at": "atk", "df": "def", "sa": "spa", "sd": "spd", "sp": "spe"}
STAT_LABEL = {"hp": "HP", "atk": "Atk", "def": "Def", "spa": "SpA", "spd": "SpD", "spe": "Spe"}
MAX_SP_PER_STAT = 32
MAX_SP_TOTAL = 66

WEATHERS = ("None", "Sun", "Rain", "Sand", "Snow")
TERRAINS = ("None", "Electric", "Grassy", "Psychic", "Misty")

ITEM_BOOST_TYPE = {
    "Draco Plate": "Dragon", "Dragon Fang": "Dragon", "Dread Plate": "Dark", "Black Glasses": "Dark",
    "Earth Plate": "Ground", "Soft Sand": "Ground", "Fist Plate": "Fighting", "Black Belt": "Fighting",
    "Flame Plate": "Fire", "Charcoal": "Fire", "Icicle Plate": "Ice", "Never-Melt Ice": "Ice",
    "Insect Plate": "Bug", "Silver Powder": "Bug", "Iron Plate": "Steel", "Metal Coat": "Steel",
    "Meadow Plate": "Grass", "Rose Incense": "Grass", "Miracle Seed": "Grass", "Mind Plate": "Psychic",
    "Odd Incense": "Psychic", "Twisted Spoon": "Psychic", "Fairy Feather": "Fairy", "Pixie Plate": "Fairy",
    "Sky Plate": "Flying", "Sharp Beak": "Flying", "Splash Plate": "Water", "Sea Incense": "Water",
    "Wave Incense": "Water", "Mystic Water": "Water", "Spooky Plate": "Ghost", "Spell Tag": "Ghost",
    "Stone Plate": "Rock", "Rock Incense": "Rock", "Hard Stone": "Rock", "Toxic Plate": "Poison",
    "Poison Barb": "Poison", "Zap Plate": "Electric", "Magnet": "Electric", "Silk Scarf": "Normal",
    "Pink Bow": "Normal", "Polkadot Bow": "Normal",
}
BERRY_RESIST_TYPE = {
    "Chilan Berry": "Normal", "Occa Berry": "Fire", "Passho Berry": "Water", "Wacan Berry": "Electric",
    "Rindo Berry": "Grass", "Yache Berry": "Ice", "Chople Berry": "Fighting", "Kebia Berry": "Poison",
    "Shuca Berry": "Ground", "Coba Berry": "Flying", "Payapa Berry": "Psychic", "Tanga Berry": "Bug",
    "Charti Berry": "Rock", "Kasib Berry": "Ghost", "Haban Berry": "Dragon", "Colbur Berry": "Dark",
    "Babiri Berry": "Steel", "Roseli Berry": "Fairy",
}
SEED_BOOSTED_STAT = {"Electric Seed": "def", "Grassy Seed": "def", "Misty Seed": "spd", "Psychic Seed": "spd"}
EV_ITEMS = ("Macho Brace", "Power Anklet", "Power Band", "Power Belt", "Power Bracer", "Power Lens",
            "Power Weight")

DEFENDER_IGNORABLE = {
    'Aura Guard', 'Armor Tail', 'Aroma Veil', 'Battle Armor', 'Big Pecks', 'Bulletproof', 'Clear Body',
    'Contrary', 'Damp', 'Disguise', 'Dry Skin', 'Earth Eater', 'Eelevate', 'Filter', 'Flash Fire',
    'Flower Veil', 'Fluffy', 'Friend Guard', 'Fur Coat', 'Grass Pelt', 'Guard Dog', 'Heatproof',
    'Heavy Metal', 'Hyper Cutter', 'Illuminate', 'Immunity', 'Inner Focus', 'Insomnia', 'Keen Eye',
    'Leaf Guard', 'Levitate', 'Light Metal', 'Lightning Rod', 'Limber', 'Magic Bounce', 'Magma Armor',
    'Marvel Scale', 'Mirror Armor', 'Motor Drive', 'Multiscale', 'Oblivious', 'Overcoat', 'Own Tempo',
    'Punk Rock', 'Purifying Salt', 'Queenly Majesty', 'Sand Veil', 'Sap Sipper', 'Shell Armor',
    'Shield Dust', 'Snow Cloak', 'Solid Rock', 'Soundproof', 'Sticky Hold', 'Storm Drain', 'Sturdy',
    'Sweet Veil', 'Tangled Feet', 'Telepathy', 'Thermal Exchange', 'Thick Fat', 'Unaware', 'Vital Spirit',
    'Volt Absorb', 'Water Absorb', 'Water Bubble', 'Water Veil', 'White Smoke',
}

# Moves never picked automatically for a default moveset (charge turns, self-KO, situational, etc.)
AUTO_MOVE_BLACKLIST = {
    "Hyper Beam", "Giga Impact", "Explosion", "Self-Destruct", "Focus Punch", "Future Sight",
    "Dream Eater", "Belch", "Last Resort", "Synchronoise", "Sky Attack", "Solar Beam", "Solar Blade",
    "Meteor Beam", "Electro Shot", "Skull Bash", "Razor Wind", "Fly", "Dig", "Dive", "Bounce",
    "Phantom Force", "Shadow Force", "Steel Beam", "Mind Blown", "Final Gambit", "Misty Explosion",
    "Fake Out", "First Impression", "Burn Up", "Double Shock", "Head Smash", "Outrage", "Thrash",
    "Petal Dance", "Fling", "Natural Gift", "Hard Press", "Steel Roller", "Poltergeist", "Rollout",
    "Ice Ball", "Fury Cutter", "Uproar", "Seismic Toss", "Night Shade", "Super Fang", "Endeavor",
    "Counter", "Mirror Coat", "Metal Burst", "Bide", "Snore", "Sucker Punch", "Upper Hand",
    "Freeze Shock", "Ice Burn", "Geomancy", "Blast Burn", "Hydro Cannon", "Frenzy Plant",
    "Prismatic Laser", "Eternabeam", "Roar of Time", "Rock Wrecker",
}


def toid(text):
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def poke_round(num):
    """Game Freak rounds DOWN on .5"""
    frac = num - math.floor(num)
    return math.ceil(num) if frac > 0.5 else math.floor(num)


def OF16(n):
    return n % 65536 if n > 65535 else n


def OF32(n):
    return n % 4294967296 if n > 4294967295 else n


def chain_mods(mods, lower, upper):
    m = 4096
    for mod in mods:
        if mod != 4096:
            m = (m * mod + 2048) >> 12
    return max(min(m, upper), lower)


def modified_stat(stat, boost):
    table = [(2, 8), (2, 7), (2, 6), (2, 5), (2, 4), (2, 3), (2, 2),
             (3, 2), (4, 2), (5, 2), (6, 2), (7, 2), (8, 2)]
    num, den = table[6 + boost]
    return OF16(stat * num) // den


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
class Data:
    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        self.species = d["species"]
        self.moves = d["moves"]
        self.types = d["types"]
        self.items = sorted(set(d["items"]))
        self.mega_stones = d["megaStones"]
        self.abilities = sorted(set(d["abilities"]))
        self.natures = d["natures"]
        self.sets = d["sets"]
        self.learnsets = d["learnsets"]
        self._species_by_id = {toid(n): n for n in self.species}
        self._moves_by_id = {toid(n): n for n in self.moves}
        self._items_by_id = {toid(n): n for n in self.items}
        self._abilities_by_id = {toid(n): n for n in self.abilities}
        self._natures_by_id = {toid(n): n for n in self.natures}
        self.set_source = None  # optional callable(species, doubles) -> set dict (e.g. the usage database)

    # -- name lookups -------------------------------------------------------
    def species_name(self, name):
        """Map a display name ('Mega Charizard Y', "Farfetch'd") to the calc's species name."""
        if not name:
            return None
        raw = str(name).strip()
        m = re.match(r"(?i)mega (.+?)(?: ([XYZ]))?$", raw)
        if m:
            base, suffix = m.group(1), m.group(2)
            for cand in (base + "-Mega" + ("-" + suffix if suffix else ""),
                         base + "-M-Mega" + ("-" + suffix if suffix else "")):
                hit = self._species_by_id.get(toid(cand))
                if hit:
                    return hit
        hit = self._species_by_id.get(toid(raw))
        if hit:
            return hit
        for alias in (raw + "-Both", raw + "-Shield"):
            hit = self._species_by_id.get(toid(alias))
            if hit:
                return hit
        return None

    def move_name(self, name):
        return self._moves_by_id.get(toid(name)) if name else None

    def item_name(self, name):
        return self._items_by_id.get(toid(name)) if name else None

    def ability_name(self, name):
        return self._abilities_by_id.get(toid(name)) if name else None

    def nature_name(self, name):
        return self._natures_by_id.get(toid(name)) if name else None

    def learnset_names(self, species):
        """Move names this species can learn (for the set editor); every move if unknown."""
        ids = self.learnsets.get(species)
        if not ids and "-Mega" in species:
            ids = self.learnsets.get(self.species[species].get("baseSpecies", ""))
        if not ids:
            return sorted(self.moves)
        return sorted({self._moves_by_id[i] for i in ids if i in self._moves_by_id})

    def effectiveness(self, move_type, def_type):
        return self.types.get(move_type, {}).get(def_type, 1)

    def mega_form(self, species, item):
        """If `item` is the Mega Stone for `species`, return the Mega form's name."""
        stones = self.mega_stones.get(item or "")
        if stones and species in stones:
            return stones[species]
        return None

    # -- sets ---------------------------------------------------------------
    def default_set(self, species, doubles=True):
        """The set the app assumes when you haven't entered your own.

        Smogon's Champions sets are used when available: VGC sets first in Doubles,
        Battle Stadium Singles sets first in Singles, then OU. Otherwise a sensible
        default is built from base stats and the Pokémon's learnset."""
        if self.set_source is not None:
            found = self.set_source(species, doubles)
            if found:
                return found
        sets = self.sets.get(species) or {}
        if not sets:
            base = self.species[species].get("baseSpecies")
            if base and base in self.sets:
                sets = {k: v for k, v in self.sets[base].items()}
        order = ("VGC", "BSS", "OU") if doubles else ("BSS", "OU", "VGC")
        for prefix in order:
            for set_name, s in sets.items():
                if set_name.startswith(prefix):
                    return self._clean_set(species, s, "Smogon: " + set_name)
        return self._generated_set(species)

    def _clean_set(self, species, s, source):
        sps = {SHORT[k]: v for k, v in (s.get("sps") or {}).items() if k in SHORT}
        moves = [m for m in (self.move_name(x) for x in s.get("moves", [])) if m]
        ability = self.ability_name(s.get("ability")) or self.species[species].get("abilities", {}).get("0", "")
        # A Mega form always has its own ability
        if "-Mega" in species:
            ability = self.species[species].get("abilities", {}).get("0", ability)
        item = s.get("item") or ""
        return {"nature": s.get("nature", "Serious"), "sps": sps, "ability": ability,
                "item": item, "moves": moves, "source": source}

    def _generated_set(self, species):
        sp = self.species[species]
        bs = {SHORT[k]: v for k, v in sp["bs"].items() if k in SHORT}
        physical = bs.get("atk", 0) >= bs.get("spa", 0)
        fast = bs.get("spe", 0) >= 80
        atk_stat = "atk" if physical else "spa"
        if fast:
            nature = ("Jolly" if physical else "Timid")
            sps = {atk_stat: 32, "spe": 32, "hp": 2}
        else:
            nature = ("Adamant" if physical else "Modest")
            sps = {atk_stat: 32, "hp": 32, "def": 2}
        moves = self.auto_moves(species, physical)
        return {"nature": nature, "sps": sps, "ability": sp.get("abilities", {}).get("0", ""),
                "item": "Sitrus Berry", "moves": moves, "source": "default (no Smogon set)"}

    def auto_moves(self, species, physical):
        """Strongest legal STAB moves plus the best coverage moves."""
        learn = self.learnsets.get(species) or []
        types = self.species[species]["types"]
        want = "Physical" if physical else "Special"
        cands = []
        for mid in learn:
            name = self._moves_by_id.get(mid)
            if not name or name in AUTO_MOVE_BLACKLIST:
                continue
            mv = self.moves[name]
            if mv["category"] != want or not mv["bp"] or mv["bp"] < 50:
                continue
            power = mv["bp"] * (mv["multihit"] if isinstance(mv["multihit"], int) else
                                (3 if mv["multihit"] else 1))
            if mv.get("recoil") or mv.get("selfDrop") or mv.get("hasCrashDamage"):
                power *= 0.85
            cands.append((power * (1.5 if mv["type"] in types else 1.0), name, mv["type"]))
        cands.sort(reverse=True)
        chosen, seen_types = [], set()
        for power, name, mtype in cands:  # one move per type, STAB first
            if mtype in seen_types:
                continue
            chosen.append(name)
            seen_types.add(mtype)
            if len(chosen) == 4:
                break
        return chosen


# ---------------------------------------------------------------------------
# Battle objects
# ---------------------------------------------------------------------------
class Pokemon:
    def __init__(self, data, species, nature="Serious", sps=None, ability="", item="",
                 boosts=None, status="", hp_percent=100.0, ability_on=False, mega=True):
        self.data = data
        mega = data.mega_form(species, item) if mega else None
        if mega:
            species = mega
        self.name = species
        sp = data.species[species]
        self.types = list(sp["types"])
        self.original_types = list(sp["types"])
        self.weightkg = sp.get("weightkg", 1)
        self.base = {SHORT[k]: v for k, v in sp["bs"].items() if k in SHORT}
        if "spa" not in self.base:  # gen 1 'sl' special stat never applies to Champions, but be safe
            self.base["spa"] = self.base["spd"] = sp["bs"].get("sl", 50)
        self.nature = data.nature_name(nature) or "Serious"
        self.sps = {s: int((sps or {}).get(s, 0)) for s in STATS}
        if "-Mega" in species:
            ability = sp.get("abilities", {}).get("0", ability)
        self.ability = ability or sp.get("abilities", {}).get("0", "")
        self.item = item or ""
        self.disabled_item = ""
        self.boosts = {s: 0 for s in STATS}
        self.boosts.update({k: int(v) for k, v in (boosts or {}).items() if k in STATS})
        self.status = status or ""
        self.ability_on = ability_on
        self.raw_stats = {s: self._calc_stat(s) for s in STATS}
        self.stats = dict(self.raw_stats)
        self.hp_percent = hp_percent

    def _calc_stat(self, stat):
        base = self.base[stat]
        sp = self.sps[stat]
        if stat == "hp":
            return base if base == 1 else base + sp + 75
        plus, minus = self.data.natures.get(self.nature, [None, None])
        n = 1.0 if plus == minus else 1.1 if plus == stat else 0.9 if minus == stat else 1.0
        return math.floor(n * (base + sp + 20))

    def clone(self):
        c = object.__new__(Pokemon)
        c.__dict__ = dict(self.__dict__)
        for k in ("types", "original_types"):
            c.__dict__[k] = list(self.__dict__[k])
        for k in ("base", "sps", "boosts", "raw_stats", "stats"):
            c.__dict__[k] = dict(self.__dict__[k])
        return c

    def max_hp(self):
        return self.raw_stats["hp"]

    def cur_hp(self):
        return max(1, math.floor(self.max_hp() * self.hp_percent / 100)) if self.hp_percent > 0 else 0

    def has_ability(self, *names):
        return self.ability in names

    def has_item(self, *names):
        return self.item in names

    def has_type(self, *types):
        return any(t in self.types for t in types)

    def has_status(self, *s):
        return self.status in s

    def named(self, *names):
        return self.name in names


class Move:
    def __init__(self, data, name, skill_link=False):
        md = data.moves[name]
        self.name = name
        self.original_name = name
        self.bp = md["bp"]
        self.type = md["type"]
        self.category = md["category"]
        self.target = md.get("target") or "any"
        self.priority = md.get("priority") or 0
        self.secondaries = md.get("secondaries")
        self.flags = dict(md.get("flags") or {})
        self.recoil = md.get("recoil")
        self.has_crash_damage = md.get("hasCrashDamage")
        self.is_crit = bool(md.get("willCrit"))
        self.breaks_protect = md.get("breaksProtect")
        self.ignore_defensive = md.get("ignoreDefensive")
        self.override_def_stat = md.get("overrideDefensiveStat")
        mh = md.get("multihit")
        if isinstance(mh, int):
            self.hits = mh
        elif isinstance(mh, list) and mh:
            self.hits = mh[1] if skill_link else mh[0] + 1
        else:
            self.hits = 1
        if not self.bp and toid(name) in ("return", "frustration"):
            self.bp = 102

    def clone(self):
        c = object.__new__(Move)
        c.__dict__ = dict(self.__dict__)
        c.flags = dict(self.flags)
        return c

    def named(self, *names):
        return self.name in names

    def has_type(self, *types):
        return self.type in types


class Side:
    def __init__(self, reflect=False, light_screen=False, aurora_veil=False, helping_hand=False,
                 friend_guard=False, tailwind=False):
        self.reflect = reflect
        self.light_screen = light_screen
        self.aurora_veil = aurora_veil
        self.helping_hand = helping_hand
        self.friend_guard = friend_guard
        self.tailwind = tailwind

    def clone(self):
        c = Side()
        c.__dict__ = dict(self.__dict__)
        return c


class Field:
    def __init__(self, doubles=True, weather="", terrain="", attacker_side=None, defender_side=None,
                 trick_room=False):
        self.doubles = doubles
        self.weather = "" if weather in ("", "None", None) else weather
        self.terrain = "" if terrain in ("", "None", None) else terrain
        self.attacker_side = attacker_side or Side()
        self.defender_side = defender_side or Side()
        self.trick_room = trick_room

    def clone(self):
        return Field(self.doubles, self.weather, self.terrain, self.attacker_side.clone(),
                     self.defender_side.clone(), self.trick_room)

    def swapped(self):
        """Same field seen from the other side (defender attacks attacker)."""
        f = self.clone()
        f.attacker_side, f.defender_side = f.defender_side, f.attacker_side
        return f

    def has_weather(self, *w):
        return self.weather in w

    def has_terrain(self, *t):
        return self.terrain in t


# ---------------------------------------------------------------------------
# Helpers (mechanics/util.ts)
# ---------------------------------------------------------------------------
def is_grounded(p, field):
    return (p.has_item("Iron Ball") or
            (not p.has_type("Flying") and not p.has_ability("Levitate", "Eelevate") and
             not p.has_item("Air Balloon")))


def final_speed(p, field, side):
    weather = field.weather or ""
    speed = modified_stat(p.raw_stats["spe"], p.boosts["spe"])
    mods = []
    if side.tailwind:
        mods.append(8192)
    if ((p.has_ability("Unburden") and p.ability_on) or
            (p.has_ability("Chlorophyll") and "Sun" in weather) or
            (p.has_ability("Sand Rush") and weather == "Sand") or
            (p.has_ability("Swift Swim") and "Rain" in weather) or
            (p.has_ability("Slush Rush") and weather in ("Hail", "Snow")) or
            (p.has_ability("Surge Surfer") and field.terrain == "Electric")):
        mods.append(8192)
    elif p.has_ability("Quick Feet") and p.status:
        mods.append(6144)
    elif p.has_ability("Slow Start") and p.ability_on:
        mods.append(2048)
    if not (p.has_ability("Unburden") and p.ability_on):
        if p.has_item("Choice Scarf"):
            mods.append(6144)
        elif p.has_item("Iron Ball", *EV_ITEMS):
            mods.append(2048)
    speed = OF32(poke_round(speed * chain_mods(mods, 410, 131172) / 4096))
    if p.has_status("par") and not p.has_ability("Quick Feet"):
        speed = math.floor(OF32(speed * 50) / 100)
    return max(0, min(10000, speed))


def compute_final_stats(attacker, defender, field, *stats):
    for p, side in ((attacker, field.attacker_side), (defender, field.defender_side)):
        for s in stats:
            if s == "spe":
                p.stats["spe"] = final_speed(p, field, side)
            else:
                p.stats[s] = modified_stat(p.raw_stats[s], p.boosts[s])


def move_effectiveness(data, move, def_type, ghost_revealed=False):
    if ghost_revealed and def_type == "Ghost" and move.has_type("Normal", "Fighting"):
        return 1
    if move.named("Freeze-Dry") and def_type == "Water":
        return 2
    if move.named("Nihil Light") and def_type == "Fairy":
        return 1
    eff = data.effectiveness(move.type, def_type)
    if move.named("Flying Press"):
        eff *= data.effectiveness("Flying", def_type)
    return eff


def check_seed_boost(p, field):
    if not p.item or not field.terrain or "Seed" not in p.item:
        return
    seed_terrain = p.item.split(" ")[0]
    if field.has_terrain(seed_terrain):
        stat = "def" if seed_terrain in ("Grassy", "Electric") else "spd"
        if p.has_ability("Contrary"):
            p.boosts[stat] = max(-6, p.boosts[stat] - 1)
        else:
            p.boosts[stat] = min(6, p.boosts[stat] + 1)
        p.item = ""


def get_weight(p):
    hg = p.weightkg * 10
    factor = 2 if p.has_ability("Heavy Metal") else 0.5 if p.has_ability("Light Metal") else 1
    if factor != 1:
        hg = max(math.trunc(hg * factor), 1)
    if p.has_item("Float Stone"):
        hg = max(math.trunc(hg * 0.5), 1)
    return hg / 10


def stab_mod(p, move):
    mod = 4096
    if move.type in p.original_types:
        mod += 2048
    elif p.has_ability("Protean", "Libero"):
        mod += 2048
    if p.has_ability("Adaptability") and p.has_type(move.type):
        mod += 2048
    return mod


def count_boosts(boosts):
    return sum(b for s, b in boosts.items() if s != "hp" and b > 0)


def base_damage_formula(level, bp, attack, defense):
    return math.floor(OF32(math.floor(OF32(OF32(math.floor(2 * level / 5 + 2) * bp) * attack) / defense) / 50 + 2))


def final_damage(base, i, eff, burned, stab, final_mod):
    dmg = math.floor(OF32(base * (85 + i)) / 100)
    if stab != 4096:
        dmg = OF32(dmg * stab) / 4096
    dmg = math.floor(OF32(poke_round(dmg) * eff))
    if burned:
        dmg = math.floor(dmg / 2)
    return OF16(poke_round(max(1, OF32(dmg * final_mod) / 4096)))


# ---------------------------------------------------------------------------
# The Champions damage calculation (mechanics/champions.ts)
# ---------------------------------------------------------------------------
class Result:
    def __init__(self, attacker, defender, move, hits=None, note=""):
        self.attacker = attacker
        self.defender = defender
        self.move = move
        self.hits = hits or []  # list of 16-roll lists, one per hit
        self.note = note

    def rolls(self):
        """Total damage for each of the 16 rolls (same roll for every hit)."""
        if not self.hits:
            return [0] * 16
        return [sum(h[i] for h in self.hits) for i in range(16)]

    def range(self):
        r = self.rolls()
        return min(r), max(r)

    def percent_range(self):
        hp = self.defender.max_hp()
        lo, hi = self.range()
        return 100.0 * lo / hp, 100.0 * hi / hp

    def distribution(self):
        """Probability of each total damage value for one use of the move."""
        dist = {0: 1.0}
        for h in self.hits:
            nxt = {}
            for d, p in dist.items():
                for v in h:
                    nxt[d + v] = nxt.get(d + v, 0.0) + p / 16
            dist = nxt
        return dist

    def ko_chance(self, max_hits=4):
        """(n, chance) for the fewest uses n (<= max_hits) that can KO, or (0, 0)."""
        if not self.hits or max(self.rolls()) == 0:
            return 0, 0.0
        hp = self.defender.cur_hp()
        one = self.distribution()
        total = {0: 1.0}
        for n in range(1, max_hits + 1):
            nxt = {}
            for d, p in total.items():
                for v, q in one.items():
                    key = min(d + v, hp)
                    nxt[key] = nxt.get(key, 0.0) + p * q
            total = nxt
            chance = total.get(hp, 0.0)
            if chance > 0:
                return n, min(1.0, chance)
        return 0, 0.0

    def ko_text(self):
        n, chance = self.ko_chance()
        if n == 0:
            return "5+ hits" if self.range()[1] > 0 else ""
        label = "OHKO" if n == 1 else "%dHKO" % n
        if chance >= 0.9995:
            return "guaranteed " + label
        return "%.1f%% chance to %s" % (chance * 100, label)


def calculate(data, attacker, defender, move, field):
    a, d, m, f = attacker.clone(), defender.clone(), move.clone(), field.clone()
    result = Result(a, d, m)

    # Initial checks
    if a.has_ability("Air Lock", "Cloud Nine") or d.has_ability("Air Lock", "Cloud Nine"):
        f.weather = ""
    for p in (a, d):
        if p.has_ability("Klutz") and p.item not in EV_ITEMS:
            p.disabled_item, p.item = p.item, ""
    check_seed_boost(a, f)
    check_seed_boost(d, f)
    for p in (a, d):
        if p.has_ability("Special Order"):
            p.boosts["spa"] = min(6, p.boosts["spa"] + 1)
    compute_final_stats(a, d, f, "def", "spd", "spe")
    for src, tgt in ((a, d), (d, a)):
        if src.has_ability("Download"):
            key = "spa" if tgt.stats["spd"] <= tgt.stats["def"] else "atk"
            src.boosts[key] = min(6, src.boosts[key] + 1)
    if m.named("Meteor Beam", "Electro Shot"):
        a.boosts["spa"] = max(-6, min(6, a.boosts["spa"] + (-1 if a.has_ability("Contrary") else 1)))
    compute_final_stats(a, d, f, "atk", "spa")
    if a.has_ability("Infiltrator"):
        f.defender_side.reflect = f.defender_side.light_screen = f.defender_side.aurora_veil = False

    if m.category == "Status":
        return result

    if m.named("Shell Side Arm"):
        if a.stats["atk"] / d.stats["def"] > a.stats["spa"] / d.stats["spd"]:
            m.category = "Physical"
            m.flags["contact"] = 1

    if d.ability in DEFENDER_IGNORABLE and a.has_ability("Mold Breaker"):
        d.ability = ""

    is_critical = (not d.has_ability("Shell Armor", "Battle Armor")) and m.is_crit

    mtype = m.type
    if m.original_name == "Weather Ball":
        mega_sol = a.has_ability("Mega Sol")
        mtype = ("Fire" if f.has_weather("Sun", "Harsh Sunshine") or mega_sol else
                 "Water" if f.has_weather("Rain", "Heavy Rain") else
                 "Rock" if f.has_weather("Sand") else
                 "Ice" if f.has_weather("Hail", "Snow") else "Normal")
    elif m.original_name == "Terrain Pulse" and is_grounded(a, f):
        mtype = ("Electric" if f.has_terrain("Electric") else "Grass" if f.has_terrain("Grassy") else
                 "Fairy" if f.has_terrain("Misty") else "Psychic" if f.has_terrain("Psychic") else "Normal")
    elif m.named("Raging Bull"):
        if a.named("Tauros-Paldea-Combat"):
            mtype = "Fighting"
        elif a.named("Tauros-Paldea-Blaze"):
            mtype = "Fire"
        elif a.named("Tauros-Paldea-Aqua"):
            mtype = "Water"
        f.defender_side.reflect = f.defender_side.light_screen = f.defender_side.aurora_veil = False
    elif m.named("Brick Break", "Psychic Fangs"):
        f.defender_side.reflect = f.defender_side.light_screen = f.defender_side.aurora_veil = False

    ate = False
    if not m.named("Weather Ball", "Terrain Pulse", "Struggle"):
        normal = mtype == "Normal"
        if a.has_ability("Aerilate") and normal:
            mtype, ate = "Flying", True
        elif a.has_ability("Dragonize") and normal:
            mtype, ate = "Dragon", True
        elif a.has_ability("Liquid Voice") and m.flags.get("sound"):
            mtype = "Water"
        elif a.has_ability("Pixilate") and normal:
            mtype, ate = "Fairy", True
        elif a.has_ability("Refrigerate") and normal:
            mtype, ate = "Ice", True
    m.type = mtype

    ghost_revealed = a.has_ability("Scrappy")
    eff = move_effectiveness(data, m, d.types[0], ghost_revealed)
    if len(d.types) > 1:
        eff *= move_effectiveness(data, m, d.types[1], ghost_revealed)
    if eff == 0 and m.has_type("Ground") and d.has_item("Iron Ball") and not d.has_ability("Klutz"):
        eff = 1
    if eff == 0:
        result.note = "no effect"
        return result
    if (m.named("Steel Roller") and not f.terrain) or (m.named("Poltergeist") and not d.item):
        return result
    if ((m.has_type("Grass") and d.has_ability("Sap Sipper")) or
            (m.has_type("Fire") and d.has_ability("Flash Fire")) or
            (m.has_type("Water") and d.has_ability("Dry Skin", "Storm Drain", "Water Absorb")) or
            (m.has_type("Electric") and d.has_ability("Lightning Rod", "Motor Drive", "Volt Absorb")) or
            (m.has_type("Ground") and d.has_ability("Levitate", "Eelevate")) or
            (m.flags.get("bullet") and d.has_ability("Bulletproof")) or
            (m.flags.get("sound") and not m.named("Clangorous Soul") and d.has_ability("Soundproof")) or
            (m.priority > 0 and d.has_ability("Queenly Majesty", "Armor Tail")) or
            (m.has_type("Ground") and d.has_ability("Earth Eater"))):
        result.note = "blocked by " + d.ability
        return result
    if m.has_type("Ground") and d.has_item("Air Balloon"):
        result.note = "blocked by Air Balloon"
        return result
    if m.priority > 0 and f.has_terrain("Psychic") and is_grounded(d, f):
        result.note = "blocked by Psychic Terrain"
        return result

    if m.named("Seismic Toss", "Night Shade"):
        result.hits = [[50] * 16] * (2 if a.has_ability("Parental Bond") else 1)
        return result
    if m.named("Final Gambit"):
        result.hits = [[a.cur_hp()] * 16]
        return result

    bp = base_power(data, a, d, m, f, ate)
    if bp == 0:
        return result
    attack = attack_stat(a, d, m, f, is_critical)
    defense = defense_stat(a, d, m, f, is_critical)
    base = base_damage(a, d, bp, attack, defense, m, f, is_critical)

    stab = stab_mod(a, m)
    burned = a.has_status("brn") and m.category == "Physical" and not a.has_ability("Guts") and not m.named("Facade")
    fmod = chain_mods(final_mods(a, d, m, f, is_critical, eff), 41, 131072)
    is_spread = f.doubles and m.target in ("allAdjacent", "allAdjacentFoes")

    first = [final_damage(base, i, eff, burned, stab, fmod) for i in range(16)]
    hits = [first]

    if a.has_ability("Parental Bond") and m.hits == 1 and not is_spread:
        child = a.clone()
        child.ability = "Parental Bond (Child)"
        child_res = calculate(data, child, defender, move, field)
        if child_res.hits:
            hits.append(child_res.hits[0])

    for times in range(1, m.hits):
        bp_n = base_power(data, a, d, m, f, ate, hit=times + 1)
        base_n = base_damage(a, d, bp_n, attack_stat(a, d, m, f, is_critical),
                             defense_stat(a, d, m, f, is_critical), m, f, is_critical)
        fmod_n = chain_mods(final_mods(a, d, m, f, is_critical, eff, hit_count=times), 41, 131072)
        hits.append([final_damage(base_n, i, eff, burned, stab, fmod_n) for i in range(16)])

    result.hits = hits
    return result


def base_power(data, a, d, m, f, ate, hit=1):
    turn_order = "first" if a.stats["spe"] > d.stats["spe"] else "last"
    name = m.name
    bp = m.bp
    if name == "Payback":
        bp = m.bp * (2 if turn_order == "last" else 1)
    elif name == "Electro Ball":
        r = math.floor(a.stats["spe"] / d.stats["spe"]) if d.stats["spe"] else 0
        bp = 150 if r >= 4 else 120 if r >= 3 else 80 if r >= 2 else 60 if r >= 1 else 40
        if d.stats["spe"] == 0:
            bp = 40
    elif name == "Gyro Ball":
        bp = 1 if a.stats["spe"] == 0 else min(150, math.floor(25 * d.stats["spe"] / a.stats["spe"]) + 1)
    elif name == "Punishment":
        bp = min(200, 60 + 20 * count_boosts(d.boosts))
    elif name in ("Low Kick", "Grass Knot"):
        w = get_weight(d)
        bp = 120 if w >= 200 else 100 if w >= 100 else 80 if w >= 50 else 60 if w >= 25 else 40 if w >= 10 else 20
    elif name in ("Hex", "Infernal Parade"):
        bp = m.bp * (2 if d.status else 1)
    elif name == "Barb Barrage":
        bp = m.bp * (2 if d.has_status("psn", "tox") else 1)
    elif name in ("Heavy Slam", "Heat Crash"):
        wr = get_weight(a) / get_weight(d)
        bp = 120 if wr >= 5 else 100 if wr >= 4 else 80 if wr >= 3 else 60 if wr >= 2 else 40
    elif name in ("Stored Power", "Power Trip"):
        bp = 20 + 20 * count_boosts(a.boosts)
    elif name == "Acrobatics":
        bp = m.bp * (2 if not a.item else 1)
    elif name == "Smelling Salts":
        bp = m.bp * (2 if d.has_status("par") else 1)
    elif name == "Weather Ball":
        bp = m.bp * (2 if (f.weather or a.has_ability("Mega Sol")) else 1)
    elif name == "Terrain Pulse":
        bp = m.bp * (2 if (is_grounded(a, f) and f.terrain) else 1)
    elif name == "Rising Voltage":
        bp = m.bp * (2 if (is_grounded(d, f) and f.has_terrain("Electric")) else 1)
    elif name == "Fling":
        bp = 0  # depends on the held item; not modelled
    elif name in ("Eruption", "Water Spout", "Dragon Energy"):
        bp = max(1, math.floor(150 * a.cur_hp() / a.max_hp()))
    elif name in ("Flail", "Reversal"):
        p = math.floor(48 * a.cur_hp() / a.max_hp())
        bp = 200 if p <= 1 else 150 if p <= 4 else 100 if p <= 9 else 80 if p <= 16 else 40 if p <= 32 else 20
    elif name == "Triple Axel":
        bp = hit * 20
    elif name == "Crush Grip":
        bp = 100 * math.floor(d.cur_hp() * 4096 / d.max_hp())
        bp = math.floor(math.floor((120 * bp + 2048 - 1) / 4096) / 100) or 1
    elif name == "Hard Press":
        bp = 100 * math.floor(d.cur_hp() * 4096 / d.max_hp())
        bp = math.floor(math.floor((100 * bp + 2048 - 1) / 4096) / 100) or 1
    if bp == 0:
        return 0
    mods = bp_mods(data, a, d, m, f, bp, ate, turn_order, hit)
    return OF16(max(1, poke_round(bp * chain_mods(mods, 41, 2097152) / 4096)))


def bp_mods(data, a, d, m, f, bp, ate, turn_order, hit):
    mods = []
    d_item = d.item or d.disabled_item
    resisted_knock_off = not d_item
    if not resisted_knock_off:
        stones = data.mega_stones.get(d_item)
        resisted_knock_off = bool(stones and (d.name in stones or d.name in stones.values()))
    if not resisted_knock_off and hit > 1 and not d.has_ability("Sticky Hold"):
        resisted_knock_off = True

    if ((m.named("Facade") and a.has_status("brn", "par", "psn", "tox")) or
            (m.named("Venoshock") and d.has_status("psn", "tox")) or
            (m.named("Lash Out") and count_boosts(a.boosts) < 0)):
        mods.append(8192)
    elif m.named("Expanding Force") and is_grounded(a, f) and f.has_terrain("Psychic"):
        m.target = "allAdjacentFoes"
        mods.append(6144)
    elif ((m.named("Knock Off") and not resisted_knock_off) or
          (m.named("Misty Explosion") and is_grounded(a, f) and f.has_terrain("Misty"))):
        mods.append(6144)
    elif (m.named("Solar Beam", "Solar Blade") and f.has_weather("Rain", "Sand", "Hail", "Snow")
          and not a.has_ability("Mega Sol")):
        mods.append(2048)

    if f.attacker_side.helping_hand:
        mods.append(6144)

    if is_grounded(a, f):
        if ((f.has_terrain("Electric") and m.has_type("Electric")) or
                (f.has_terrain("Grassy") and m.has_type("Grass")) or
                (f.has_terrain("Psychic") and m.has_type("Psychic"))):
            mods.append(5325)
    if is_grounded(d, f):
        if ((f.has_terrain("Misty") and m.has_type("Dragon")) or
                (f.has_terrain("Grassy") and m.named("Bulldoze", "Earthquake"))):
            mods.append(2048)

    if ((a.has_ability("Technician") and bp <= 60) or
            (a.has_ability("Mega Launcher") and m.flags.get("pulse")) or
            (a.has_ability("Strong Jaw") and m.flags.get("bite")) or
            (a.has_ability("Steely Spirit") and m.has_type("Steel")) or
            (a.has_ability("Sharpness") and m.flags.get("slicing"))):
        mods.append(6144)
    elif a.has_ability("Toxic Boost") and a.has_status("psn", "tox") and m.category == "Physical":
        mods.append(8192)

    aura = m.type + " Aura"
    if a.has_ability(aura) or d.has_ability(aura):
        mods.append(5448)

    if ((a.has_ability("Sheer Force") and (m.secondaries or m.named("Electro Shot", "Order Up"))) or
            (a.has_ability("Sand Force") and f.has_weather("Sand") and m.has_type("Rock", "Ground", "Steel")) or
            (a.has_ability("Analytic") and (turn_order != "first" or a.ability_on)) or
            (a.has_ability("Tough Claws") and m.flags.get("contact")) or
            (a.has_ability("Punk Rock") and m.flags.get("sound"))):
        mods.append(5325)

    if ate:
        mods.append(4915)

    if ((a.has_ability("Reckless") and (m.recoil or m.has_crash_damage)) or
            (a.has_ability("Iron Fist") and m.flags.get("punch"))):
        mods.append(4915)

    if d.has_ability("Dry Skin") and m.has_type("Fire"):
        mods.append(5120)

    if a.has_item(m.type + " Gem"):
        mods.append(5325)
    elif a.item and ITEM_BOOST_TYPE.get(a.item) == m.type:
        mods.append(4915)
    elif ((a.has_item("Muscle Band") and m.category == "Physical") or
          (a.has_item("Wise Glasses") and m.category == "Special")):
        mods.append(4505)
    return mods


def attack_stat(a, d, m, f, is_critical):
    source = d if m.named("Foul Play") else a
    stat = "def" if m.named("Body Press") else ("spa" if m.category == "Special" else "atk")
    boosts = source.boosts[stat]
    if boosts == 0 or (is_critical and boosts < 0):
        attack = source.raw_stats[stat]
    elif d.has_ability("Unaware"):
        attack = source.raw_stats[stat]
    else:
        attack = modified_stat(source.raw_stats[stat], boosts)
    if a.has_ability("Hustle") and m.category == "Physical":
        attack = poke_round(attack * 3 / 2)

    mods = []
    if a.has_ability("Slow Start") and a.ability_on:
        mods.append(2048)
    elif a.has_ability("Solar Power") and f.has_weather("Sun") and m.category == "Special":
        mods.append(6144)
    elif ((a.has_ability("Guts") and a.status and m.category == "Physical") or
          (a.cur_hp() <= a.max_hp() / 3 and
           ((a.has_ability("Overgrow") and m.has_type("Grass")) or
            (a.has_ability("Blaze") and m.has_type("Fire")) or
            (a.has_ability("Torrent") and m.has_type("Water")) or
            (a.has_ability("Swarm") and m.has_type("Bug")))) or
          (m.category == "Special" and a.ability_on and a.has_ability("Plus", "Minus"))):
        mods.append(6144)
    elif a.has_ability("Flash Fire") and a.ability_on and m.has_type("Fire"):
        mods.append(6144)
    elif ((a.has_ability("Dragon's Maw") and m.has_type("Dragon")) or
          (a.has_ability("Fire Mane") and m.has_type("Fire"))):
        mods.append(6144)
    elif a.has_ability("Transistor") and m.has_type("Electric"):
        mods.append(5325)
    elif ((a.has_ability("Water Bubble") and m.has_type("Water")) or
          (a.has_ability("Huge Power", "Pure Power") and m.category == "Physical")):
        mods.append(8192)
    elif a.has_ability("Stakeout") and a.ability_on:
        mods.append(8192)

    if ((d.has_ability("Thick Fat") and m.has_type("Fire", "Ice")) or
            (d.has_ability("Water Bubble") and m.has_type("Fire")) or
            (d.has_ability("Purifying Salt") and m.has_type("Ghost"))):
        mods.append(2048)
    if d.has_ability("Heatproof") and m.has_type("Fire"):
        mods.append(2048)
    if a.has_item("Light Ball") and "Pikachu" in a.name:
        mods.append(8192)
    elif ((a.has_item("Choice Band") and m.category == "Physical") or
          (a.has_item("Choice Specs") and m.category == "Special")):
        mods.append(6144)
    return OF16(max(1, poke_round(attack * chain_mods(mods, 410, 131072) / 4096)))


def defense_stat(a, d, m, f, is_critical):
    hits_physical = m.override_def_stat == "def" or m.category == "Physical"
    stat = "def" if hits_physical else "spd"
    boosts = d.boosts[stat]
    if boosts == 0 or (is_critical and boosts > 0) or m.ignore_defensive:
        defense = d.raw_stats[stat]
    elif a.has_ability("Unaware"):
        defense = d.raw_stats[stat]
    else:
        defense = modified_stat(d.raw_stats[stat], boosts)
    if not a.has_ability("Mega Sol"):
        if f.has_weather("Sand") and d.has_type("Rock") and not hits_physical:
            defense = poke_round(defense * 3 / 2)
        if f.has_weather("Snow") and d.has_type("Ice") and hits_physical:
            defense = poke_round(defense * 3 / 2)
    mods = []
    if d.has_ability("Marvel Scale") and d.status and hits_physical:
        mods.append(6144)
    elif d.has_ability("Grass Pelt") and f.has_terrain("Grassy") and hits_physical:
        mods.append(6144)
    elif d.has_ability("Fur Coat") and hits_physical:
        mods.append(8192)
    if not hits_physical and d.has_item("Assault Vest"):
        mods.append(6144)
    return OF16(max(1, poke_round(defense * chain_mods(mods, 410, 131072) / 4096)))


def base_damage(a, d, bp, attack, defense, m, f, is_critical):
    dmg = base_damage_formula(50, bp, attack, defense)
    if f.doubles and m.target in ("allAdjacent", "allAdjacentFoes"):
        dmg = poke_round(OF32(dmg * 3072) / 4096)
    if a.has_ability("Parental Bond (Child)"):
        dmg = poke_round(OF32(dmg * 1024) / 4096)
    mega_sol = a.has_ability("Mega Sol")
    if (((f.has_weather("Sun") or mega_sol) and m.has_type("Fire")) or
            (f.has_weather("Rain") and not mega_sol and m.has_type("Water"))):
        dmg = poke_round(OF32(dmg * 6144) / 4096)
    elif (((f.has_weather("Sun") or mega_sol) and m.has_type("Water")) or
          (f.has_weather("Rain") and m.has_type("Fire"))):
        dmg = poke_round(OF32(dmg * 2048) / 4096)
    if is_critical:
        dmg = math.floor(OF32(dmg * 1.5))
    return dmg


def final_mods(a, d, m, f, is_critical, eff, hit_count=0):
    mods = []
    ds = f.defender_side
    screen = 2732 if f.doubles else 2048
    if ds.reflect and m.category == "Physical" and not is_critical and not ds.aurora_veil:
        mods.append(screen)
    elif ds.light_screen and m.category == "Special" and not is_critical and not ds.aurora_veil:
        mods.append(screen)
    if ds.aurora_veil and not is_critical:
        mods.append(screen)
    if a.has_ability("Sniper") and is_critical:
        mods.append(6144)
    if (d.has_ability("Multiscale") and d.cur_hp() == d.max_hp() and hit_count == 0 and
            not a.has_ability("Parental Bond (Child)")):
        mods.append(2048)
    if (d.has_ability("Fluffy") or d.has_ability("Aura Guard")) and m.flags.get("contact") and \
            not a.has_ability("Long Reach"):
        mods.append(2048)
    elif d.has_ability("Punk Rock") and m.flags.get("sound"):
        mods.append(2048)
    if d.has_ability("Solid Rock", "Filter") and eff > 1:
        mods.append(3072)
    if ds.friend_guard:
        mods.append(3072)
    if d.has_ability("Fluffy") and m.has_type("Fire"):
        mods.append(8192)
    if a.has_item("Expert Belt") and eff > 1:
        mods.append(4915)
    elif a.has_item("Life Orb"):
        mods.append(5324)
    resist = BERRY_RESIST_TYPE.get(d.item)
    if resist and m.has_type(resist) and (eff > 1 or m.has_type("Normal")) and hit_count == 0 and \
            not a.has_ability("Unnerve"):
        mods.append(1024 if d.has_ability("Ripen") else 2048)
    return mods


# ---------------------------------------------------------------------------
# Convenience for the app
# ---------------------------------------------------------------------------
def best_attack(data, attacker, defender, moves, field):
    """Return (best Result, list of all Results) for the attacker's damaging moves."""
    results = []
    for name in moves:
        if name not in data.moves or data.moves[name]["category"] == "Status":
            continue
        mv = Move(data, name, skill_link=attacker.has_ability("Skill Link"))
        results.append(calculate(data, attacker, defender, mv, field))
    damaging = [r for r in results if r.hits and max(r.rolls()) > 0]
    if not damaging:
        return None, results
    best = max(damaging, key=lambda r: (sum(r.rolls()), r.move.priority))
    return best, results


def hits_to_ko(result):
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


def duel(data, me, my_moves, opp, opp_moves, field):
    """One-on-one exchange between `me` and `opp` (field seen from my side).

    score = (hits they need to KO me) - (hits I need to KO them), +0.5 if I move first,
    -0.5 if they do, limited to -2 ... +2.  Positive = good for me."""
    mine_best, mine_all = best_attack(data, me, opp, my_moves, field)
    their_best, their_all = best_attack(data, opp, me, opp_moves, field.swapped())
    spe_me = final_speed(me, field, field.attacker_side)
    spe_opp = final_speed(opp, field, field.defender_side)
    prio_me = mine_best.move.priority if mine_best else 0
    prio_opp = their_best.move.priority if their_best else 0
    if prio_me != prio_opp:
        first = 1 if prio_me > prio_opp else -1
    elif spe_me == spe_opp:
        first = 0
    else:
        first = 1 if (spe_me > spe_opp) != field.trick_room else -1
    t_me, t_opp = hits_to_ko(mine_best), hits_to_ko(their_best)
    score = max(-2.0, min(2.0, t_opp - t_me + 0.5 * first))
    return {"mine": mine_best, "mine_all": mine_all, "theirs": their_best, "theirs_all": their_all,
            "spe_me": spe_me, "spe_opp": spe_opp, "first": first, "score": score}


def bundled_path(filename):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, filename)
