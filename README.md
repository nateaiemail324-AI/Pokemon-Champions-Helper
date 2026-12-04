# Pokemon Champions Team Planner

A Windows desktop app that picks which of your 6 Pokémon to bring (and in what order) against an opponent's team. It uses a Smogon-style damage calculator (Pokémon Champions mechanics) and a SQLite database built from Smogon's monthly usage stats.

**Download:** `Team Planner.exe`. Double-click to run, no install needed.

```
CHAMPIONS TEAM PLANNER
======================

OPEN IT
1. Put "Team Planner.exe" in any folder (Desktop is fine).
2. Double-click "Team Planner.exe". No Python or setup needed.
   The first time, it creates the folder  Documents\Champions Team Planner
   with its database (champions.db) in it.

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
- OPPONENT: the app assumes Smogon's most used set for each one (VGC usage in
  Doubles, Battle Stadium Singles usage in Singles) - see the Data tab.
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
- If a Pokemon isn't in the damage calc, the database's precomputed matchup is used.
- Each of your Pokemon gets the total against the opponent's team.
- Highest total is picked first. Ties are broken by the damage difference,
  then by more wins, then fewer losses.
- Under each of your Pokemon: its total and who it beats / loses to, with the
  KO that decides it (e.g. "beats Dragonite (OHKO)").

WHICH 4 THEY'LL BRING
Under "Opponent", the app guesses which of their 6 they're most likely to bring:
      likelihood = usage weight (1x unused ... 3x most used)  x  how well it does vs your team
Likely picks get a star and a rough chance; the banner lists the predicted 4 (3 in Singles).
Anything you've seen this battle (on the field, damaged, boosted or statused) counts as brought.

HOW IT PICKS THE ORDER
- Uses the same scores as above. Each opposing Pokemon is weighted by how likely they
  are to bring it (the guess above: 1x ... about 3x).
- Doubles: every possible lead pair from your 4 picks is tried. The winner is the
  pair that best covers their team together - for each opposing Pokemon, the better
  of your two leads' matchups counts, with a small penalty if both leads lose to it -
  plus a synergy bonus for leads that help each other:
      Fake Out, Follow Me / Rage Powder, Trick Room with a slow partner, Tailwind,
      weather or terrain with a partner that uses it (Drought + Chlorophyll, Drizzle +
      Swift Swim, Electric Surge + Rising Voltage...), Intimidate, Helping Hand,
      a partner immune to your spread move (Earthquake + Levitate / Flying).
  and a penalty when they get in each other's way (Earthquake hitting your partner,
  Trick Room with a fast partner, Tailwind + Trick Room, several shared weaknesses).
  The "Together:" line under the lead shows why.
  The other two go in the back, the stronger one first.
- Singles: the lead is the pick with the best usage-weighted matchups; the
  other two follow, strongest first.

DURING THE BATTLE
- Field: click "Field" on the Pokemon that are out right now (2 per side in Doubles,
  1 in Singles; clicking a third swaps out the one that's been out longest). The
  "On the field" panel shows only those matchups (you vs. them, best move each way,
  who moves first) and the speed order with the current field: Tailwind, Trick Room,
  Choice Scarf, paralysis, stat boosts. Click a matchup to open it on Damage Calc.
  While the panel is open the boxes go compact to make room; "Clear" closes it.
- Mega: Pokemon that can Mega Evolve get a purple "Mega" button. Click it to switch
  to "Base form" (before it Mega Evolves) and back. Works for both teams.
  "New battle" resets both.

TEAM BUILDER (the "Team Builder" tab)
- Save as many teams as you like and switch between them with the Team menu
  (New, Save, Rename, Duplicate, Delete). Each team keeps every Pokemon's full set:
  item, ability, nature, stat points and moves. Teams are saved in
  Documents\Champions Team Planner\teams.json and the current one reopens next time.
- "Import paste" reads a team copied from Pokemon Showdown's teambuilder;
  "Export paste" writes yours in the same format (and copies it to the clipboard).
  Stat points are written on the EVs line, as Showdown does for Champions. A paste
  with real EVs (up to 252) is converted to stat points (about 8 EVs = 1 point).
- Threats: the 50 most used Pokemon in the format, ranked by
      threat = usage %  x  how badly your worst matchup against it goes
  with how many of your Pokemon it beats, its best move, and your best answer.
- Coverage & weaknesses: how much each attacking type hurts each of your Pokemon
  (abilities like Levitate / Flash Fire included), how many are weak or resist,
  and the best your own moves do against each type.
- Speed tiers: your Pokemon among the 40 most used ones (their most common
  spread), with Choice Scarf, Tailwind and paralysis speeds. Switch to
  "Trick Room order" to see who moves first under Trick Room.

DATA (the "Data" tab and champions.db)
All the data lives in one database file, Documents\Champions Team Planner\champions.db
(it replaces the old matchup CSV). Open the "Data" tab to read and edit it:
- Pokemon       types, base stats, default ability, usage % in Doubles (VGC) and
                Singles (Battle Stadium Singles), and "Reg M-D" for the newest additions
- Sets          the set the damage calc assumes. Rank 1 = Smogon's MOST USED item,
                ability, nature + stat points and moves from the monthly usage stats
                (2026-11 ladder, 1500+ rating). Rank 2+ = Smogon's written analysis sets.
                Pokemon with no Smogon data yet (e.g. the Reg M-D additions) get a
                set generated from their base stats and best moves.
- Usage details every item / ability / spread / move / teammate % behind those sets
- Matchups      every Pokemon vs every Pokemon, recalculated with the damage calc
- Best matchups each Pokemon's 10 best matchups
- Info          when and from what the data was built
Search by name, filter Doubles / Singles, and double-click a row in Pokemon or Sets
to edit it. Edits apply to the damage calc immediately; click "Recalculate matchups"
(about 1-2 minutes) to refresh the matchup tables too. "Open data folder" shows the
file; "Reset to built-in data" undoes all your edits.
The database is a normal SQLite file, so it can also be opened with the free
"DB Browser for SQLite" - the app reloads it automatically when it's saved.

NOTES / LIMITS
- Stats and items of opposing Pokemon are assumptions (Smogon sets), as are the
  moves your Pokemon use unless you set them. Abilities that change the field on
  entry (Drizzle, Drought, Intimidate...) are not applied automatically - set the
  weather or the -1 Atk boost yourself in the field bar / Damage Calc tab.
- Critical hits, Protect, redirection and two attacks into one target are not modelled.
- Running the .py version instead of the .exe: keep damage_calc.py, database.py,
  data_tab.py, theme.py, champions_data.json and champions.db with team_planner.pyw.
- Smogon has not published usage stats for Reg M-D yet; the newest Pokemon use
  generated sets until the data is rebuilt with newer stats (tools/build_db.py).
```

## Files
- `Team Planner.exe`: the app (Windows, built with PyInstaller)
- `team_planner.pyw`: main window (tkinter)
- `builder_tab.py`, `teams.py`, `analysis.py`: team builder, saved teams and Showdown paste, threat / coverage / speed analysis
- `battle.py`: opponent bring prediction, lead-pair synergy, on-field speed order
- `data_tab.py`: the Data tab (browse and edit the database)
- `database.py`: database schema, loading, building and matchup recalculation
- `damage_calc.py`: Python port of Smogon's damage calc, Champions mechanics
- `champions.db`: the database (Pokémon, base stats, usage, most-used sets, matchups)
- `champions_data.json`: move / item / type data and learnsets for the damage calc
- `tools/build_data.py`: rebuilds `champions_data.json` from Smogon's calc source
- `tools/build_db.py`: rebuilds `champions.db` from Smogon's usage stats
- `tools/build.py`: PyInstaller build script

## Process flows
See [docs/PROCESS_FLOWS.md](docs/PROCESS_FLOWS.md).
