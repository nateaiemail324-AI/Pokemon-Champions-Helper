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

## 2. Team builder update

### Saved teams and Showdown paste
```mermaid
flowchart TD
    A[Team menu] -->|switch| B[Save current team to teams.json] --> C[Load chosen team into My Team]
    A -->|New / Duplicate / Rename / Delete| D[TeamStore updates teams.json]
    E[Import paste] --> F[Parse each block: species, item, ability, nature, EVs/SPs, moves]
    F --> G{EVs over 32?}
    G -- yes --> H[Convert to stat points: EV / 8]
    G -- no --> I[Use as stat points]
    H & I --> J[Warnings: unknown moves / items, too many points] --> K[Save as a new team]
    L[Export paste] --> M[Full set of each Pokemon to Showdown text + clipboard]
```

### Threats, coverage and speed tiers
```mermaid
flowchart TD
    A[My 6 with full sets] --> B
    M[50 most used Pokemon with their most used sets] --> B
    B[Damage calc duel: every one of mine vs each meta Pokemon] --> C["threat = usage % x max(0, -worst score)"]
    C --> D[Threat list: sorted, with how many it beats and my best answer]
    A --> E[Type chart: each attacking type vs my team, abilities included] --> F[Coverage: weak / resist counts and my best hit per type]
    A & M --> G[Final speed: normal, Choice Scarf, Tailwind, paralysis] --> H{Order}
    H -- normal --> I[Fastest first]
    H -- Trick Room --> J[Slowest first]
```

## 3. Main tab update

### Which 4 they bring, and my picks
```mermaid
flowchart TD
    A[Their 6 entered] --> B[Damage calc: each of mine vs each of theirs]
    B --> C[Average score of my team vs each of theirs]
    U[Usage weight 1x..3x from the database] --> D
    C --> D["likelihood = usage weight x (2.5 - my average score)"]
    S[Seen this battle: on field, damaged, statused, boosted] --> E
    D --> E[Rank: seen first, then likelihood] --> F[Banner: Likely brings top 4 / top 3 in Singles]
    E --> G[Bring chance per Pokemon becomes its weight in my lead choice]
```

### Lead pair with synergy
```mermaid
flowchart TD
    A[My best 4 by total score] --> B[Every pair of the 4]
    B --> C["coverage = sum over theirs of weight x (best of the two + 0.25 x worse)"]
    B --> D[Synergy points: Fake Out, redirection, Trick Room + slow partner, Tailwind, weather/terrain + abuser, Intimidate, immune to partner's spread move]
    B --> E[Penalties: spread move hits partner, Trick Room + fast partner, Tailwind + Trick Room, shared weaknesses]
    C & D & E --> F["pair value = coverage + 0.25 x synergy x total weight"]
    F --> G[Best pair leads, other two in back] --> H[Banner shows Together: reasons]
```

### During the battle: on-field panel and Mega toggle
```mermaid
flowchart TD
    A[Click Field on a Pokemon] --> B{Already 2 on that side?<br/>1 in Singles}
    B -- yes --> C[The one out longest leaves the field] --> D
    B -- no --> D[Mark it on the field]
    D --> E[Panel: only the on-field matchups, best move each way, who moves first]
    D --> F[Speed order with Tailwind, Trick Room, Scarf, paralysis, boosts]
    D --> G[Your pair's synergy note]
    E --> H[Click a matchup: open it on Damage Calc]
    I[Click Mega / Base form] --> J[Rebuild the Pokemon: Mega form or base form with its own ability] --> K[Every matchup, the picks and the panel recalculate]
    L[New battle] --> M[Clear the field, Mega back on, HP / boosts reset]
```
