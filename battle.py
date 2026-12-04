"""Team Preview helpers: which Pokemon the opponent is likely to bring, how well two
leads work together, and the speed order of the Pokemon on the field."""
import damage_calc as dc
from analysis import TYPES, defensive_multiplier
from database import display_name

# ---------------------------------------------------------------------------
# Opponent bring prediction
# ---------------------------------------------------------------------------
def predict_bring(entries, n):
    """entries: [(j, usage_weight, avg_score_vs_my_team or None)] for their Pokemon.

    usage_weight: 1 (unused) ... 3 (most used Pokemon in the format), from the database.
    avg_score: my team's average matchup score vs it (-2 ... +2, positive = good for me).
    A Pokemon is more likely to be brought the more it's used and the better it does
    against my team.  Returns [(j, likelihood 0..1, rank)] sorted, most likely first;
    the first n are the predicted picks."""
    rows = []
    for j, w, avg in entries:
        their_edge = -(avg or 0.0)                    # -2 ... +2, positive = good for them
        key = w * (2.5 + their_edge)                  # always > 0
        rows.append((j, key))
    if not rows:
        return []
    rows.sort(key=lambda r: (-r[1], r[0]))
    total = sum(k for _, k in rows)
    out = []
    for rank, (j, k) in enumerate(rows):
        # rough "chance they bring it": share of the n picks, capped
        out.append((j, min(0.95, n * k / total), rank))
    return out


# ---------------------------------------------------------------------------
# Lead pair synergy (Doubles)
# ---------------------------------------------------------------------------
REDIRECTION = {"Follow Me", "Rage Powder"}
SPEED_CONTROL = {"Icy Wind", "Electroweb", "Thunder Wave", "Bulldoze"}
SUPPORT = {"Helping Hand", "Coaching", "Decorate"}
# moves that also hit your partner
ALLY_SPREAD = {"Earthquake", "Bulldoze", "Surf", "Discharge", "Lava Plume", "Sludge Wave", "Boomburst",
               "Petal Blizzard", "Magnitude", "Explosion", "Self-Destruct", "Misty Explosion", "Mind Blown",
               "Parabolic Charge", "Searing Shot"}
WEATHER_SETTERS = {
    "Sun": ({"Drought", "Orichalcum Pulse", "Mega Sol"}, {"Sunny Day"}),
    "Rain": ({"Drizzle", "Primordial Sea"}, {"Rain Dance"}),
    "Sand": ({"Sand Stream", "Sand Spit"}, {"Sandstorm"}),
    "Snow": ({"Snow Warning"}, {"Snowscape", "Chilly Reception"}),
}
WEATHER_ABUSERS = {
    "Sun": {"Chlorophyll", "Solar Power", "Protosynthesis", "Flower Gift", "Harvest", "Leaf Guard"},
    "Rain": {"Swift Swim", "Rain Dish", "Hydration", "Dry Skin"},
    "Sand": {"Sand Rush", "Sand Force", "Sand Veil"},
    "Snow": {"Slush Rush", "Ice Body", "Snow Cloak", "Ice Face"},
}
WEATHER_MOVES = {  # moves that get much better in that weather
    "Sun": {"Solar Beam", "Solar Blade", "Weather Ball", "Growth", "Hydro Steam"},
    "Rain": {"Thunder", "Hurricane", "Weather Ball"},
    "Sand": {"Weather Ball", "Shore Up"},
    "Snow": {"Blizzard", "Aurora Veil", "Weather Ball"},
}
WEATHER_TYPE = {"Sun": "Fire", "Rain": "Water", "Sand": "Rock", "Snow": "Ice"}
TERRAIN_SETTERS = {
    "Electric": {"Electric Surge", "Hadron Engine"},
    "Psychic": {"Psychic Surge"},
    "Grassy": {"Grassy Surge"},
    "Misty": {"Misty Surge"},
}
TERRAIN_ABUSERS = {
    "Electric": ({"Surge Surfer", "Quark Drive"}, {"Rising Voltage"}, "Electric"),
    "Psychic": (set(), {"Expanding Force"}, "Psychic"),
    "Grassy": ({"Grass Pelt"}, {"Grassy Glide"}, "Grass"),
    "Misty": (set(), {"Misty Explosion"}, None),
}


def _attack_types(calc, moves):
    out = set()
    for mv in moves:
        md = calc.moves.get(mv)
        if md and md["category"] != "Status" and md["bp"]:
            out.add(md["type"])
    return out


def _sets_weather(poke, moves):
    for w, (abilities, setmoves) in WEATHER_SETTERS.items():
        if poke.ability in abilities or set(moves) & setmoves:
            return w
    return None


def _sets_terrain(poke):
    for t, abilities in TERRAIN_SETTERS.items():
        if poke.ability in abilities:
            return t
    return None


def _one_way(calc, a, a_moves, b, b_moves, reasons, add):
    """What lead `a` does for its partner `b`."""
    am, bm = set(a_moves), set(b_moves)
    a, b = _Named(a), _Named(b)
    if "Fake Out" in am and "Fake Out" not in bm:
        add(0.5, "%s Fake Out" % a.name)
    if am & REDIRECTION:
        add(0.5, "%s redirects (%s)" % (a.name, "/".join(sorted(am & REDIRECTION))))
    if "Trick Room" in am:
        if b.base["spe"] <= 60:
            add(1.0, "Trick Room for slow %s" % b.name)
        elif b.base["spe"] >= 95:
            add(-0.4, "Trick Room hurts fast %s" % b.name)
    if "Tailwind" in am and 45 <= b.base["spe"] <= 110:
        add(0.6, "Tailwind for %s" % b.name)
    if am & SPEED_CONTROL and b.base["spe"] < 100:
        add(0.2, "speed control (%s)" % "/".join(sorted(am & SPEED_CONTROL)))
    if am & SUPPORT:
        add(0.2, "%s %s" % (a.name, "/".join(sorted(am & SUPPORT))))
    if a.ability == "Intimidate":
        add(0.2, "%s Intimidate" % a.name)
    if a.ability in ("Friend Guard", "Power Spot", "Battery", "Steely Spirit", "Flower Gift"):
        add(0.3, "%s %s" % (a.name, a.ability))
    w = _sets_weather(a, a_moves)
    if w:
        if b.ability in WEATHER_ABUSERS[w]:
            add(1.0, "%s + %s" % (w if w != "Snow" else "Snow", b.ability))
        elif bm & WEATHER_MOVES[w]:
            add(0.5, "%s boosts %s" % (w, "/".join(sorted(bm & WEATHER_MOVES[w]))))
        elif WEATHER_TYPE.get(w) in _attack_types(calc, b_moves) and w in ("Sun", "Rain"):
            add(0.3, "%s boosts %s's %s moves" % (w, b.name, WEATHER_TYPE[w]))
    t = _sets_terrain(a)
    if t:
        abilities, moves, mtype = TERRAIN_ABUSERS[t]
        if b.ability in abilities or bm & moves:
            add(0.8, "%s Terrain + %s" % (t, b.ability if b.ability in abilities else "/".join(sorted(bm & moves))))
        elif mtype and mtype in _attack_types(calc, b_moves):
            add(0.3, "%s Terrain boosts %s" % (t, b.name))
    for mv in am & ALLY_SPREAD:
        md = calc.moves.get(mv)
        if not md:
            continue
        m = defensive_multiplier(calc, b.types, b.ability, md["type"])
        if b.has_item("Air Balloon") and md["type"] == "Ground":
            m = 0
        if m == 0:
            add(0.4, "%s is immune to %s" % (b.name, mv))
        elif m >= 1:
            add(-0.3 * m, "%s hits %s%s" % (mv, b.name, " (super effective)" if m > 1 else ""))


class _Named:
    """A Pokemon with a friendly name ('Mega Charizard Y') for the notes."""
    def __init__(self, p):
        self._p = p
        self.name = display_name(p.name)

    def __getattr__(self, k):
        return getattr(self._p, k)


def pair_synergy(calc, a, a_moves, b, b_moves):
    """How well two leads work together.  a, b: damage_calc.Pokemon; *_moves: move names.
    Returns (points, [reasons]); about +1 is a strong combo, negative = they get in each other's way."""
    reasons, total = [], [0.0]

    def add(points, why):
        total[0] += points
        reasons.append(("+" if points > 0 else "-", why))

    _one_way(calc, a, a_moves, b, b_moves, reasons, add)
    _one_way(calc, b, b_moves, a, a_moves, reasons, add)
    if "Trick Room" in a_moves and "Tailwind" in b_moves or "Tailwind" in a_moves and "Trick Room" in b_moves:
        add(-0.6, "Tailwind and Trick Room clash")
    shared = [t for t in TYPES
              if defensive_multiplier(calc, a.types, a.ability, t) > 1
              and defensive_multiplier(calc, b.types, b.ability, t) > 1]
    if len(shared) >= 2:
        add(-0.15 * len(shared), "both weak to " + "/".join(shared))
    return round(total[0], 2), reasons


def synergy_text(reasons, limit=3):
    good = [w for s, w in reasons if s == "+"]
    bad = [w for s, w in reasons if s == "-"]
    parts = good[:limit] + ["⚠ " + w for w in bad[:1]]
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# Speed order on the field
# ---------------------------------------------------------------------------
def speed_order(entries, field):
    """entries: [(label, mine, Pokemon)] - the Pokemon on the field.
    Returns [(label, mine, speed)] in the order they move (no priority moves),
    Trick Room reversing it."""
    rows = []
    for label, mine, p in entries:
        side = field.attacker_side if mine else field.defender_side
        rows.append((label, mine, dc.final_speed(p, field, side)))
    rows.sort(key=lambda r: r[2], reverse=not field.trick_room)
    return rows
