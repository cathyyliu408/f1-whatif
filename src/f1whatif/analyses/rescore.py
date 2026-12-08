"""Analysis 1: re-scoring and the flip finder.

Question: which championships change hands under a different points system?

Race results stay exactly as they happened; only the points each finishing
position is worth changes. For one season we compare the new standings with
the official ones:
  - champion_changed: is someone else first?
  - kendall_tau: how similar is the order of the official top 10? (1 = same
    order, 0 = unrelated, negative = reversed)
  - cumulative points race by race, for the line chart.

flips() does this for every season under one points system and lists the
titles that change hands.
"""

from scipy.stats import kendalltau

from f1whatif import db, scoring
from f1whatif.validation import FIRST_EXACT_SEASON

TOP_N_TAU = 10         #Kendall's tau is computed on the official top 10
CHART_DRIVERS = 5      #cumulative points are returned for the new top 5 (+ both champions)


def official_table(conn, season):
    """Official final standings: (ranked drivers in order, excluded drivers).

    'Excluded' = a driver who scored points but has no official position:
    only Michael Schumacher in 1997, disqualified from the championship.
    """
    official = db.read_table(
        conn, "SELECT driver_id, position, points FROM official_standings WHERE season = ?", (season,))
    #Drivers with an official position, best first.
    ranked = official.dropna(subset=["position"]).sort_values("position")
    #Drivers with points but no position (disqualified from the championship).
    excluded = official[official["position"].isna() & (official["points"] > 0)]["driver_id"].tolist()
    return ranked, excluded


def cumulative_points(results, sprints, rules, quirks, drivers):
    """Points after each round for the given drivers (for the 'title race' line chart).

    Dropped scores (best_n) are not applied here: the chart shows points as they
    were collected, race by race.
    """
    #Points per driver per race...
    scored = results[["round", "race_name", "driver_id"]].copy()
    scored["points"] = scoring.race_scores(results, rules, quirks)
    #...plus that weekend's sprint points, matched on round and driver.
    if rules.sprint_points and len(sprints):
        sprint = sprints[["round", "driver_id"]].copy()
        sprint["points"] = scoring.table_points(sprints["finish_pos"], sprints["classified"], rules.sprint_points)
        scored = scored.merge(sprint, on=["round", "driver_id"], how="outer", suffixes=("", "_sprint"))
        scored["points"] = scored["points"].fillna(0) + scored["points_sprint"].fillna(0)

    #A table with one row per round and one column per driver (0 when a driver did not race).
    per_round = (scored[scored["driver_id"].isin(drivers)]
                 .groupby(["round", "driver_id"])["points"].sum()
                 .unstack(fill_value=0)
                 .reindex(columns=drivers, fill_value=0)
                 .sort_index())
    running = per_round.cumsum()          #running total: points after round 1, after round 2, ...
    race_names = results.drop_duplicates("round").set_index("round")["race_name"]

    #One row per (round, driver): the "long" shape that Plotly line charts want.
    return [{"round": int(rnd), "race_name": race_names.get(rnd, ""), "driver_id": d,
             "cumulative_points": round(float(running.loc[rnd, d]), 3)}
            for rnd in running.index for d in drivers]


def rescore(conn, season, rules, quirks=True, include_chart=True):
    """Re-score one season under `rules` (a Rules object) and compare with the official result."""
    #Load the season and attach race names (for the chart's hover text).
    results, sprints = scoring.load_season(conn, season)
    races = db.read_table(conn, "SELECT round, race_name FROM races WHERE season = ?", (season,))
    results = results.merge(races, on="round", how="left")

    ranked, excluded = official_table(conn, season)
    new = scoring.score_season(results, rules, sprints, quirks)        #the season under the new rules
    #A driver disqualified from the championship cannot win it under any points system.
    new = new[~new["driver_id"].isin(excluded)].reset_index(drop=True)
    new["position"] = range(1, len(new) + 1)       #renumber positions after removing excluded drivers

    champion_official = ranked["driver_id"].iloc[0]
    champion_new = new["driver_id"].iloc[0]

    #Kendall's tau: official positions of the official top 10 vs their positions in the new table.
    top = ranked.head(TOP_N_TAU)["driver_id"].tolist()
    new_pos = new.set_index("driver_id")["position"]
    #A driver missing from the new table is put just below its last place.
    tau = kendalltau(range(len(top)), [new_pos.get(d, len(new) + 1) for d in top]).statistic

    names = results.drop_duplicates("driver_id").set_index("driver_id")["driver_name"]
    official_rows = [{"position": int(r.position), "driver_id": r.driver_id,
                      "driver_name": names.get(r.driver_id, r.driver_id), "points": float(r.points)}
                     for r in ranked.itertuples()]

    notes = []
    if season < FIRST_EXACT_SEASON:
        notes.append(f"Seasons before {FIRST_EXACT_SEASON} are approximate: dropped scores and shared "
                     "drives are not modelled.")
    if excluded:
        notes.append(f"Excluded from the championship (not ranked): {', '.join(excluded)}.")

    out = {
        "season": season,
        "rules": rules.to_dict(),
        "quirks": quirks,
        "approximate": season < FIRST_EXACT_SEASON,
        "champion_official": champion_official,
        "champion_new": champion_new,
        "champion_changed": champion_new != champion_official,
        "kendall_tau_top10": round(float(tau), 4),
        "standings_new": new.to_dict("records"),
        "standings_official": official_rows,
        "notes": notes,
    }
    if include_chart:
        #New top 5 plus the official champion; dict.fromkeys removes a duplicate but keeps the order.
        drivers = list(dict.fromkeys(new["driver_id"].head(CHART_DRIVERS).tolist() + [champion_official]))
        out["cumulative"] = cumulative_points(results, sprints, rules, quirks, drivers)
    return out


def flips(conn, rules_for_season, quirks=True, seasons=None):
    """Re-score every season; report which champions change.

    rules_for_season: a function season -> Rules (so 'official' and presets both work).
    """
    if seasons is None:
        seasons = [s for (s,) in conn.execute("SELECT season FROM seasons ORDER BY season")]
    rows = []
    for season in seasons:
        r = rescore(conn, season, rules_for_season(season), quirks, include_chart=False)
        #driver_id -> name, from both tables (a new champion may not be in the official one, or vice versa).
        names = {row["driver_id"]: row["driver_name"] for row in r["standings_official"] + r["standings_new"]}
        #Keep only the summary fields; "|" merges two dicts into one.
        rows.append({k: r[k] for k in ("season", "approximate", "champion_official", "champion_new",
                                       "champion_changed", "kendall_tau_top10")}
                    | {"champion_official_name": names.get(r["champion_official"], r["champion_official"]),
                       "champion_new_name": names.get(r["champion_new"], r["champion_new"])})
    return rows
