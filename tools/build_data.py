"""Build champions_data.json for the Team Planner from @smogon/calc's TypeScript data
files, the calc website's Champions set file, and @pkmn/dex gen 9 learnsets.

The source files are only *parsed* as data (object/array literals); nothing is executed.

Usage:
  python -I build_data.py <calc package/src/data dir> <sets champions.js> <learnsets js> <out.json>
"""
import json
import re
import sys


# ---------------------------------------------------------------------------
# A small parser for the JS/TS literal subset used by the data files
# ---------------------------------------------------------------------------
class LiteralParser:
    def __init__(self, text, pos):
        self.s = text
        self.i = pos

    def ws(self):
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r\n,":
                self.i += 1
            elif s.startswith("//", self.i):
                self.i = s.index("\n", self.i)
            elif s.startswith("/*", self.i):
                self.i = s.index("*/", self.i) + 2
            else:
                break

    def value(self):
        self.ws()
        c = self.s[self.i]
        if c == "{":
            return self.obj()
        if c == "[":
            return self.arr()
        if c in "'\"":
            return self.string()
        m = re.compile(r"-?\d+(\.\d+)?").match(self.s, self.i)
        if m:
            self.i = m.end()
            return float(m.group()) if "." in m.group() else int(m.group())
        m = re.compile(r"[A-Za-z_$][\w$]*").match(self.s, self.i)
        if m:
            self.i = m.end()
            word = m.group()
            return {"true": True, "false": False, "null": None, "undefined": None}.get(word, ("__ref__", word))
        raise ValueError("unexpected %r at %d" % (self.s[self.i:self.i + 40], self.i))

    def string(self):
        q = self.s[self.i]
        self.i += 1
        out = []
        while True:
            c = self.s[self.i]
            if c == "\\":
                nxt = self.s[self.i + 1]
                if nxt == "u":
                    out.append(chr(int(self.s[self.i + 2:self.i + 6], 16)))
                    self.i += 6
                    continue
                out.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
                self.i += 2
                continue
            if c == q:
                self.i += 1
                return "".join(out)
            out.append(c)
            self.i += 1

    def key(self):
        self.ws()
        if self.s[self.i] in "'\"":
            return self.string()
        m = re.compile(r"[^\s:,{}\[\]'\"]+").match(self.s, self.i)
        self.i = m.end()
        return m.group()

    def obj(self):
        self.i += 1
        out = {}
        while True:
            self.ws()
            if self.s[self.i] == "}":
                self.i += 1
                return out
            if self.s.startswith("...", self.i):  # spread of a named object
                self.i += 3
                ref = self.value()
                out.setdefault("__spread__", []).append(ref)
                continue
            k = self.key()
            self.ws()
            assert self.s[self.i] == ":", self.s[self.i:self.i + 40]
            self.i += 1
            out[k] = self.value()

    def arr(self):
        self.i += 1
        out = []
        while True:
            self.ws()
            if self.s[self.i] == "]":
                self.i += 1
                return out
            out.append(self.value())


def literal_after(text, decl):
    """Parse the literal assigned in e.g. 'const RBY: {...} = {' or 'const X = ['."""
    m = re.search(r"\b" + re.escape(decl) + r"\b[^=]*=\s*", text)
    if not m:
        raise KeyError(decl)
    p = LiteralParser(text, m.end())
    return p.value()


def literal_in_call(text, decl):
    """For 'const GSC: TypeChart = extend(true, {}, RBY, {...})' return the last literal arg."""
    m = re.search(r"\b" + re.escape(decl) + r"\b[^=]*=\s*extend\(", text)
    i = m.end()
    depth = 1
    # find the start of the last top-level '{' argument
    last_obj = None
    while depth:
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "{" and depth == 1:
            last_obj = i
            p = LiteralParser(text, i)
            p.value()
            i = p.i
            continue
        i += 1
    return LiteralParser(text, last_obj).value()


def exclusion_list(text, decl):
    """'const X = Object.keys(SV).filter(m => ![...].includes(m))' or 'SV.filter(a => ![...]...)':
    return the excluded names, or None if decl is a plain literal."""
    m = re.search(r"\b" + re.escape(decl) + r"\b[^=]*=\s*(Object\.keys\((\w+)\)|(\w+))\.filter\(\w+ => !\[", text)
    if not m:
        return None
    p = LiteralParser(text, m.end() - 1)
    return set(p.value())


def concat_chain(text):
    """Resolve 'const A = [...]' / 'const B = A.concat([...])' string-list chains."""
    out = {}
    for m in re.finditer(r"^const (\w+)(?:: string\[\])? = (?:(\w+)\.concat\()?\[", text, re.M):
        name, base = m.group(1), m.group(2)
        vals = LiteralParser(text, m.end() - 1).value()
        out[name] = (list(out.get(base, [])) if base else []) + [v for v in vals if isinstance(v, str)]
    return out


def extend(target, *sources):
    """jQuery-style deep extend, as used by the calc."""
    for src in sources:
        for k, v in src.items():
            if isinstance(v, dict):
                cur = target.get(k)
                target[k] = extend(cur if isinstance(cur, dict) else {}, v)
            elif isinstance(v, list):
                cur = target.get(k)
                cur = cur if isinstance(cur, list) else []
                merged = list(cur)
                for idx, item in enumerate(v):
                    if idx < len(merged) and isinstance(item, (dict, list)) and isinstance(merged[idx], type(item)):
                        merged[idx] = extend(merged[idx], item) if isinstance(item, dict) else item
                    elif idx < len(merged):
                        merged[idx] = item
                    else:
                        merged.append(item)
                target[k] = merged
            elif v is not None:
                target[k] = v
    return target


def deep(o):
    return json.loads(json.dumps(o))


# ---------------------------------------------------------------------------
def build_species(text):
    rby = literal_after(text, "const RBY")
    layers = {"RBY": rby}
    order = [("GSC", "GSC_PATCH", "RBY"), ("ADV", "ADV_PATCH", "GSC"), ("DPP", "DPP_PATCH", "ADV"),
             ("BW", "BW_PATCH", "DPP"), ("XY", "XY_PATCH", "BW"), ("SM", "SM_PATCH", "XY"),
             ("SS", "SS_PATCH", "SM")]
    for name, patch, base in order:
        layers[name] = extend(deep(layers[base]), literal_after(text, "const " + patch))
    sv = extend(deep(layers["SS"]), literal_after(text, "const PLA_PATCH"),
                literal_after(text, "const SV_PATCH"), literal_after(text, "const ZA_PATCH"))
    champ_list = literal_after(text, "const CHAMPIONS_LIST")
    champ = extend({n: deep(sv[n]) for n in champ_list if n in sv}, literal_after(text, "const CHAMPIONS_PATCH"))
    missing = [n for n in champ_list if n not in sv]
    if missing:
        print("species in CHAMPIONS_LIST missing from SV:", missing)
    return champ


def build_moves(text):
    rby = literal_after(text, "const RBY")
    layers = {"RBY": rby}
    order = [("GSC", "GSC_PATCH", "RBY"), ("ADV", "ADV_PATCH", "GSC"), ("DPP", "DPP_PATCH", "ADV"),
             ("BW", "BW_PATCH", "DPP"), ("XY", "XY_PATCH", "BW"), ("SM", "SM_PATCH", "XY"),
             ("SS", "SS_PATCH", "SM")]
    for name, patch, base in order:
        layers[name] = extend(deep(layers[base]), literal_after(text, "const " + patch))
        if name == "BW":
            layers[name].pop("Faint Attack", None)
    sv = extend(deep(layers["SS"]), literal_after(text, "const SV_PATCH"), literal_after(text, "const ZA_PATCH"))
    excluded = exclusion_list(text, "const CHAMPIONS_LIST")
    if excluded is not None:  # newer calc: every SV move except a blacklist
        champ_list = [n for n in sv if n not in excluded]
    else:
        champ_list = literal_after(text, "const CHAMPIONS_LIST")
    champ = extend({n: deep(sv[n]) for n in champ_list if n in sv}, literal_after(text, "const CHAMPIONS_PATCH"))
    if "Freeze-Dry" in champ:
        champ["Freeze-Dry"].pop("secondaries", None)
    missing = [n for n in champ_list if n not in sv]
    if missing:
        print("moves in CHAMPIONS_LIST missing from SV:", missing)
    out = {}
    skipped = [n for n, d in champ.items() if "type" not in d]
    if skipped:
        print("patched moves with no base data (skipped):", skipped)
    for name, d in champ.items():
        if "type" not in d:
            continue
        d = {k: v for k, v in d.items() if not (isinstance(v, tuple))}
        flags = {f: 1 for f, src in (("contact", "makesContact"), ("punch", "isPunch"), ("bite", "isBite"),
                                       ("bullet", "isBullet"), ("sound", "isSound"), ("pulse", "isPulse"),
                                       ("slicing", "isSlicing"), ("wind", "isWind")) if d.get(src)}
        out[name] = {
            "bp": d.get("bp", 0), "type": d["type"], "category": d.get("category", "Status"),
            "target": d.get("target", "any"), "priority": d.get("priority", 0),
            "secondaries": bool(d.get("secondaries")), "flags": flags,
            "multihit": d.get("multihit"), "recoil": d.get("recoil"),
            "hasCrashDamage": bool(d.get("hasCrashDamage")), "drain": d.get("drain"),
            "willCrit": bool(d.get("willCrit")), "breaksProtect": bool(d.get("breaksProtect")),
            "ignoreDefensive": bool(d.get("ignoreDefensive")),
            "overrideDefensiveStat": d.get("overrideDefensiveStat"),
            "selfDrop": (d.get("self") or {}).get("boosts") if isinstance(d.get("self"), dict) else None,
        }
    return out


def build_types(text):
    rby = literal_after(text, "const RBY")
    gsc = extend(deep(rby), literal_in_call(text, "const GSC"))
    xy = extend(deep(gsc), literal_in_call(text, "const XY"))
    return xy  # CHAMPIONS = SS = SM = XY


def build_items(text):
    champ = literal_after(text, "const CHAMPIONS")
    megas = extend(literal_after(text, "const GEN_6_MEGA_STONES"), literal_after(text, "const ZA_MEGA_STONES"))
    berries = literal_after(text, "const BERRIES")
    return [i for i in champ if isinstance(i, str)], megas, berries


def main():
    src, sets_path, learn_path, out_path = sys.argv[1:5]
    rd = lambda n: open(f"{src}/{n}.ts", encoding="utf-8").read()

    species = build_species(rd("species"))
    moves = build_moves(rd("moves"))
    types = build_types(rd("types"))
    items, megas, berries = build_items(rd("items"))
    abil_text = rd("abilities")
    excluded = exclusion_list(abil_text, "const CHAMPIONS")
    if excluded is not None:  # newer calc: every SV ability except a blacklist
        abilities = [a for a in concat_chain(abil_text)["SV"] if a not in excluded]
    else:
        abilities = [a for a in literal_after(abil_text, "const CHAMPIONS") if isinstance(a, str)]
    natures = literal_after(rd("natures"), "export const NATURES")

    sets_text = open(sets_path, encoding="utf-8").read()
    sets = json.loads(sets_text[sets_text.index("{"):sets_text.rindex("}") + 1])

    # gen 9 learnsets, only for the species we need (base species ids)
    learn_text = open(learn_path, encoding="utf-8").read()
    start = learn_text.index('"9": {', learn_text.index("var learnsets_default"))
    gen9 = LiteralParser(learn_text, start + len('"9": ')).value()
    toid = lambda s: re.sub(r"[^a-z0-9]+", "", s.lower().replace("é", "e"))
    learnsets = {}
    for name, sp in species.items():
        for cand in (name, sp.get("baseSpecies") or "", name.split("-Mega")[0]):
            entry = gen9.get(toid(cand)) if cand else None
            if entry and isinstance(entry.get("learnset"), dict):
                learnsets[name] = sorted(entry["learnset"].keys())
                break

    data = {"species": species, "moves": moves, "types": types, "items": items, "megaStones": megas,
            "berries": berries, "abilities": abilities, "natures": natures, "sets": sets,
            "learnsets": learnsets}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print("species", len(species), "moves", len(moves), "items", len(items), "abilities", len(abilities),
          "sets", len(sets), "learnsets", len(learnsets))


if __name__ == "__main__":
    main()
