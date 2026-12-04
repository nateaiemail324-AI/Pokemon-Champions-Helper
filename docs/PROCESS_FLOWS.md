# Process flows

How data moves through the Champions Team Planner. GitHub renders these diagrams (Mermaid).

## 1. Data use update

### Building the database (`tools/build_db.py`)
```mermaid
flowchart TD
    A[Smogon usage stats<br/>chaos JSON: VGC doubles + BSS singles] --> C
    B[champions_data.json<br/>species, moves, items from Smogon's calc] --> C
    C[database.build] --> D[pokemon table<br/>base stats, types, abilities, usage %]
    C --> E[usage_detail table<br/>items, abilities, spreads, moves, teammates %]
    C --> F["sets table<br/>rank 1 = most used item + ability + spread + moves<br/>rank 2+ = Smogon analysis sets<br/>generated sets for Reg M-D Pokemon with no stats yet"]
    D & F --> G[recompute_matchups<br/>damage calc for every pair, both formats]
    G --> H[matchups table<br/>score -2..+2, verdict]
    H --> I[(champions.db)]
    D --> I
    E --> I
    F --> I
```

### Using and editing the data in the app
```mermaid
flowchart TD
    A[App starts] --> B{champions.db in<br/>Documents/Champions Team Planner?}
    B -- no --> C[Copy the bundled database there]
    B -- yes --> D[Load it]
    C --> D
    D --> E["db.apply_to(calc): base stats, types and sets feed the damage calc"]
    E --> F[Team Preview / Damage Calc use the rank-1 set for each opponent]
    G[Data tab: double-click a row, edit, Save] --> H[db.update_row, sets row marked edited]
    H --> E
    I[Outside edit, e.g. DB Browser for SQLite] --> J[File watcher sees a new timestamp] --> D
    K[Recalculate matchups button] --> L[Background thread: recompute_matchups] --> D
```
