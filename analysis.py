"""Team analysis: threats, type coverage / weaknesses, speed tiers."""
import math

import damage_calc as dc

TYPES = ("Normal", "Fire", "Water", "Electric", "Grass", "Ice", "Fighting", "Poison", "Ground", "Flying",
         "Psychic", "Bug", "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy")

# Abilities that change what hits a Pokemon (multiplier on that attacking type)
ABILITY_DEFENSE = {
    "Levitate": {"Ground": 0}, "Earth Eater": {"Ground": 0},
    "Flash Fire": {"Fire": 0}, "Well-Baked Body": {"Fire": 0},
    "Water Absorb": {"Water": 0}, "Storm Drain": {"Water": 0}, "Dry Skin": {"Water": 0, "Fire": 1.25},
    "Volt Absorb": {"Electric": 0}, "Lightning Rod": {"Electric": 0}, "Motor Drive": {"Electric": 0},
    "Sap Sipper": {"Grass": 0},
    "Thick Fat": {"Fire": 0.5, "Ice": 0.5}, "Heatproof": {"Fire": 0.5}, "Water Bubble": {"Fire": 0.5},
    "Purifying Salt": {"Ghost": 0.5},
}


def defensive_multiplier(calc, types, ability, attack_type):
    m = 1.0
    for t in types:
        m *= calc.effectiveness(attack_type, t)
    m *= ABILITY_DEFENSE.get(ability, {}).get(attack_type, 1)
    return m


def coverage(calc, team):
    """team: list of (label, Pokemon, moves).
    Returns rows per attacking type: {type, cells: [multiplier per member], weak, resist, best_attack}."""
    rows = []
    for at in TYPES:
        cells = [defensive_multiplier(calc, p.types, p.ability, at) for _, p, _ in team]
        best = 0.0
        for _, p, moves in team:
            for mv in moves:
                md = calc.moves.get(mv)
                if not md or md["category"] == "Status" or not md["bp"]:
                    continue
                best = max(best, calc.effectiveness(md["type"], at))
        rows.append({"type": at, "cells": cells,
                     "weak": sum(1 for c in cells if c > 1), "resist": sum(1 for c in cells if c < 1),
                     "best_attack": best})
    return rows


def threats(calc, field, team, meta, usage):
    """Rank meta Pokemon by  usage %  x  how badly your worst matchup against them goes.

    team: list of (label, Pokemon, moves)   meta: list of (species, Pokemon, moves)
    usage: {species: usage %}.  Returns rows sorted by threat, highest first."""
    rows = []
    for species, opp, opp_moves in meta:
        scores = []
        for label, me, moves in team:
            try:
                d = dc.duel(calc, me, moves, opp, opp_moves, field)
                scores.append((d["score"], label, d))
            except Exception:
                continue
        if not scores:
            continue
        worst = min(scores, key=lambda x: x[0])
        best = max(scores, key=lambda x: x[0])
        u = usage.get(species, 0.0)
        rows.append({
            "species": species, "usage": u,
            "worst_score": worst[0], "worst_mon": worst[1],
            "worst_move": worst[2]["theirs"].move.name if worst[2]["theirs"] else "",
            "best_score": best[0], "best_mon": best[1],
            "beats": sum(1 for s, _, _ in scores if s < -0.25),
            "threat": u * max(0.0, -worst[0]),
        })
    rows.sort(key=lambda r: (-r["threat"], r["best_score"]))
    return rows


def speed_tiers(calc, field, team, meta, usage):
    """Rows for the speed table: yours and the most used Pokemon, with the common variants."""
    rows = []
    for label, p, mine in [(l, p, True) for l, p, _ in team] + [(s, p, False) for s, p, _ in meta]:
        base = dc.modified_stat(p.raw_stats["spe"], p.boosts["spe"])
        plain = p.clone()
        plain.item = "" if p.has_item("Choice Scarf") else p.item
        side = dc.Side()
        normal = dc.final_speed(plain, field, side)
        scarf_p = plain.clone()
        scarf_p.item = "Choice Scarf"
        scarf = dc.final_speed(scarf_p, field, side)
        tw = dc.final_speed(plain, field, dc.Side(tailwind=True))
        rows.append({"label": label, "mine": mine, "usage": usage.get(label, 0.0) if not mine else None,
                     "speed": normal, "scarf": scarf, "tailwind": tw,
                     "holds_scarf": p.has_item("Choice Scarf"), "base": p.base["spe"],
                     "paralyzed": math.floor(normal / 2), "raw": base})
    return rows
