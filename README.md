# Pokemon Champions Team Planner

A Windows desktop app that picks which of your 6 Pokémon to bring (and in what order) against an opponent's team, using a Smogon-style damage calculator (Pokémon Champions mechanics) plus a matchup spreadsheet.

**Download:** `Team Planner.exe` — double-click to run, no install needed.

```
CHAMPIONS TEAM PLANNER
======================

OPEN IT
1. Put "Team Planner.exe" in any folder (Desktop is fine).
2. (Optional) Put champions_mc_all_matchups.csv in the same folder (or leave it in Downloads).
   The app finds it automatically and watches it for changes.
   If it can't find the file, it uses a copy of the CSV built into the app
   (shown as "Built-in matchup data" under the toolbar).
3. Double-click "Team Planner.exe". No Python or setup needed.

FIRST TIME ONLY: Windows may show "Windows protected your PC".
   Click "More info", then "Run anyway".

Optional: right-click the .exe > "Send to" > "Desktop (create shortcut)", or "Pin to Start".

USING IT
- Left column = My Team, right column = Opponent (6 boxes each).
- Type in any box and a dropdown of matching Pokemon appears (all 336, Megas included).
  Up/Down arrows to choose, Enter or Tab to pick, Esc to close, or click one.
- As soon as you enter the opponent's Pokemon, the app picks your team AND its order:
    GREEN  "LEAD 1" / "LEAD 2"  = put these in slots 1-2 (they start the battle)
    GREEN  "BACK 3" / "BACK 4"  = put these in slots 3-4
    ORANGE "BENCH"              = not picked, even matchups
    RED    "LEAVE"              = not picked, unfavored against their team
  The line under "My Team" sums it up, e.g.  Lead: Kingambit + Sneasler   Back: Incineroar, Garchomp
- Use the "Bring:" menu to switch between 4 (Doubles) and 3 (Singles).
  In Singles the badges read LEAD, 2nd, 3rd.

DAMAGE CALC (new)
The app now runs a damage calculator built on Smogon's calc (Pokemon Champions
mechanics: level 50, stat points, 16 damage rolls).
- YOUR team: type each Pokemon's held item in the small box next to its name.
  Leave it blank to use the item from Smogon's set (shown in grey).
  Click "Set" to change nature, stat points (max 32 each, 66 total), ability
  and the 4 moves. Your items and sets are remembered next time.
  By default your moves/spread come from Smogon's set too.
- OPPONENT: the app assumes Smogon's set for each one (VGC set first in Doubles,
  Battle Stadium Singles set first in Singles). If a Pokemon has no Smogon set,
  it builds a sensible one from its stats and best attacking moves.
  The grey "Assumed:" line under each opponent shows exactly what was assumed.
  If you see their real item or a move in battle, click "Set" and change it.
- FIELD BAR (top): Weather, Terrain, Trick Room, plus Tailwind / Reflect /
  Light Screen / Aurora Veil / Helping Hand / Friend Guard for each side.
  Every change recalculates instantly. "Reset field" clears them;
  "New battle" clears the opponent, all HP/boosts and the field.
- DAMAGE CALC tab: a 6x6 table. Each box shows your best move vs. them (top) and
  their best move vs. you (bottom) with % damage and KO chance.
  Green = you win that exchange, red = they do, brown = even.
  Click a box to see every move, speeds and who moves first.
  Under that, set live HP %, status (burn, paralysis...) and stat boosts
  (-6 to +6) for both Pokemon as the battle goes on. An opponent at 0% HP
  counts as fainted and is left out of the picks.

HOW IT SCORES
For each of your Pokemon vs. each of theirs, the calc works out how many hits
each side needs to KO the other (using KO chances) and who moves first (speed,
Tailwind, Trick Room, Choice Scarf, paralysis, priority moves).
    score = (hits they need) - (hits you need) +0.5 if you move first / -0.5 if not
    (limited to -2 ... +2)
- If a Pokemon isn't in the damage calc data, the CSV's Verdict column is used
  instead: Strongly favored +2 | Favored +1 | Even 0 | Unfavored -1 | Strongly unfavored -2
- Each of your Pokemon gets the total against the opponent's team.
- Highest total is picked first. Ties are broken by the CSV's Net_Score,
  then by more wins, then fewer losses.
- Under each of your Pokemon: its total and who it beats / loses to, with the
  KO that decides it (e.g. "beats Dragonite (OHKO)").

HOW IT PICKS THE ORDER
- Uses the same scores as above. Each opposing Pokemon is weighted by its usage % in the CSV (1x for unused,
  up to 3x for the most used), since popular picks are more likely to be brought.
- Doubles: every possible lead pair from your 4 picks is tried. The winner is the
  pair that best covers their team together - for each opposing Pokemon, the better
  of your two leads' matchups counts, with a small penalty if both leads lose to it.
  The other two go in the back, the stronger one first.
- Singles: the lead is the pick with the best usage-weighted matchups; the
  other two follow, strongest first.

LIVE FILE
- Edit the CSV (or switch files with "Load matchup file...") and save -
  within ~2 seconds the app reloads it and re-picks your team. No restart needed.
- The line under the toolbar shows "Live: <file name>" and when it last updated.
- Excel .xlsx matchup files still work too.

NOTES / LIMITS
- Stats and items of opposing Pokemon are assumptions (Smogon sets), as are the
  moves your Pokemon use unless you set them. Abilities that change the field on
  entry (Drizzle, Drought, Intimidate...) are not applied automatically - set the
  weather or the -1 Atk boost yourself in the field bar / Damage Calc tab.
- Critical hits, Protect, redirection and two attacks into one target are not modelled.
- Running the .py version instead of the .exe: keep damage_calc.py and
  champions_data.json in the same folder as team_planner.pyw.
```

## Files
- `Team Planner.exe` — the app (Windows, built with PyInstaller)
- `team_planner.pyw` — app source (tkinter)
- `damage_calc.py` — Python port of Smogon's damage calc, Champions mechanics
- `champions_data.json` — Pokémon / move / item data, Smogon sets and learnsets
- `champions_mc_all_matchups.csv` — matchup sheet
- `tools/build_data.py` — rebuilds `champions_data.json` from @smogon/calc and @pkmn/dex data files
- `tools/build.py` — PyInstaller build script
