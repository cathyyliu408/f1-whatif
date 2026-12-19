# F1 What-If API

Base URL: `http://localhost:8000` on your own computer (start it with `make api`), or the hosted API at
<https://f1-whatif-api.onrender.com>. Interactive documentation, generated from the code, is at `/docs` on
either address.

Every response is JSON. The dashboard gets all its data from these routes.

## Speed: saved answers

Three routes re-score every season: `/validate` (no season), `/analysis/flips` and `/analysis/robustness`
(no season). Their answers for the settings the dashboard uses (every points system with and without
half-points races; robustness with the real rules, k = 1000, seed 42, delta = 0, 0.05, …, 0.5) are saved in
the database by `make precompute`, like the default Monte Carlo results. Any other setting is computed the
first time and remembered until the API restarts. A saved answer is used only if it was computed on the
current data (`data_version`), and it is identical to a freshly computed one (tested).

## Errors (all routes)

| Code | When | Body |
|---|---|---|
| 422 | A parameter has the wrong type or is out of range | `{"detail": [{"loc": ["query", "<field>"], "msg": "..."}]}`, naming the bad field |
| 404 | The season or driver is not in our data | `{"detail": "Season 2099 not found. Available: 1950-2026."}` |
| 400 | Valid request, but outside the project's scope | `{"detail": "<plain-English explanation>"}` |
| 503 | The database has not been built | `{"detail": "Database data/f1.sqlite not found. Run `make data` first."}` |

Example 422:

```
GET /data/results?limit=5000
```
```json
{"detail": [{"type": "less_than_equal", "loc": ["query", "limit"],
             "msg": "Input should be less than or equal to 1000", "input": "5000", "ctx": {"le": 1000}}]}
```

---

## GET /

The API's home address has no data of its own: it redirects (HTTP 307) to the interactive docs at `/docs`,
so a visitor who opens the bare address lands somewhere useful instead of seeing `{"detail": "Not Found"}`.
It is not listed in `/docs`.

---

## GET /health

Is the API running?

- Parameters: none
- Response: `status` (string)

```
GET /health
```
```json
{"status": "ok"}
```

---

## GET /schema

Every table in the database, how many rows it has, and each column's type and meaning.

- Parameters: none
- Response: list of tables, each with
  `table` (string), `description` (string), `rows` (int),
  `columns` (list of `name` string, `type` string, `meaning` string)

```
GET /schema
```
```json
[
  {
    "table": "seasons",
    "description": "One row per season.",
    "rows": 77,
    "columns": [
      {"name": "season", "type": "INTEGER", "meaning": "Year, e.g. 2021"},
      {"name": "approximate", "type": "INTEGER",
       "meaning": "1 if before 1991 (re-scoring is approximate: dropped scores and shared drives not modeled)"}
    ]
  },
  ...
]
```

---

## GET /pipeline

How the data got here: the pipeline stages, rows per table, and the cleaning log.

- Parameters: none
- Response:
  `stages` (list of strings), `data_version` (string, fingerprint of the raw data),
  `built_at` (string, UTC time), `seasons` (string), `row_counts` (object: table → int),
  `cleaning_log` (list of `step`, `table_name`, `rows_before`, `rows_after`, `note`)

```
GET /pipeline
```
```json
{
  "stages": ["acquire (Jolpica-F1 API, cached)", "clean", "store (SQLite)", "analyze", "API", "dashboard"],
  "data_version": "29085460b5a2",
  "built_at": "2026-12-08T05:36:34+00:00",
  "seasons": "1950-2026",
  "row_counts": {"seasons": 77, "races": 1172, "results": 26379, "sprint_results": 612,
                 "statuses": 136, "race_flags": 7, "official_standings": 3131,
                 "cleaning_log": 9, "mc_cache": 60, "meta": 3},
  "cleaning_log": [
    {"step": "flatten + type", "table_name": "results", "rows_before": 26379, "rows_after": 26379,
     "note": "one row per driver per race; numbers cast from text"},
    ...
  ]
}
```

---

## GET /data/results

Cleaned race results, one row per driver per race, ordered by season, round and finishing position.
This is the main data endpoint.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `season` | int ≥ 1950 | all | Only this season |
| `driver` | string | all | Only this `driver_id`, e.g. `hamilton` |
| `limit` | int 1–1000 | 100 | Rows per page |
| `offset` | int ≥ 0 | 0 | Rows to skip |

Response: `total` (int, rows matching the filters), `limit` (int), `offset` (int),
`next_offset` (int, or null on the last page), `rows` (list). Each row has the columns of the
`results` table (see `/schema`): `season`, `round`, `driver_id`, `driver_name`, `constructor_id`,
`car_number`, `grid`, `position_text`, `finish_pos` (null if not classified), `classified`,
`points_official`, `laps`, `status`, `status_category`, `fastest_lap_rank` (null before 2004).

Errors: 404 for an unknown season or driver; 422 for a bad `limit`, `offset` or `season`.

```
GET /data/results?season=2021&driver=hamilton&limit=2
```
```json
{
  "total": 22,
  "limit": 2,
  "offset": 0,
  "next_offset": 2,
  "rows": [
    {"season": 2021, "round": 1, "driver_id": "hamilton", "driver_name": "Lewis Hamilton",
     "constructor_id": "mercedes", "car_number": 44, "grid": 2, "position_text": "1",
     "finish_pos": 1, "classified": 1, "points_official": 25.0, "laps": 56,
     "status": "Finished", "status_category": "finished", "fastest_lap_rank": 4},
    {"season": 2021, "round": 2, "driver_id": "hamilton", "driver_name": "Lewis Hamilton",
     "constructor_id": "mercedes", "car_number": 44, "grid": 1, "position_text": "2",
     "finish_pos": 2, "classified": 1, "points_official": 19.0, "laps": 63,
     "status": "Finished", "status_category": "finished", "fastest_lap_rank": 1}
  ]
}
```

To read every page: request again with `offset=next_offset` until `next_offset` is null.

---

## GET /data/summary

Counts for the whole dataset and for each season, computed by the database: one small answer however
many rows there are. The dashboard's Overview page uses this instead of downloading every result
(27 pages of 1,000 rows today, 259 pages in our benchmark at ten times the 1950–2025 data).

- Parameters: none
- Response: `seasons`, `first_season`, `last_season`, `races`, `results`, `drivers` (ints), and
  `per_season` (list of `season`, `races`, `drivers`, `results` (ints), `by_category`
  (object: status category → number of results), and the official champion: `champion_id`,
  `champion_name` (strings), `champion_points` (float, official total) and `champion_wins` (int)).
- Errors: 503 if the database is missing.

```
GET /data/summary
```
```json
{
  "seasons": 77, "first_season": 1950, "last_season": 2026,
  "races": 1172, "results": 26379, "drivers": 820,
  "per_season": [
    ...
    {"season": 2026, "races": 23, "drivers": 25, "results": 506,
     "by_category": {"finished": 408, "other": 98},
     "champion_id": "antonelli", "champion_name": "Andrea Kimi Antonelli", "champion_points": 442.0, "champion_wins": 10}
  ]
}
```

---

## GET /statuses

Every status text and the category we assigned it (from `src/f1whatif/status_map.csv`).
By default, only `mechanical` failures are re-rolled by the luck simulator.

- Parameters: none
- Response: list of `status` (string), `category` (string: finished / mechanical / driver_error /
  collision / other), `count` (int), most common first

```
GET /statuses
```
```json
[
  {"status": "Finished", "category": "finished", "count": 8266},
  {"status": "+1 Lap", "category": "finished", "count": 3850},
  {"status": "Engine", "category": "mechanical", "count": 2011},
  ...
]
```

---

## GET /rules

All points-system presets, optionally with one season's official rules.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `season` | int | none | Also return this season's official rules (404 if unknown) |

Response: list of rules, each with `name` (string), `points` (list of numbers, for 1st, 2nd, ...),
`sprint_points` (list), `fastest_lap_bonus` (int), `fastest_lap_top` (int or null = any finisher),
`best_n` (int or null = all races count), `description` (string).

```
GET /rules?season=2021
```
```json
[
  {"name": "p1950s", "points": [8.0, 6.0, 4.0, 3.0, 2.0], "sprint_points": [],
   "fastest_lap_bonus": 1, "fastest_lap_top": null, "best_n": null,
   "description": "1950s: top 5 score, +1 for fastest lap"},
  ...
  {"name": "official 2021", "points": [25.0, 18.0, 15.0, 12.0, 10.0, 8.0, 6.0, 4.0, 2.0, 1.0],
   "sprint_points": [3.0, 2.0, 1.0], "fastest_lap_bonus": 1, "fastest_lap_top": 10,
   "best_n": null, "description": "The real 2021 rules"}
]
```

---

## GET /validate

Does our calculator, run with the real rules, reproduce the official final standings?
Compares every driver's points, and the order of every driver Jolpica ranks.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `season` | int ≥ 1991 | all of 1991 onward | One season |

Response: `seasons_checked` (int), `seasons_matching` (int), `all_match` (bool), `seasons` (list of
`season` int, `match` bool, `champion_official` string, `champion_ours` string,
`drivers_compared` int, `differences` list of `driver_id`, `problem` ("points" or "order"),
`official`, `ours`).

Errors: 400 for a season before 1991 (re-scoring is approximate there); 404 for an unknown season.

```
GET /validate?season=2021
```
```json
{
  "seasons_checked": 1,
  "seasons_matching": 1,
  "all_match": true,
  "seasons": [
    {"season": 2021, "match": true, "champion_official": "max_verstappen",
     "champion_ours": "max_verstappen", "drivers_compared": 21, "differences": []}
  ]
}
```

```
GET /validate?season=1988
```
```json
{"detail": "Validation covers 1991 onward. Before 1991, dropped scores and shared drives are not modeled, so 1988 is re-scored only approximately."}
```

---

## GET /analysis/rescore

**Analysis 1.** Re-score one season under a preset points system and compare with the official result.
Race results are unchanged; only the points each position is worth changes.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `season` | int (required) | none | Season to re-score |
| `rules` | one of `official`, `p1950s`, `p1961_1990`, `p1991_2002`, `p2003_2009`, `p2010` | `official` | Points system |
| `quirks` | bool | `true` | Apply half/double-points races (`false` = every race counts the same) |

Response:
`season` (int), `rules` (the rules used, same shape as `/rules`), `quirks` (bool),
`approximate` (bool, true before 1991), `champion_official` (string), `champion_new` (string),
`champion_changed` (bool), `kendall_tau_top10` (float, −1 to 1: how similar the order of the official
top 10 is in the new table; 1 = identical), `standings_new` and `standings_official` (lists of
`position`, `driver_id`, `driver_name`, `points`, `wins`), `notes` (list of strings, e.g. approximate
season or excluded driver), `cumulative` (list of `round`, `race_name`, `driver_id`,
`cumulative_points`, for the new top 5 and the official champion).

Errors: 404 unknown season; 422 missing `season` or unknown `rules` name.

Notes: Michael Schumacher (1997) was excluded from that championship, so he is left out of
`standings_new` under every points system. With a preset, 2021+ seasons keep their real sprint points.

```
GET /analysis/rescore?season=2008&rules=p1991_2002
```
```json
{
  "season": 2008,
  "rules": {"name": "p1991_2002", "points": [10.0, 6.0, 4.0, 3.0, 2.0, 1.0], "sprint_points": [],
            "fastest_lap_bonus": 0, "fastest_lap_top": 10, "best_n": null,
            "description": "1991-2002: 10 for a win, top 6 score"},
  "quirks": true,
  "approximate": false,
  "champion_official": "hamilton",
  "champion_new": "massa",
  "champion_changed": true,
  "kendall_tau_top10": 0.9111,
  "standings_new": [
    {"position": 1, "driver_id": "massa", "driver_name": "Felipe Massa", "points": 83.0, "wins": 6},
    {"position": 2, "driver_id": "hamilton", "driver_name": "Lewis Hamilton", "points": 80.0, "wins": 5},
    ...
  ],
  "standings_official": [
    {"position": 1, "driver_id": "hamilton", "driver_name": "Lewis Hamilton", "points": 98.0, "wins": null},
    {"position": 2, "driver_id": "massa", "driver_name": "Felipe Massa", "points": 97.0, "wins": null},
    ...
  ],
  "notes": [],
  "cumulative": [
    {"round": 1, "race_name": "Australian Grand Prix", "driver_id": "massa", "cumulative_points": 0.0},
    {"round": 1, "race_name": "Australian Grand Prix", "driver_id": "hamilton", "cumulative_points": 10.0},
    ...
  ]
}
```

---

## POST /analysis/rescore

Same as the GET route, but with your own points system in the JSON body (e.g. from the dashboard sliders).

Body:

| Field | Type | Default | Meaning |
|---|---|---|---|
| `season` | int (required) | none | Season to re-score |
| `rules.points` | list of numbers (required) | none | Points for 1st, 2nd, ...: 1–20 values, none negative, never increasing |
| `rules.sprint_points` | list of numbers | `[]` | Sprint points (empty = sprints score nothing) |
| `rules.fastest_lap_bonus` | int ≥ 0 | 0 | Extra points for the fastest lap |
| `rules.fastest_lap_top` | int or null | 10 | Bonus only if finishing in this top N |
| `rules.best_n` | int ≥ 1 or null | null | Count only each driver's best N races |
| `quirks` | bool | `true` | Apply half/double-points races |

Response: same as GET. Errors: 404 unknown season; 422 invalid table, with the reason.

```
POST /analysis/rescore
{"season": 2008, "rules": {"points": [1]}}
```
"Winner takes all": only wins count, so Massa (6 wins) beats Hamilton (5).
```json
{"season": 2008, "champion_official": "hamilton", "champion_new": "massa", "champion_changed": true,
 "kendall_tau_top10": 0.7778, "rules": {"name": "custom", "points": [1.0], ...}, ...}
```

```
POST /analysis/rescore
{"season": 2008, "rules": {"points": [10, 20]}}
```
```json
{"detail": "Invalid points table: points must not increase from one position to the next"}
```
(status 422)

---

## GET /analysis/flips

**Analysis 1, every season at once.** Re-score all 77 seasons under one points system and report where
the champion changes. Used for the dashboard's seasons × points-systems grid (one call per system).

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `rules` | preset name (as above) | `p2010` | Points system applied to every season |
| `quirks` | bool | `true` | Apply half/double-points races |

Response: `rules` (string), `quirks` (bool), `seasons_checked` (int), `flips_count` (int, all seasons),
`flips_count_exact` (int, 1991 onward only), `seasons` (list of `season`, `approximate`,
`champion_official`, `champion_new` (driver IDs), `champion_official_name`, `champion_new_name` (full names),
`champion_changed`, `kendall_tau_top10`).

Errors: 422 unknown `rules` name. Takes about 0.7 s (77 seasons).

```
GET /analysis/flips?rules=p2010
```
```json
{
  "rules": "p2010",
  "quirks": true,
  "seasons_checked": 77,
  "flips_count": 7,
  "flips_count_exact": 2,
  "seasons": [
    ...
    {"season": 1994, "approximate": false, "champion_official": "michael_schumacher",
     "champion_new": "damon_hill", "champion_official_name": "Michael Schumacher",
     "champion_new_name": "Damon Hill", "champion_changed": true, "kendall_tau_top10": 0.9111},
    {"season": 1995, "approximate": false, "champion_official": "michael_schumacher",
     "champion_new": "michael_schumacher", "champion_official_name": "Michael Schumacher",
     "champion_new_name": "Michael Schumacher", "champion_changed": false, "kendall_tau_top10": 0.7778},
    ...
  ]
}
```

---

## GET /analysis/robustness

**Analysis 2.** How safe was each title? Makes K random points tables near the chosen one and reports
the share of tables in which the champion still wins.

Each random table: every position's points are multiplied by (1 + e), with e drawn from
Uniform(−delta, +delta); the table is then sorted high to low so a higher place is never worth less.
The reference champion is the champion under the unchanged table (with `rules=official`, the real champion).

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `season` | int | all seasons | One season |
| `delta` | float 0–0.5 | 0.2 | Maximum relative change per position (0.2 = up to ±20%) |
| `k` | int 1–10000 | 1000 | Number of random tables |
| `seed` | int ≥ 0 | 42 | Random seed: the same seed always gives the same answer |
| `curve` | bool | false | Also return robustness for delta = 0, 0.05, …, 0.5 (needs `season`) |
| `rules` | preset name | `official` | Points table to perturb |
| `quirks` | bool | true | Apply half/double-points races |

Response: `rules`, `quirks`, `delta`, `k`, `seed`, `seasons` (list of `season` int, `approximate` bool,
`champion_reference` string, `champion_name` string, `robustness` float 0–1, `title_share` object:
driver_id → share of tables that driver won, `driver_names` object: driver_id → full name), `curve` (list of `delta`, `robustness`; null unless `curve=true`).

Built-in check: `delta=0` gives robustness 1.0 for every season.

Errors: 400 `curve=true` without a season; 404 unknown season; 422 `delta` outside 0–0.5, `k` outside
1–10000, a negative `seed`, or unknown `rules`. All 77 seasons at k=1000 take about 1 second.

```
GET /analysis/robustness?season=2008&curve=true
```
```json
{
  "rules": "official", "quirks": true, "delta": 0.2, "k": 1000, "seed": 42,
  "seasons": [
    {"season": 2008, "approximate": false, "champion_reference": "hamilton",
     "champion_name": "Lewis Hamilton", "robustness": 0.723,
     "title_share": {"hamilton": 0.723, "massa": 0.277},
     "driver_names": {"hamilton": "Lewis Hamilton", "massa": "Felipe Massa"}}
  ],
  "curve": [
    {"delta": 0.0, "robustness": 1.0}, {"delta": 0.05, "robustness": 0.992},
    {"delta": 0.1, "robustness": 0.874}, {"delta": 0.15, "robustness": 0.792},
    {"delta": 0.2, "robustness": 0.723}, {"delta": 0.25, "robustness": 0.687},
    {"delta": 0.3, "robustness": 0.644}, {"delta": 0.35, "robustness": 0.619},
    {"delta": 0.4, "robustness": 0.583}, {"delta": 0.45, "robustness": 0.559},
    {"delta": 0.5, "robustness": 0.538}
  ]
}
```

```
GET /analysis/robustness
```
Every season (abridged):
```json
{
  "rules": "official", "quirks": true, "delta": 0.2, "k": 1000, "seed": 42,
  "seasons": [
    ...
    {"season": 2007, "approximate": false, "champion_reference": "raikkonen",
     "champion_name": "Kimi Räikkönen", "robustness": 0.564,
     "title_share": {"raikkonen": 0.564, "hamilton": 0.296, "alonso": 0.14},
     "driver_names": {"raikkonen": "Kimi Räikkönen", "hamilton": "Lewis Hamilton", "alonso": "Fernando Alonso"}},
    ...
    {"season": 2023, "approximate": false, "champion_reference": "max_verstappen",
     "champion_name": "Max Verstappen", "robustness": 1.0, "title_share": {"max_verstappen": 1.0},
     "driver_names": {"max_verstappen": "Max Verstappen"}},
    ...
  ],
  "curve": null
}
```

```
GET /analysis/robustness?curve=true
```
```json
{"detail": "curve=true needs a season, e.g. /analysis/robustness?season=2008&curve=true"}
```
(status 400)

---

## GET /analysis/montecarlo

**Analysis 3.** The luck simulator: if cars had not broken down, who would have won the title?
Seasons from 1991 on only.

One simulated season: every result lost to bad luck (driver not classified, status category in `luck`)
except penalties (Disqualified, Excluded, Underweight, which are never re-rolled) gets a finishing position instead: a random draw from the positions that driver actually finished in that
season (`method=bootstrap`), or the middle one of them (`method=median`). A driver with fewer than 3
finishes also uses their teammate's. The driver is put in at that position and everyone at or below it
moves down one place (several in one race: one at a time, in random order). The real fastest-lap holder
keeps the bonus if their new place still qualifies. Then the season is scored with `rules`.
This is repeated `n` times.

- `probability` = share of simulations the driver won; `ci_low`/`ci_high` = 95% Wilson score interval.
  At n = 10,000 it is at most about ±1 percentage point, and it never collapses to a single point:
  a driver who wins 0 of 10,000 simulations gets [0, 0.0004], not [0, 0]. It covers only the uncertainty
  from running a finite number of simulations, not whether the simulation model is right.
- `actual_points` = the season as it happened (no re-rolls), scored with `rules`. It equals the real total
  only with `rules=official`.
- `points_lost_to_bad_luck` = mean simulated points − `actual_points` (negative = the driver lost points
  because re-rolled rivals were put in ahead of them).
- `luck_index` = the real champion's probability. Low = a lucky title.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `season` | int, required | — | Season, 1991 or later |
| `rules` | preset name | `official` | Points system for scoring each simulation |
| `luck` | list | `mechanical` | What counts as bad luck: `mechanical`, `collision`, `driver_error`, `other`, or `none`. Repeat to combine: `luck=mechanical&luck=collision`. Penalties (Disqualified, Excluded, Underweight) are in `other` but are never re-rolled |
| `method` | `bootstrap` / `median` | `bootstrap` | Random draw from the driver's own finishes, or their middle finish |
| `n` | int 100–20000 | 10000 | Number of simulated seasons |
| `seed` | int ≥ 0 | 42 | Random seed: the same seed always gives the same answer |

Response: `season`, `rules`, `luck`, `method`, `n`, `seed`, `champion_official`, `champion_official_name`,
`luck_index`, `rerolled_results` (how many results were re-rolled), `rerolled_with_teammate`,
`not_rerolled` (bad-luck results with no finishes to draw from), `rerolls` (list of `round`, `driver_id`,
`status`), `drivers` (list, most likely champion first: `driver_id`, `driver_name`, `probability`, `ci_low`,
`ci_high`, `actual_points`, `mean_points`, `points_lost_to_bad_luck`, `rerolled_results`),
`histogram` (final points of the two most likely champions: `bin_edges`, `counts` per driver,
`actual_points` per driver) and `from_cache`.

The default settings for every season from 1991 on are precomputed (`make precompute`) and come back
instantly with `from_cache: true`. Anything else runs live: one season at n = 10,000 takes about 0.1 s.

Built-in check: `luck=none` gives the real champion probability 1.0 in every season.

Errors: 400 season before 1991; 404 unknown season; 422 missing season, negative `seed`, `n` outside 100–20000,
or an unknown `luck`, `method` or `rules`.

```
GET /analysis/montecarlo?season=2008
```
Abridged (`rerolls`, `drivers` and the histogram are cut short):
```json
{
  "season": 2008, "rules": "official", "luck": ["mechanical"], "method": "bootstrap",
  "n": 10000, "seed": 42,
  "champion_official": "hamilton", "champion_official_name": "Lewis Hamilton",
  "luck_index": 0.1839,
  "rerolled_results": 30, "rerolled_with_teammate": 1, "not_rerolled": 0,
  "rerolls": [{"round": 1, "driver_id": "sato", "status": "Transmission"}, ...],
  "drivers": [
    {"driver_id": "massa", "driver_name": "Felipe Massa", "probability": 0.8161,
     "ci_low": 0.8084, "ci_high": 0.8236, "actual_points": 97.0, "mean_points": 100.3,
     "points_lost_to_bad_luck": 3.3, "rerolled_results": 1},
    {"driver_id": "hamilton", "driver_name": "Lewis Hamilton", "probability": 0.1839,
     "ci_low": 0.1764, "ci_high": 0.1916, "actual_points": 98.0, "mean_points": 95.18,
     "points_lost_to_bad_luck": -2.82, "rerolled_results": 0},
    ...
  ],
  "histogram": {
    "bin_edges": [87.0, 88.0, 89.0, ...],
    "counts": {"massa": [0, 6, 8, ...], "hamilton": [1, 4, 19, ...]},
    "actual_points": {"massa": 97.0, "hamilton": 98.0}
  },
  "from_cache": true
}
```
Massa's one re-rolled result is his engine failure in Australia (round 1). Giving him a typical finish
there makes him champion in 82% of simulations: he lost the 2008 title by 1 point, so almost any
extra finish is enough. (Massa's famous Hungary engine failure is not re-rolled: he was still classified 17th.)

```
GET /analysis/montecarlo?season=1988
```
```json
{"detail": "The luck simulator covers 1991 onwards: before that our scoring is approximate and mechanical failures were far more common."}
```
(status 400)

---

## GET /analysis/montecarlo/convergence

Do we run enough simulations? One run of 10,000 simulations with the given settings (the same as
`/analysis/montecarlo`, so the last point equals its answer at n = 10,000); the estimated title
probability after the first 100, 200, 500, 1,000, 2,000, 5,000 and 10,000 of them, for the (up to 3)
drivers who win most often. The lines should flatten out: from 5,000 to 10,000 no estimate moves by
1 percentage point or more, in any season (tested).

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `season` | int, required | — | Season, 1991 or later |
| `seed` | int ≥ 0 | 42 | Random seed |
| `rules` | preset name | `official` | As in `/analysis/montecarlo` |
| `luck` | list | `mechanical` | As in `/analysis/montecarlo` (repeat to combine; `none` = nothing) |
| `method` | `bootstrap` / `median` | `bootstrap` | As in `/analysis/montecarlo` |

Errors: as for `/analysis/montecarlo`.

```
GET /analysis/montecarlo/convergence?season=2008
```
```json
{
  "season": 2008, "seed": 42,
  "ns": [100, 200, 500, 1000, 2000, 5000, 10000],
  "drivers": [
    {"driver_id": "massa", "driver_name": "Felipe Massa",
     "estimates": [0.89, 0.84, 0.826, 0.819, 0.817, 0.8154, 0.8161]},
    {"driver_id": "hamilton", "driver_name": "Lewis Hamilton",
     "estimates": [0.11, 0.16, 0.174, 0.181, 0.183, 0.1846, 0.1839]}
  ]
}
```
