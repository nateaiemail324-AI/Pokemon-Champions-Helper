"""Build champions.db (the planner's database) from:
  - champions_data.json  (Pokemon / move / item data + Smogon analysis sets; see tools/build_data.py)
  - Smogon's monthly usage stats ("chaos" JSON files) for VGC and Battle Stadium Singles

Usage:
  python tools/build_db.py <vgc chaos.json> <bss chaos.json> <month label, e.g. 2026-11> [out.db]

Download the chaos files from https://www.smogon.com/stats/<month>/chaos/ , e.g.
  gen9championsvgc2026regmc-1500.json  and  gen9championsbssregmc-1500.json
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import database  # noqa: E402

# Pokemon added to Champions after Reg M-C (present in Smogon's calc, not in its 0.12.0 release)
REG_MD_NEW = [
    "Cobalion", "Cryogonal", "Dondozo", "Flamigo", "Flygon", "Grafaiai", "Greninja-Bond", "Grumpig",
    "Heatran", "Heatran-Mega", "Kecleon", "Latias", "Latias-Mega", "Latios", "Latios-Mega", "Porygon-Z",
    "Regice", "Regidrago", "Regieleki", "Regigigas", "Regirock", "Registeel", "Seviper", "Tatsugiri",
    "Tatsugiri-Curly-Mega", "Tatsugiri-Droopy", "Tatsugiri-Droopy-Mega", "Tatsugiri-Stretchy",
    "Tatsugiri-Stretchy-Mega", "Terrakion", "Virizion", "Zangoose",
]


def main():
    vgc, bss, month = sys.argv[1:4]
    out = sys.argv[4] if len(sys.argv) > 4 else os.path.join(ROOT, "champions.db")
    label = lambda path: "%s %s" % (month, os.path.splitext(os.path.basename(path))[0])
    database.build(out, os.path.join(ROOT, "champions_data.json"),
                   {"doubles": (vgc, label(vgc)), "singles": (bss, label(bss))}, REG_MD_NEW)
    print("wrote", out, "%.1f MB" % (os.path.getsize(out) / 1e6))


if __name__ == "__main__":
    main()
