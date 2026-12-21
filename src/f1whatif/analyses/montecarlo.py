"""Analysis 3: the Monte Carlo luck simulator.

Question: if cars had not broken down, who would have won the title?

One simulated season:
  1. Take every "bad luck" result: a driver who did NOT finish (not classified)
     and whose status category is in `luck` (default: mechanical, e.g. "Engine").
     Penalties (Disqualified, Excluded, Underweight) are never re-rolled: they are not luck.
  2. Give that driver a finishing position instead:
       method="bootstrap": a random draw from the positions they actually
                           finished in that season (their real form);
       method="median":    the middle one of those positions.
     If they finished fewer than 3 races, we also use their teammate's finishes
     (3 numbers are too few to describe anyone's form).
  3. Put them into the race result at that position; everyone at or below it
     moves down one place. With several re-rolled drivers in one race they are
     put in one at a time, in random order.
  4. Score the season with the chosen rules.

Repeat N times (default 10,000, seed 42) and count who wins:
    probability(d) = (simulations won by d) / N
    95% CI         = Wilson score interval (see confidence_interval below)
    points lost to bad luck = mean simulated points - actual points
    luck index     = the real champion's probability (low = a lucky title)

Speed: all N simulations are done at once with NumPy arrays of shape
(N, drivers in the race), one race at a time. One season at N = 10,000
takes well under a second.

Seasons from 1991 on only: before that, our scoring is approximate, and
"bad luck" was so common in older seasons that re-rolling it would dominate.

Default results are precomputed into the mc_cache table (`make precompute`).
"""

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone

import numpy as np

from f1whatif import db, scoring
from f1whatif.rules import Rules, get_rules
from f1whatif.analyses.rescore import official_table
from f1whatif.validation import FIRST_EXACT_SEASON

DEFAULT_N = 10_000              #simulated seasons per run
DEFAULT_SEED = 42               #fixed seed: the same run gives the same answer every time
DEFAULT_LUCK = ("mechanical",)  #by default only mechanical failures count as bad luck
DEFAULT_METHOD = "bootstrap"
METHODS = ("bootstrap", "median")
MIN_OWN_FINISHES = 3            #fewer than this -> also use the teammate's finishes
HISTOGRAM_BINS = 30            #about this many bars per histogram
CONVERGENCE_NS = [100, 200, 500, 1000, 2000, 5000, 10_000]   #points on the "enough simulations?" chart
CONVERGENCE_DRIVERS = 3
Z95 = 1.96                      #z-value for a 95% confidence interval


class OutOfScope(ValueError):
    """The request is valid but outside what this analysis covers (the API turns it into a 400)."""


#---------------------------------------------------------------------------
#Step 1: find the bad-luck results and what each driver could have finished
#---------------------------------------------------------------------------
def finish_pool(results, driver, constructor, rnd):
    """Positions this driver could be given: their classified finishes this season,
    plus their teammate's in race `rnd` if they have fewer than MIN_OWN_FINISHES."""
    classified = results[results["classified"] == 1]
    #The places this driver really finished in this season, e.g. [3, 1, 5, 2].
    own = classified.loc[classified["driver_id"] == driver, "finish_pos"].astype(int).tolist()
    if len(own) >= MIN_OWN_FINISHES:
        return own, False
    #Too few: find the teammate(s) = same team in the same race, and add their finishes.
    in_race = results[(results["round"] == rnd) & (results["constructor_id"] == constructor)]
    teammates = set(in_race["driver_id"]) - {driver}
    mates = classified.loc[classified["driver_id"].isin(teammates), "finish_pos"].astype(int).tolist()
    return own + mates, True


#Penalties are never bad luck, whatever `luck` says: these statuses are in the category "other",
#so ticking "other" used to re-roll them (e.g. Russell's disqualification, Belgium 2024).
#61 results from 1991 on. "Underweight" = the car failed the weight check and was
#disqualified.
PENALTIES = {"Disqualified", "Excluded", "Underweight"}


def rerolls_for(results, luck):
    """The bad-luck results: one dict per result with the pool of positions to draw from."""
    #Not classified, AND a chosen bad-luck category, AND not a penalty.
    bad = results[(results["classified"] == 0) & results["status_category"].isin(luck)
                  & ~results["status"].isin(PENALTIES)]
    out = []
    for row in bad.itertuples():
        pool, used_teammate = finish_pool(results, row.driver_id, row.constructor_id, row.round)
        out.append({"round": row.round, "driver_id": row.driver_id, "status": row.status,
                    "pool": pool, "used_teammate": used_teammate})
    return out


#---------------------------------------------------------------------------
#Step 2-4: simulate N seasons at once
#---------------------------------------------------------------------------
class Simulation:
    """N simulated versions of one season under one set of rules."""

    def __init__(self, conn, season, rules, luck=DEFAULT_LUCK, method=DEFAULT_METHOD):
        if rules.best_n is not None:
            raise OutOfScope("The luck simulator does not support dropped scores (best_n).")
        if method not in METHODS:
            raise OutOfScope(f"method must be one of {METHODS}")
        #Everything below is prepared once; run() then reuses it for all N simulations.
        self.season, self.rules, self.luck, self.method = season, rules, tuple(luck), method
        self.results, self.sprints = scoring.load_season(conn, season)
        _, self.excluded = official_table(conn, season)

        #Drivers in countback order of the real season (used only to break exact ties at the end).
        order = scoring.score_season(self.results, Rules("zero", [0.0]), None)
        self.drivers = order["driver_id"].tolist()
        self.index = {d: i for i, d in enumerate(self.drivers)}     #driver_id -> column in the arrays
        self.names = self.results.drop_duplicates("driver_id").set_index("driver_id")["driver_name"].to_dict()

        all_rerolls = rerolls_for(self.results, self.luck)
        self.rerolls = [r for r in all_rerolls if r["pool"]]      #nobody to draw from -> stays a DNF
        self.skipped = [r for r in all_rerolls if not r["pool"]]

        #Points that the simulation does not change: sprints, and a fastest-lap bonus that
        #does not depend on the finishing place (1950s rules: fastest_lap_top is None).
        fixed_bonus = rules.fastest_lap_bonus if rules.fastest_lap_top is None else 0
        fixed = Rules("extras", [0.0], rules.sprint_points, fixed_bonus, None)
        extras = scoring.score_season(self.results, fixed, self.sprints).set_index("driver_id")["points"]
        self.extras = np.array([extras.get(d, 0.0) for d in self.drivers])
        #Each driver's points with no re-rolls (the real totals when rules are the real ones).
        self.actual = scoring.score_season(self.results, rules, self.sprints).set_index("driver_id")["points"]

    def run(self, n=DEFAULT_N, seed=DEFAULT_SEED):
        """Simulate n seasons. Returns (points: n x drivers, champion index per simulation)."""
        rng = np.random.default_rng(seed)
        n_drivers = len(self.drivers)
        table = np.asarray(self.rules.points, dtype=float)
        #points[s, d] = driver d's total in simulation s; every simulation starts with the fixed extras.
        points = np.tile(self.extras, (n, 1))
        rows = np.arange(n)             #0, 1, ..., n-1: used to pick one value per simulation

        #Pair each race with its re-rolled results.
        races = []
        for rnd, race in self.results.groupby("round", sort=True):
            race_rerolls = [r for r in self.rerolls if r["round"] == rnd]
            races.append((race, race_rerolls))
        #The most drivers that can be placed in any race (classified finishers + re-rolled drivers).
        max_entries = max(int(race["classified"].sum()) + len(rr) for race, rr in races)
        #counts[s, d, p] = how many times driver d finished in place p+1 in simulation s (for countback)
        counts = np.zeros((n, n_drivers, max_entries), dtype=np.int16)

        for race, race_rerolls in races:
            finishers = race[race["classified"] == 1].sort_values("finish_pos")
            #The race's "entries": real finishers in order, then the re-rolled drivers.
            entry_drivers = finishers["driver_id"].tolist() + [r["driver_id"] for r in race_rerolls]
            m, k = len(finishers), len(race_rerolls)

            #pos[s, e] = place of entry e in simulation s (0 = not placed yet).
            pos = np.zeros((n, m + k), dtype=np.int16)
            pos[:, :m] = np.arange(1, m + 1)        #real finishers start in their real places
            if k:
                #draws[s, j] = the place re-rolled driver j gets in simulation s.
                draws = np.empty((n, k), dtype=np.int16)
                for j, r in enumerate(race_rerolls):
                    pool = np.asarray(r["pool"])
                    if self.method == "bootstrap":
                        draws[:, j] = rng.choice(pool, size=n)    #n random picks, with replacement
                    else:
                        draws[:, j] = np.sort(pool)[(len(pool) - 1) // 2]   #the median (lower middle)
                order = np.argsort(rng.random((n, k)), axis=1)              #random insertion order
                #Insert-and-shift, one re-rolled driver at a time (in every simulation at once).
                for step in range(k):
                    j = order[:, step]                        #which re-rolled driver goes in now
                    place = np.minimum(draws[rows, j], m + step + 1)          #can't be placed beyond last
                    pos[pos >= place[:, None]] += 1                           #everyone at/below moves down
                    pos[rows, m + j] = place                                  #then take that place

            #Score this race in every simulation at once.
            multiplier = float(race["multiplier"].iloc[0])
            #padded[p] = points for place p: a 0 in front (for "not placed") and 0s after the table.
            padded = np.concatenate([[0.0], table, np.zeros(max(0, m + k - len(table)))])
            race_points = padded[pos] * multiplier                            #pos 0 -> 0 points
            race_points += self.fastest_lap_bonus(race, entry_drivers, pos)
            #Add each entry's race points to their season total, and count the place for countback.
            for e, driver in enumerate(entry_drivers):
                d = self.index[driver]
                points[:, d] += race_points[:, e]
                counts[rows, d, pos[:, e] - 1] += 1

        return points, self.champions(points, counts)

    def fastest_lap_bonus(self, race, entry_drivers, pos):
        """Bonus points per entry. The real fastest-lap holder keeps it if their new place is in the top N."""
        bonus = np.zeros(pos.shape)
        if not self.rules.fastest_lap_bonus or self.rules.fastest_lap_top is None:
            return bonus                     #no bonus, or a fixed one already counted in self.extras
        holder = race.loc[race["fastest_lap_rank"] == 1, "driver_id"]
        if holder.empty or holder.iloc[0] not in entry_drivers:
            return bonus                     #not recorded, or the holder did not finish (no bonus)
        e = entry_drivers.index(holder.iloc[0])
        #Bonus only in the simulations where their (possibly shifted) place is still in the top N.
        bonus[:, e] = (pos[:, e] <= self.rules.fastest_lap_top) * self.rules.fastest_lap_bonus
        return bonus

    def champions(self, points, counts):
        """Index of the champion in each simulation: most points, ties broken by countback."""
        #An excluded driver (Schumacher 1997) gets minus infinity, so can never be champion.
        eligible = np.array([d not in self.excluded for d in self.drivers])
        pts = np.where(eligible, points, -np.inf)
        best = pts.max(axis=1, keepdims=True)            #the top score in each simulation
        tied = np.isclose(pts, best)                     #True for every driver on that top score
        #Usually one driver has the most points. When several do, compare their wins,
        #then 2nds, ... (countback); still tied -> the real season's countback order.
        champ = np.argmax(tied, axis=1)                  #first driver on the top score
        #Only the simulations with a tie need the slower countback check.
        for s in np.flatnonzero(tied.sum(axis=1) > 1):
            candidates = np.flatnonzero(tied[s])
            #Python compares tuples item by item: wins first, then 2nds, ...; -d prefers the earlier driver.
            champ[s] = max(candidates, key=lambda d: (tuple(counts[s, d]), -d))
        return champ


#---------------------------------------------------------------------------
#Summaries
#---------------------------------------------------------------------------
def confidence_interval(p, n):
    """95% Wilson score interval for a share p out of n simulations.

    We used p +/- 1.96 * sqrt(p (1 - p) / n) before. That interval collapses to [0, 0] or [1, 1]
    when a driver wins none or all of the simulations, as if there were no uncertainty at all.
    Wilson's interval stays inside [0, 1] and is never zero-width:
    with 0 wins out of 10,000 it is [0, 0.00038]. It only measures the uncertainty from running a
    finite number of simulations, not whether the simulation model itself is right.
    """
    z2 = Z95 ** 2
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z95 * np.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return float(max(0.0, centre - half)), float(min(1.0, centre + half))


def check_season(conn, season):
    """Refuse seasons before 1991 (the API turns OutOfScope into HTTP 400)."""
    if season < FIRST_EXACT_SEASON:
        raise OutOfScope(f"The luck simulator covers {FIRST_EXACT_SEASON} onwards: before that our "
                         f"scoring is approximate and mechanical failures were far more common.")


def simulate(conn, season, rules_name="official", luck=DEFAULT_LUCK, method=DEFAULT_METHOD,
             n=DEFAULT_N, seed=DEFAULT_SEED):
    """Run the luck simulator for one season. Returns a JSON-ready dict."""
    check_season(conn, season)
    rules = get_rules(rules_name, season)
    sim = Simulation(conn, season, rules, luck, method)
    points, champs = sim.run(n, seed)

    wins = np.bincount(champs, minlength=len(sim.drivers))        #simulations won by each driver
    ranked, _ = official_table(conn, season)
    champion_official = ranked.iloc[0]["driver_id"]

    #One summary row per driver: title chance with its interval, and points gained or lost.
    drivers = []
    for i, d in enumerate(sim.drivers):
        if d in sim.excluded:
            continue
        p = float(wins[i]) / n
        low, high = confidence_interval(p, n)
        mean = float(points[:, i].mean())
        actual = float(sim.actual.get(d, 0.0))
        drivers.append({
            "driver_id": d, "driver_name": sim.names[d],
            "probability": round(p, 4), "ci_low": round(low, 4), "ci_high": round(high, 4),
            "actual_points": round(actual, 2), "mean_points": round(mean, 2),
            "points_lost_to_bad_luck": round(mean - actual, 2),
            "rerolled_results": sum(r["driver_id"] == d for r in sim.rerolls),
        })
    drivers.sort(key=lambda r: (-r["probability"], -r["mean_points"]))    #most likely champion first

    return {
        "season": season, "rules": rules_name, "luck": list(luck), "method": method, "n": n, "seed": seed,
        "champion_official": champion_official,
        "champion_official_name": sim.names.get(champion_official, champion_official),
        #Luck index = the real champion's title chance (0 if they never won a simulation).
        "luck_index": next((r["probability"] for r in drivers if r["driver_id"] == champion_official), 0.0),
        "rerolled_results": len(sim.rerolls),
        "rerolled_with_teammate": sum(r["used_teammate"] for r in sim.rerolls),
        "not_rerolled": len(sim.skipped),
        "rerolls": [{"round": r["round"], "driver_id": r["driver_id"], "status": r["status"]}
                    for r in sim.rerolls],
        "drivers": drivers,
        "histogram": histogram(sim, points, [r["driver_id"] for r in drivers[:2]]),   #top 2 drivers only
    }


def histogram(sim, points, driver_ids):
    """Final-points histogram for the given drivers, on shared bins (for overlaid bars)."""
    cols = [sim.index[d] for d in driver_ids]
    values = points[:, cols]
    #Points are whole numbers (or halves), so bins are a whole number of points wide:
    #1 point, or wider if needed to keep about HISTOGRAM_BINS bars.
    low, high = np.floor(values.min()), np.ceil(values.max())
    width = max(1.0, np.ceil((high - low + 1) / HISTOGRAM_BINS))
    edges = np.arange(low, high + width + 1, width)       #bar boundaries, shared by both drivers
    return {
        "bin_edges": [round(float(x), 2) for x in edges],
        "counts": {d: np.histogram(values[:, j], bins=edges)[0].tolist() for j, d in enumerate(driver_ids)},
        "actual_points": {d: round(float(sim.actual.get(d, 0.0)), 2) for d in driver_ids},
    }


def convergence(conn, season, seed=DEFAULT_SEED, rules_name="official", luck=DEFAULT_LUCK,
                method=DEFAULT_METHOD, ns=CONVERGENCE_NS):
    """Estimated title probability after the first n simulations, for growing n (one run of max(ns)).
    Shown for the (up to 3) drivers who win most often."""
    check_season(conn, season)
    sim = Simulation(conn, season, get_rules(rules_name, season), luck, method)
    _, champs = sim.run(max(ns), seed)
    wins = np.bincount(champs, minlength=len(sim.drivers))
    #The (up to 3) drivers who won most often; drivers who never won are left out.
    top = [i for i in np.argsort(-wins, kind="stable")[:CONVERGENCE_DRIVERS] if wins[i] > 0]
    return {
        "season": season, "seed": seed, "ns": list(ns),
        "drivers": [{
            "driver_id": sim.drivers[i], "driver_name": sim.names[sim.drivers[i]],
            #champs[:n] = the first n simulations of the same run, so each estimate builds on the last.
            "estimates": [round(float(np.mean(champs[:n] == i)), 4) for n in ns],
        } for i in top],
    }


#---------------------------------------------------------------------------
#Cache: results for the default settings are computed once and stored in mc_cache
#---------------------------------------------------------------------------
def current_data_version(conn):
    """The fingerprint of the data this database was built from."""
    row = conn.execute("SELECT value FROM meta WHERE key = 'data_version'").fetchone()
    return row[0] if row else "unknown"


def cache_key(params):
    """A short unique name for one set of parameters (same idea as saved.key)."""
    text = json.dumps(params, sort_keys=True)
    return "montecarlo:" + hashlib.sha256(text.encode()).hexdigest()[:16]


def params_for(season, rules_name, luck, method, n, seed):
    """The parameters as a dict; luck is sorted so [collision, mechanical] = [mechanical, collision]."""
    return {"season": season, "rules": rules_name, "luck": sorted(luck), "method": method, "n": n, "seed": seed}


def cached(conn, params):
    """The saved result for these parameters, if it was computed on the current data; else None."""
    row = conn.execute("SELECT result_json FROM mc_cache WHERE key = ? AND data_version = ?",
                       (cache_key(params), current_data_version(conn))).fetchone()
    return json.loads(row[0]) if row else None


def save(conn, params, result):
    """Store one result in mc_cache (only `make precompute` calls this)."""
    conn.execute("INSERT OR REPLACE INTO mc_cache VALUES (?, ?, ?, ?, ?)",
                 (cache_key(params), current_data_version(conn), json.dumps(params, sort_keys=True),
                  json.dumps(result), datetime.now(timezone.utc).isoformat(timespec="seconds")))
    conn.commit()


def simulate_cached(conn, season, rules_name="official", luck=DEFAULT_LUCK, method=DEFAULT_METHOD,
                    n=DEFAULT_N, seed=DEFAULT_SEED):
    """simulate(), but read from mc_cache when this exact request was precomputed. Never writes."""
    check_season(conn, season)
    params = params_for(season, rules_name, luck, method, n, seed)
    result = cached(conn, params)
    if result is not None:
        return result | {"from_cache": True}     #the dashboard says "Saved result" or "Computed live"
    return simulate(conn, season, rules_name, luck, method, n, seed) | {"from_cache": False}


def precompute(db_file, seasons=None):
    """Store the default-settings result for every season from 1991 on (run by `make precompute`)."""
    conn = sqlite3.connect(db_file)
    if seasons is None:
        seasons = [s for (s,) in conn.execute("SELECT season FROM seasons WHERE season >= ? ORDER BY season",
                                              (FIRST_EXACT_SEASON,))]
    conn.execute("DELETE FROM mc_cache WHERE key LIKE 'montecarlo:%'")      #drop stale results
    for season in seasons:
        result = simulate(conn, season)
        save(conn, params_for(season, "official", DEFAULT_LUCK, DEFAULT_METHOD, DEFAULT_N, DEFAULT_SEED), result)
        print(f"{season}: luck index {result['luck_index']:.3f} "
              f"({result['champion_official_name']}), {result['rerolled_results']} re-rolled results")
    conn.close()


def main():
    #Command line: `python -m f1whatif.analyses.montecarlo` (optionally --season 2008 --season 2021).
    parser = argparse.ArgumentParser(description="Precompute default Monte Carlo results into mc_cache.")
    parser.add_argument("--season", type=int, action="append", help="only these seasons (repeatable)")
    args = parser.parse_args()
    precompute(db.db_path(), args.season)


if __name__ == "__main__":
    main()
