"""Saved answers for the slow "every season" API routes.

Three API answers re-score all 36 or 77 seasons each time:
  /validate                  (all seasons from 1991)
  /analysis/flips            (every season under one points system)
  /analysis/robustness       (every season, 1,000 random tables each)
On our laptops they take 0.3-0.8 s, but the free hosted API has a tenth of a CPU,
where they took 6-15 s each and the re-scoring page needs five of them.

Two fixes, in this order:
  1. Saved: `make precompute` stores the answers for the settings the dashboard uses
     (every points system, every robustness slider position) in the mc_cache table.
     The database ships with the repo, so even a just-woken API has them.
  2. Remembered: any other answer is kept in memory after it is first computed,
     until the API restarts.
Both are keyed by the parameters and the data_version, so a rebuilt database never
gets an old answer.
"""

import argparse
import hashlib
import json
import sqlite3
import time
from datetime import datetime, timezone

from f1whatif import db, rules, validation
from f1whatif.analyses import rescore, robustness

MEMORY_LIMIT = 200          #answers kept in memory at most (the oldest go first)
RULES_NAMES = ["official"] + list(rules.PRESETS)   #the 6 points systems the dashboard offers


#---------------------------------------------------------------------------
#The three answers, built exactly as the API returns them
#---------------------------------------------------------------------------
def validation_report(conn, seasons=None):
    """Our standings vs the official ones, for the given seasons (default: every season from 1991)."""
    if seasons is None:
        seasons = [s for (s,) in conn.execute("SELECT season FROM seasons WHERE season >= ? ORDER BY season",
                                              (validation.FIRST_EXACT_SEASON,))]
    reports = [validation.compare_season(conn, s) for s in seasons]
    matching = sum(r["match"] for r in reports)          #True counts as 1, so this counts matching seasons
    return {"seasons_checked": len(reports), "seasons_matching": matching,
            "all_match": matching == len(reports), "seasons": reports}


def flips_report(conn, rules_name, quirks):
    """Every season re-scored under one points system, and where the champion changes."""
    #The lambda gives flips() the rules for each season (needed because "official" differs by season).
    rows = rescore.flips(conn, lambda s: rules.get_rules(rules_name, s), quirks)
    changed = [r for r in rows if r["champion_changed"]]
    return {"rules": rules_name, "quirks": quirks, "seasons_checked": len(rows),
            "flips_count": len(changed),
            "flips_count_exact": sum(not r["approximate"] for r in changed),
            "seasons": rows}


def robustness_rows(conn, rules_name, delta, k, seed, quirks):
    """Robustness of every season's title (one row per season)."""
    seasons = [s for (s,) in conn.execute("SELECT season FROM seasons ORDER BY season")]
    return [robustness.season_robustness(conn, s, rules.get_rules(rules_name, s), delta, k, seed, quirks)
            for s in seasons]


#Analysis name -> the function that computes it (used both to precompute and to compute on demand).
REPORTS = {"validate": validation_report, "flips": flips_report, "robustness": robustness_rows}


def defaults():
    """The (analysis, parameters) pairs that `make precompute` saves: what the dashboard asks for."""
    #1 + 6 rules x 2 quirk settings + 11 slider positions = 24 saved answers.
    yield "validate", {}
    for name in RULES_NAMES:
        for quirks in (True, False):
            yield "flips", {"rules_name": name, "quirks": quirks}
    for delta in robustness.CURVE_DELTAS:          #every position of the dashboard's slider
        yield "robustness", {"rules_name": "official", "delta": float(delta), "k": robustness.DEFAULT_K,
                             "seed": robustness.DEFAULT_SEED, "quirks": True}


#---------------------------------------------------------------------------
#Storage
#---------------------------------------------------------------------------
def key(analysis, params):
    """A short, unique name for one (analysis, parameters) pair, e.g. 'flips:3f2a...'.
    sort_keys=True makes the same parameters always give the same text, whatever their order."""
    text = json.dumps(params, sort_keys=True)
    return f"{analysis}:" + hashlib.sha256(text.encode()).hexdigest()[:16]


def data_version(conn):
    """The fingerprint of the data this database was built from (see clean.data_version)."""
    row = conn.execute("SELECT value FROM meta WHERE key = 'data_version'").fetchone()
    return row[0] if row else "unknown"


def load(conn, analysis, params):
    """The saved answer, if it was computed on the current data; else None."""
    #Matching data_version too means an answer saved before the data changed is never returned.
    row = conn.execute("SELECT result_json FROM mc_cache WHERE key = ? AND data_version = ?",
                       (key(analysis, params), data_version(conn))).fetchone()
    return json.loads(row[0]) if row else None


def save(conn, analysis, params, result):
    """Store one answer (as JSON text) in mc_cache; INSERT OR REPLACE overwrites an older copy."""
    conn.execute("INSERT OR REPLACE INTO mc_cache VALUES (?, ?, ?, ?, ?)",
                 (key(analysis, params), data_version(conn), json.dumps(params, sort_keys=True),
                  json.dumps(result), datetime.now(timezone.utc).isoformat(timespec="seconds")))
    conn.commit()


_memory = {}     #answers computed while the API is running: {(analysis, params, data_version): answer}


def answer(conn, analysis, **params):
    """The answer for these parameters: from memory, else saved, else computed now (then remembered).
    Never writes to the database, so running the API never changes the committed f1.sqlite."""
    memory_key = (analysis, json.dumps(params, sort_keys=True), data_version(conn))
    #1) Already computed since the API started?
    if memory_key in _memory:
        return _memory[memory_key]
    #2) Saved in the database by `make precompute`?
    result = load(conn, analysis, params)
    if result is None:
        #3) Compute it now. Round-trip through JSON so a computed answer looks exactly like a saved one.
        result = json.loads(json.dumps(REPORTS[analysis](conn, **params)))
    #Memory is full: forget the oldest answer (dicts keep insertion order, so it is the first key).
    if len(_memory) >= MEMORY_LIMIT:
        _memory.pop(next(iter(_memory)))
    _memory[memory_key] = result
    return result


def precompute(db_file):
    """Save the default answers (run by `make precompute`)."""
    conn = sqlite3.connect(db_file)
    for analysis in REPORTS:
        conn.execute("DELETE FROM mc_cache WHERE key LIKE ?", (f"{analysis}:%",))   #drop stale answers
    #Compute and save each default answer, printing how long each took.
    for analysis, params in defaults():
        start = time.perf_counter()
        save(conn, analysis, params, REPORTS[analysis](conn, **params))
        print(f"{analysis} {params}: {time.perf_counter() - start:.1f} s")
    conn.close()


def main():
    #Command line: `python -m f1whatif.saved` (run by `make data` and `make precompute`).
    argparse.ArgumentParser(description="Save the default answers of the slow API routes into mc_cache.").parse_args()
    precompute(db.db_path())


if __name__ == "__main__":
    main()
