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

MEMORY_LIMIT = 200          # answers kept in memory at most (the oldest go first)
RULES_NAMES = ["official"] + list(rules.PRESETS)


# ---------------------------------------------------------------------------
# The three answers, built exactly as the API returns them
# ---------------------------------------------------------------------------
def validation_report(conn, seasons=None):
    """Our standings vs the official ones, for the given seasons (default: every season from 1991)."""
    if seasons is None:
        seasons = [s for (s,) in conn.execute("SELECT season FROM seasons WHERE season >= ? ORDER BY season",
                                              (validation.FIRST_EXACT_SEASON,))]
    reports = [validation.compare_season(conn, s) for s in seasons]
    matching = sum(r["match"] for r in reports)
    return {"seasons_checked": len(reports), "seasons_matching": matching,
            "all_match": matching == len(reports), "seasons": reports}


def flips_report(conn, rules_name, quirks):
    """Every season re-scored under one points system, and where the champion changes."""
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


REPORTS = {"validate": validation_report, "flips": flips_report, "robustness": robustness_rows}


def defaults():
    """The (analysis, parameters) pairs that `make precompute` saves: what the dashboard asks for."""
    yield "validate", {}
    for name in RULES_NAMES:
        for quirks in (True, False):
            yield "flips", {"rules_name": name, "quirks": quirks}
    for delta in robustness.CURVE_DELTAS:          # every position of the dashboard's slider
        yield "robustness", {"rules_name": "official", "delta": float(delta), "k": robustness.DEFAULT_K,
                             "seed": robustness.DEFAULT_SEED, "quirks": True}


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def key(analysis, params):
    text = json.dumps(params, sort_keys=True)
    return f"{analysis}:" + hashlib.sha256(text.encode()).hexdigest()[:16]


def data_version(conn):
    row = conn.execute("SELECT value FROM meta WHERE key = 'data_version'").fetchone()
    return row[0] if row else "unknown"


def load(conn, analysis, params):
    """The saved answer, if it was computed on the current data; else None."""
    row = conn.execute("SELECT result_json FROM mc_cache WHERE key = ? AND data_version = ?",
                       (key(analysis, params), data_version(conn))).fetchone()
    return json.loads(row[0]) if row else None


def save(conn, analysis, params, result):
    conn.execute("INSERT OR REPLACE INTO mc_cache VALUES (?, ?, ?, ?, ?)",
                 (key(analysis, params), data_version(conn), json.dumps(params, sort_keys=True),
                  json.dumps(result), datetime.now(timezone.utc).isoformat(timespec="seconds")))
    conn.commit()


_memory = {}


def answer(conn, analysis, **params):
    """The answer for these parameters: from memory, else saved, else computed now (then remembered).
    Never writes to the database, so running the API never changes the committed f1.sqlite."""
    memory_key = (analysis, json.dumps(params, sort_keys=True), data_version(conn))
    if memory_key in _memory:
        return _memory[memory_key]
    result = load(conn, analysis, params)
    if result is None:
        # Round-trip through JSON so a computed answer looks exactly like a saved one.
        result = json.loads(json.dumps(REPORTS[analysis](conn, **params)))
    if len(_memory) >= MEMORY_LIMIT:
        _memory.pop(next(iter(_memory)))
    _memory[memory_key] = result
    return result


def precompute(db_file):
    """Save the default answers (run by `make precompute`)."""
    conn = sqlite3.connect(db_file)
    for analysis in REPORTS:
        conn.execute("DELETE FROM mc_cache WHERE key LIKE ?", (f"{analysis}:%",))   # drop stale answers
    for analysis, params in defaults():
        start = time.perf_counter()
        save(conn, analysis, params, REPORTS[analysis](conn, **params))
        print(f"{analysis} {params}: {time.perf_counter() - start:.1f} s")
    conn.close()


def main():
    argparse.ArgumentParser(description="Save the default answers of the slow API routes into mc_cache.").parse_args()
    precompute(db.db_path())


if __name__ == "__main__":
    main()
