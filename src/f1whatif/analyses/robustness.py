"""Analysis 2: title robustness (a sensitivity analysis).

Question: was a title safe, or would a small change to the points table have flipped it?

Method:
  1. Start from a points table, e.g. 25, 18, 15, ... (the season's real one by default).
  2. Make K random "nearby" tables: multiply each position's points by (1 + e),
     with e drawn from Uniform(-delta, +delta). Then sort each table from high to
     low, so a higher place is never worth less than a lower one.
  3. Re-score the season with every table.
     robustness = share of the K tables in which the reference champion still wins.

delta = 0 means no change at all, so robustness must be 100% (a built-in check).

Speed: scoring K tables one by one with score_season() would take seconds per
season. Instead we count, for every driver, how many times they finished in each
position (weighted by the half/double-points multiplier). Then the points of
every driver under every table come from ONE matrix multiplication:
    points (drivers x K) = finishes (drivers x positions) @ tables (positions x K)
"""

import numpy as np

from f1whatif import scoring
from f1whatif.rules import Rules
from f1whatif.analyses.rescore import official_table
from f1whatif.validation import FIRST_EXACT_SEASON

DEFAULT_DELTA = 0.2          #each position's points move by up to ±20%
DEFAULT_K = 1000             #number of random tables per season
DEFAULT_SEED = 42            #fixed seed: the same "random" tables every time, so results are repeatable
CURVE_DELTAS = [round(0.05 * i, 2) for i in range(11)]   #0, 0.05, ..., 0.5


def perturbed_tables(points, delta, k, rng):
    """K random points tables near `points`, each sorted high to low. Shape (k, len(points))."""
    base = np.asarray(points, dtype=float)
    #One random number per position per table, e.g. +0.13 = this position is worth 13% more.
    noise = rng.uniform(-delta, delta, size=(k, len(base)))
    tables = base * (1 + noise)        #NumPy applies the base table to every one of the k rows
    return -np.sort(-tables, axis=1)   #sort each row in descending order


class SeasonMatrix:
    """Everything about one season needed to score it quickly under many tables."""

    def __init__(self, conn, season, rules, quirks=True):
        results, sprints = scoring.load_season(conn, season)
        _, excluded = official_table(conn, season)      #e.g. Schumacher 1997 can never be champion
        self.season = season
        self.rules = rules

        #Countback order (wins, then 2nds, ...): used only to break exact ties.
        #score_season with every table entry = 0 gives every driver 0 points,
        #so its order is exactly the countback order.
        zero = Rules("zero", [0.0])
        order = scoring.score_season(results, zero, None, quirks)
        order = order[~order["driver_id"].isin(excluded)]
        self.drivers = order["driver_id"].tolist()
        self.names = results.drop_duplicates("driver_id").set_index("driver_id")["driver_name"].to_dict()
        index = {d: i for i, d in enumerate(self.drivers)}      #driver_id -> row number in the matrices

        #finishes[d, p] = (weighted) number of times driver d finished in position p+1.
        n_pos = len(rules.points)
        self.finishes = np.zeros((len(self.drivers), n_pos))
        #A double-points win counts as 2 wins' worth of points, a half-points one as 0.5.
        mult = results["multiplier"].to_numpy() if quirks else np.ones(len(results))
        for driver, pos, classified, m in zip(results["driver_id"], results["finish_pos"],
                                              results["classified"], mult):
            if classified == 1 and driver in index and 1 <= pos <= n_pos:
                self.finishes[index[driver], int(pos) - 1] += m

        #Points that do not depend on the race table: sprints and the fastest-lap bonus.
        #Scoring with a race table of all zeros leaves exactly these extras.
        no_race_points = Rules("extras", [0.0], rules.sprint_points,
                                       rules.fastest_lap_bonus, rules.fastest_lap_top)
        extras = scoring.score_season(results, no_race_points, sprints, quirks).set_index("driver_id")["points"]
        self.extras = np.array([extras.get(d, 0.0) for d in self.drivers])

    def champions(self, tables):
        """Index of the champion under each table. tables: shape (k, positions)."""
        #"@" is matrix multiplication: every driver's points under every table, in one step.
        #extras[:, None] turns the extras into a column so they are added to every table's points.
        points = self.finishes @ tables.T + self.extras[:, None]          #(drivers, k)
        #Ties: a tiny bonus by countback order (earlier in self.drivers = better).
        tiebreak = -np.arange(len(self.drivers))[:, None] * 1e-9
        #argmax down each column = the row (driver) with the most points under that table.
        return np.argmax(points + tiebreak, axis=0)

    def reference_champion(self):
        """The champion under the unchanged table (the title we are testing)."""
        return self.drivers[self.champions(np.asarray([self.rules.points]))[0]]


def season_robustness(conn, season, rules, delta=DEFAULT_DELTA, k=DEFAULT_K, seed=DEFAULT_SEED, quirks=True):
    """Robustness of one season's title at one delta, plus who wins the other tables."""
    sm = SeasonMatrix(conn, season, rules, quirks)
    rng = np.random.default_rng(seed)            #NumPy's random number generator, started from the seed
    winners = sm.champions(perturbed_tables(rules.points, delta, k, rng))     #k champion indexes
    reference = sm.reference_champion()
    counts = np.bincount(winners, minlength=len(sm.drivers))     #how many tables each driver won
    #float(): NumPy numbers -> plain Python numbers, so the API can turn them into JSON.
    share = {sm.drivers[i]: round(float(c) / k, 4) for i, c in enumerate(counts) if c > 0}
    return {
        "season": season,
        "approximate": season < FIRST_EXACT_SEASON,
        "champion_reference": reference,
        "champion_name": sm.names.get(reference, reference),
        "robustness": share.get(reference, 0.0),
        "title_share": dict(sorted(share.items(), key=lambda kv: -kv[1])),   #biggest share first
        "driver_names": {d: sm.names.get(d, d) for d in share},     #so the dashboard can show names
    }


def robustness_curve(conn, season, rules, k=DEFAULT_K, seed=DEFAULT_SEED, quirks=True, deltas=CURVE_DELTAS):
    """Robustness of one season for delta = 0, 0.05, ..., 0.5 (for the line chart)."""
    sm = SeasonMatrix(conn, season, rules, quirks)
    reference = sm.drivers.index(sm.reference_champion())
    curve = []
    for delta in deltas:
        rng = np.random.default_rng(seed)       #same seed at every delta: a smooth, comparable curve
        winners = sm.champions(perturbed_tables(rules.points, delta, k, rng))
        #mean of True/False = the share of tables the reference champion won.
        curve.append({"delta": delta, "robustness": round(float(np.mean(winners == reference)), 4)})
    return curve
