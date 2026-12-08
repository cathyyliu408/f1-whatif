"""score_season(): turn one season's race results into a championship table.

All three analyses (re-scoring, robustness, Monte Carlo) call this one
function, so the scoring logic is written and tested once.

    points(driver) = sum over races of  m_race * table[finish position]
                   + fastest-lap bonus (if the rules have one)
                   + sprint points     (if the rules have them)

m_race is the race's quirk multiplier (1, or 0.5 / 2.0 for half- and
double-points races, from the race_flags table).

Ties are broken by countback, as in F1: most wins, then most 2nd places,
then most 3rds, and so on. If still tied, the driver who achieved their best
result earlier in the season ranks higher.
"""

from collections import defaultdict
from fractions import Fraction

import numpy as np
import pandas as pd

from f1whatif import db


#---------------------------------------------------------------------------
#Loading one season from the database
#---------------------------------------------------------------------------
def load_season(conn, season):
    """Return (results, sprints) for one season, ready for score_season().

    results gets a `multiplier` column (1.0 unless the race is in race_flags).
    """
    #LEFT JOIN keeps every result; races not in race_flags get no match, so COALESCE turns
    #their empty multiplier into 1.0 (a normal race).
    results = db.read_table(conn, """
        SELECT r.*, COALESCE(f.multiplier, 1.0) AS multiplier
        FROM results r
        LEFT JOIN race_flags f ON f.season = r.season AND f.round = r.round
        WHERE r.season = ?
        ORDER BY r.round, r.finish_pos
    """, (season,))
    sprints = db.read_table(conn, "SELECT * FROM sprint_results WHERE season = ?", (season,))
    return results, sprints


#---------------------------------------------------------------------------
#Scoring
#---------------------------------------------------------------------------
def table_points(finish_pos, classified, table):
    """Points for each row: table[pos - 1] for classified finishers inside the table, else 0.

    Works on whole columns at once (NumPy), which matters later when the
    Monte Carlo scores thousands of simulated seasons.
    """
    table = np.asarray(table, dtype=float)
    #Empty positions (not classified) become 0 so every row has a whole number.
    pos = np.nan_to_num(np.asarray(finish_pos, dtype=float), nan=0).astype(int)
    #True for rows that score: classified and finished inside the points table.
    scores = (np.asarray(classified) == 1) & (pos >= 1) & (pos <= len(table))
    out = np.zeros(len(pos))
    #Look up all scoring rows at once: P1 -> table[0], P2 -> table[1], ...
    out[scores] = table[pos[scores] - 1]
    return out


def race_scores(results, rules, quirks=True):
    """Points each result row earns in its race (Grand Prix only, no sprints)."""
    #quirks=False treats every race as a normal race (multiplier 1).
    multiplier = results["multiplier"].to_numpy() if quirks and "multiplier" in results else 1.0
    points = table_points(results["finish_pos"], results["classified"], rules.points) * multiplier

    if rules.fastest_lap_bonus:
        fastest = results["fastest_lap_rank"].fillna(0).to_numpy() == 1     #True for the fastest lap
        if rules.fastest_lap_top is not None:
            #e.g. 2019-2024: the bonus only counts if the driver finished in the top 10
            in_top = table_points(results["finish_pos"], results["classified"],
                                  [1] * rules.fastest_lap_top) == 1
            fastest &= in_top
        points = points + fastest * rules.fastest_lap_bonus      #True counts as 1, False as 0
    return points


def score_season(results, rules, sprints=None, quirks=True):
    """Championship standings for one season under `rules`.

    results: rows from the results table (+ a `multiplier` column; see load_season)
    rules:   a Rules object
    sprints: rows from sprint_results (ignored if the rules have no sprint points)
    quirks:  apply half/double-points multipliers (True) or treat every race the same (False)

    Returns a DataFrame sorted by position:
        position, driver_id, driver_name, points, wins
    """
    #1) Points for every result row.
    scored = results[["driver_id", "finish_pos", "classified"]].copy()
    scored["points"] = race_scores(results, rules, quirks)

    #Dropped scores: keep only each driver's best N race scores. Sort every row best first,
    #number each driver's rows 0, 1, 2, ... (cumcount), and set rows numbered N or more to 0.
    if rules.best_n is not None:
        scored = (scored.sort_values("points", ascending=False)
                  .assign(rank=lambda d: d.groupby("driver_id").cumcount())
                  .pipe(lambda d: d.assign(points=np.where(d["rank"] < rules.best_n, d["points"], 0.0))))

    #2) Season totals per driver: as decimals (for display) and as exact fractions (for ranking).
    totals = scored.groupby("driver_id")["points"].sum()
    exact = exact_totals(scored["driver_id"], scored["points"])

    #3) Add sprint points, if these rules award any.
    if rules.sprint_points and sprints is not None and len(sprints):
        sprint_points = table_points(sprints["finish_pos"], sprints["classified"], rules.sprint_points)
        sprint = pd.Series(sprint_points, index=sprints["driver_id"]).groupby(level=0).sum()
        totals = totals.add(sprint, fill_value=0)    #fill_value=0: a driver with no sprints keeps their total
        exact = exact_totals(sprints["driver_id"], sprint_points, exact)

    standings = totals.rename("points").reset_index()
    #Rank on EXACT totals (fractions), never on rounded or floating-point ones. An outside review showed
    #two ways floats go wrong: rounding made 0.0000385 and 0.000038 equal, and with tiny extra points
    #(136.000000385 vs 136.000000380) any rounding tolerance still created a false tie, so countback
    #picked the wrong champion. With fractions, a tie means the totals are truly equal.
    #points_exact = rank of the exact total (0 = lowest), so pandas can sort it like a number.
    levels = {value: i for i, value in enumerate(sorted(set(exact.values())))}
    standings["points_exact"] = standings["driver_id"].map(lambda d: levels[exact[d]])
    #driver_id -> full name, for display.
    names = results.drop_duplicates("driver_id").set_index("driver_id")["driver_name"]
    standings["driver_name"] = standings["driver_id"].map(names)

    #Countback: how many times each driver finished 1st, 2nd, 3rd, ... (Grand Prix only).
    finishes = results[results["classified"] == 1]
    #crosstab = a table with one row per driver, one column per position, and counts inside.
    counts = pd.crosstab(finishes["driver_id"], finishes["finish_pos"].astype(int))
    counts = counts.reindex(standings["driver_id"], fill_value=0)
    standings["wins"] = counts.get(1, pd.Series(0, index=counts.index)).to_numpy()

    #Last tie-break, for drivers identical on countback: whoever achieved their best
    #result earlier in the season ranks higher (matches the official 1991 and 1994 tables).
    best = finishes.groupby("driver_id")["finish_pos"].transform("min")
    first_best_round = finishes[finishes["finish_pos"] == best].groupby("driver_id")["round"].min()
    #999 = never classified: sorts after everyone else.
    standings["first_best_round"] = standings["driver_id"].map(first_best_round).fillna(999).to_numpy()

    #Sort by points, then by number of 1sts, 2nds, 3rds, ... (all descending),
    #then by the round of the best result (ascending: earlier is better).
    count_cols = [f"p{c}" for c in counts.columns]
    standings = pd.concat([standings.reset_index(drop=True),
                           counts.add_prefix("p").reset_index(drop=True)], axis=1)
    standings = standings.sort_values(["points_exact"] + count_cols + ["first_best_round"],
                                      ascending=[False] * (1 + len(count_cols)) + [True],
                                      kind="stable").reset_index(drop=True)   #stable = keep order on full ties
    standings["position"] = np.arange(1, len(standings) + 1)
    standings["points"] = standings["points"].round(3)          #for display only
    return standings[["position", "driver_id", "driver_name", "points", "wins"]]


def exact_totals(driver_ids, points, totals=None):
    """Add up points per driver exactly, as fractions.

    Fraction(repr(x)) is the number as written: 0.1 becomes exactly 1/10, so 0.1 + 0.2 == 0.3 here,
    which is not true for floats. Real points (1, 0.5, 25 ...) are exact either way; this matters only
    for custom tables with decimals or very small values.
    """
    totals = defaultdict(Fraction) if totals is None else totals
    for driver, value in zip(driver_ids, points):
        totals[driver] += Fraction(repr(float(value)))    #defaultdict starts each new driver at 0
    return totals


def champion(standings):
    """driver_id of the driver in 1st place."""
    return standings.iloc[0]["driver_id"]
