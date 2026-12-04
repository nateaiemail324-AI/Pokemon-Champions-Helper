# Pokemon Champions Team Planner

A Windows desktop app that picks which of your 6 Pokémon to bring (and in what order) against an opponent's team, using a matchup spreadsheet.

**Download:** `Team Planner.exe` — double-click to run, no install needed.

```
CHAMPIONS TEAM PLANNER
======================

OPEN IT
1. Put "Team Planner.exe" in any folder (Desktop is fine).
2. Put champions_mc_all_matchups.csv in the same folder (or leave it in Downloads).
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

HOW IT SCORES (from the CSV's Verdict column)
    Strongly favored +2 | Favored +1 | Even 0 | Unfavored -1 | Strongly unfavored -2
- Each of your Pokemon gets the total of its matchups against the opponent's team.
- Highest total is picked first. Ties are broken by the CSV's Net_Score,
  then by more wins, then fewer losses.
- Under each of your Pokemon: its total, and who it beats / loses to
  ("(strongly)" marks the +2 / -2 matchups).

HOW IT PICKS THE ORDER
- Each opposing Pokemon is weighted by its usage % in the CSV (1x for unused,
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
```

## Files
- `Team Planner.exe` — the app (Windows, built with PyInstaller)
- `team_planner.pyw` — app source (tkinter)
- `champions_mc_all_matchups.csv` — matchup sheet
- `tools/build.py` — PyInstaller build script
