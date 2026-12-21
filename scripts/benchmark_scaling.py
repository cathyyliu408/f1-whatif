"""Scalability benchmark: what happens to our pipeline when the data grows to 2N and 10N?

Run it with `make benchmark` (takes a few minutes). It never changes data/f1.sqlite.

How N is grown: N = the data we have (77 seasons 1950–2026, 26,379 race results). For 2N and 10N, a copy of the
database gets 1 or 9 extra copies of every season, renumbered so they don't clash (1950 -> 2050,
2150, ...). Copied seasons are scored with modern rules, so their results differ from the originals;
we only measure TIME, MEMORY and SIZE, not answers.

What is measured:
  - API routes, called exactly as the dashboard calls them (FastAPI TestClient, so no network), with
    saved answers switched off, so everything is computed from scratch (the worst case).
  - The same route with a saved answer, to show what `make precompute` buys.
  - Peak memory of each operation (tracemalloc; Python and NumPy allocations).
  - Database file size, and how long acquisition would take at Jolpica's rate limit.
  - Monte Carlo for one season at 10,000 / 20,000 / 100,000 simulations (the other kind of N).

Output: a table printed here and written to docs/scalability_benchmark.md.
Timings come from one laptop; the free hosted API is about 20 times slower (measured: /validate took
0.3 s locally and 6.5 s on Render).
"""

import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time
import tracemalloc
import warnings
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]          #so this works without `make` too
warnings.filterwarnings("ignore")

from fastapi.testclient import TestClient  #noqa: E402

from api.main import app  #noqa: E402
from f1whatif import db, saved  #noqa: E402
from f1whatif.acquire import MIN_DELAY, SAFE_PER_HOUR  #noqa: E402
from f1whatif.analyses import montecarlo  #noqa: E402

FACTORS = [1, 2, 10]                #N, 2N and 10N
SEASON_OFFSET = 100                 #copy k of season s becomes season s + 100 * k
TABLES_WITH_SEASON = ["seasons", "races", "results", "sprint_results", "race_flags", "official_standings"]
RAW_PAGES = 395                     #pages in data/raw/ for 1950-2026 (each is one request to Jolpica)
OUTPUT = ROOT / "docs" / "scalability_benchmark.md"

#(label, how the dashboard uses it, route, params). Each is timed with saved answers switched off.
ROUTES = [
    ("One page of results (1,000 rows)", "Data explorer", "/data/results", {"limit": 1000}),
    ("Every result, page by page", "old Overview (before /data/summary)", "ALL_PAGES", {}),
    ("Summary counts", "Overview (now)", "/data/summary", {}),
    ("Validation, every season", "Validation page", "/validate", {}),
    ("Flips, every season (one points system)", "Re-scoring flip grid (x5)", "/analysis/flips", {"rules": "p2010"}),
    ("Robustness, every season (k=1000)", "Robustness bar chart", "/analysis/robustness", {}),
    ("Re-score one season", "Re-scoring page", "/analysis/rescore", {"season": 2008}),
    ("Monte Carlo, one season (n=10,000)", "Luck simulator", "/analysis/montecarlo", {"season": 2008, "seed": 7}),
]


def build_scaled_database(source, target, factor):
    """Copy the database and add (factor - 1) renumbered copies of every season."""
    shutil.copy(source, target)
    conn = sqlite3.connect(target)
    for k in range(1, factor):
        for table in TABLES_WITH_SEASON:
            #Copy every row with the season number shifted, e.g. 2008 -> 2108 for the first copy.
            columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
            select = ", ".join(f"season + {SEASON_OFFSET * k}" if c == "season" else c for c in columns)
            conn.execute(f"INSERT INTO {table} ({', '.join(columns)}) SELECT {select} FROM {table} "
                         f"WHERE season < {1950 + SEASON_OFFSET}")          #copy the originals only
    #A new data version: saved answers from the real database are not used (worst case).
    conn.execute("DELETE FROM mc_cache")
    conn.execute("UPDATE meta SET value = ? WHERE key = 'data_version'", (f"benchmark-x{factor}",))
    conn.commit()
    conn.execute("VACUUM")             #compact the file so its size is measured fairly
    conn.close()


def call(client, route, params):
    """Call one route; ALL_PAGES follows next_offset like the old Overview did. Returns requests made."""
    if route != "ALL_PAGES":
        response = client.get(route, params=params)
        assert response.status_code == 200, (route, response.status_code, response.text[:200])
        return 1
    #Follow next_offset until the last page, counting the requests.
    offset, requests = 0, 0
    while offset is not None:
        page = client.get("/data/results", params={"limit": 1000, "offset": offset}).json()
        offset, requests = page["next_offset"], requests + 1
    return requests


def measure(client, route, params):
    """(seconds, peak MB, requests). Timing and memory are separate runs: tracemalloc slows code down."""
    saved._memory.clear()                 #forget remembered answers: measure a fresh computation
    start = time.perf_counter()
    requests = call(client, route, params)
    seconds = time.perf_counter() - start
    saved._memory.clear()
    tracemalloc.start()                   #Python's memory tracker
    call(client, route, params)
    peak = tracemalloc.get_traced_memory()[1] / 1e6       #highest memory use during the call, in MB
    tracemalloc.stop()
    saved._memory.clear()
    return seconds, peak, requests


def acquisition_hours(pages):
    """Time to download `pages` pages at our safe rate (450 per hour, at least 0.25 s apart)."""
    return max(pages / SAFE_PER_HOUR, pages * MIN_DELAY / 3600)


def run():
    #Time each API route on scaled copies of the database and Monte Carlo at larger N, then delete the copies.
    source = db.db_path()                 #the real database: read once, never written
    workdir = Path(tempfile.mkdtemp(prefix="f1-benchmark-"))
    client = TestClient(app)              #calls the API in-process, without a server or network
    results = {}          #factor -> dict
    try:
        for factor in FACTORS:
            path = workdir / f"f1_x{factor}.sqlite"
            print(f"\nBuilding {factor}N database ...", flush=True)
            build_scaled_database(source, path, factor)
            os.environ["DB_PATH"] = str(path)          #point the API at the scaled copy
            for _, _, route, params in ROUTES:     #warm-up: first calls include one-off start-up costs
                if route != "ALL_PAGES":
                    client.get(route, params={**params, "limit": 1} if route == "/data/results" else params)
            conn = sqlite3.connect(path)
            rows = conn.execute("SELECT COUNT(*) FROM results").fetchone()[0]
            seasons = conn.execute("SELECT COUNT(*) FROM seasons").fetchone()[0]
            validated = conn.execute("SELECT COUNT(*) FROM seasons WHERE season >= 1991").fetchone()[0]
            info = {"rows": rows, "seasons": seasons, "validated": validated, "mb": path.stat().st_size / 1e6,
                    "routes": {}}
            #Time every route on this copy.
            for label, _, route, params in ROUTES:
                seconds, peak, requests = measure(client, route, params)
                info["routes"][label] = (seconds, peak, requests)
                print(f"  {label:45} {seconds:7.2f} s  {peak:7.1f} MB  {requests} request(s)", flush=True)

            #The same flips call with a saved answer (what `make precompute` does).
            params = {"rules_name": "p2010", "quirks": True}
            saved.save(conn, "flips", params, saved.flips_report(conn, **params))
            saved._memory.clear()
            start = time.perf_counter()
            client.get("/analysis/flips", params={"rules": "p2010"})
            info["flips_saved"] = time.perf_counter() - start
            conn.close()
            results[factor] = info

        #The other N: more simulations for one season (in-process; the API allows up to 20,000).
        conn = sqlite3.connect(source)
        simulations = {}
        for n in (10_000, 20_000, 100_000):
            start = time.perf_counter()
            montecarlo.simulate(conn, 2008, n=n, seed=7)
            seconds = time.perf_counter() - start
            tracemalloc.start()
            montecarlo.simulate(conn, 2008, n=n, seed=7)
            peak = tracemalloc.get_traced_memory()[1] / 1e6
            tracemalloc.stop()
            simulations[n] = (seconds, peak)
            print(f"  Monte Carlo 2008, n={n:>7,}: {seconds:.2f} s, {peak:.0f} MB", flush=True)
        conn.close()
    finally:
        #Always clean up: back to the real database, and delete the temporary copies.
        os.environ.pop("DB_PATH", None)
        shutil.rmtree(workdir, ignore_errors=True)
    return results, simulations


def report(results, simulations):
    """Write the measurements as Markdown tables plus a plain-English reading of them."""
    f = FACTORS
    lines = [
        "# Scalability benchmark",
        "",
        f"Generated by `make benchmark` (`scripts/benchmark_scaling.py`) on "
        f"{datetime.now(timezone.utc).date()}, {platform.system()} {platform.machine()}, "
        f"Python {platform.python_version()}. One run per cell; expect a few percent of noise.",
        "",
        "**N** = our data (77 seasons, 26,379 results). **2N / 10N** = a copy of the database with every "
        "season duplicated 1 or 9 extra times. Routes are called through the API exactly as the dashboard "
        "calls them, with saved answers switched off (everything computed from scratch). Times are from a "
        "laptop; the free hosted API is about 20× slower (validation: 0.3 s locally, 6.5 s on Render).",
        "",
        "## Size",
        "",
        "| | " + " | ".join(f"{x}N" for x in f) + " |",
        "|---|" + "---|" * len(f),
        "| Race results (rows) | " + " | ".join(f"{results[x]['rows']:,}" for x in f) + " |",
        "| Seasons | " + " | ".join(str(results[x]['seasons']) for x in f) + " |",
        "| Database file | " + " | ".join(f"{results[x]['mb']:.1f} MB" for x in f) + " |",
        "| Acquisition (pages to download) | " + " | ".join(f"{RAW_PAGES * x:,}" for x in f) + " |",
        "| Acquisition time at our safe rate (450/hour) | "
        + " | ".join(f"{acquisition_hours(RAW_PAGES * x):.1f} h" for x in f) + " |",
        "",
        "## API time (seconds) and peak memory (MB), computed from scratch",
        "",
        "| Operation | Used by | " + " | ".join(f"{x}N" for x in f) + " | Requests at 10N |",
        "|---|---|" + "---|" * len(f) + "---|",
    ]
    for label, used_by, _, _ in ROUTES:
        cells = [f"{results[x]['routes'][label][0]:.2f} s · {results[x]['routes'][label][1]:.0f} MB" for x in f]
        lines.append(f"| {label} | {used_by} | " + " | ".join(cells) + f" | {results[10]['routes'][label][2]} |")
    lines += [
        "| Flips, every season, **saved answer** | Re-scoring flip grid | "
        + " | ".join(f"{results[x]['flips_saved']:.3f} s" for x in f) + " | 1 |",
        "",
        "## Monte Carlo: more simulations for one season (2008)",
        "",
        "| Simulations | Time | Peak memory |",
        "|---|---|---|",
    ]
    for n, (seconds, peak) in simulations.items():
        note = " (above the API's limit of 20,000)" if n > 20_000 else ""
        lines.append(f"| {n:,}{note} | {seconds:.2f} s | {peak:.0f} MB |")
    pages = [results[x]["routes"]["Every result, page by page"][0] for x in f]
    validation = [results[x]["routes"]["Validation, every season"][0] for x in f]
    validated = [results[x]["validated"] for x in f]
    per_season_ms = [1000 * t / n for t, n in zip(validation, validated)]
    mc_mb_per_1000 = simulations[10_000][1] / 10
    lines += [
        "",
        "## How to read this",
        "",
        f"- **Paging through every result grows faster than N** ({pages[0]:.2f} s → {pages[-1]:.1f} s, "
        f"{pages[-1] / pages[0]:.0f}× for 10× the data). Each page makes SQLite sort the whole results table "
        "again (its query plan says `USE TEMP B-TREE FOR ORDER BY`) and then skip every earlier row "
        "(`OFFSET`), so 10× the rows means 10× the pages, each about 10× slower: roughly N² work. The "
        "dashboard no longer does this (Overview uses `/data/summary`; the Data explorer asks for one season, "
        "which fits on one page). For API users the fix would be keyset pagination (\"rows after season X, "
        "round Y\" instead of OFFSET) plus an index in the sort order.",
        f"- **Validation only looks faster-than-linear.** It covers seasons from 1991 on, and every copied "
        f"season is numbered 2050 or later, so {validated[-1]} seasons are validated at 10N instead of "
        f"{validated[0]} ({validated[-1] / validated[0]:.1f}×). Per validated season the time stays flat: "
        + ", ".join(f"{ms:.0f} ms" for ms in per_season_ms) + " at " + ", ".join(f"{x}N" for x in f) + ".",
        f"- **Monte Carlo memory grows with the number of simulations** (about {mc_mb_per_1000:.1f} MB per "
        f"1,000): {simulations[100_000][1]:.0f} MB at 100,000, a third of the hosted API's 512 MB. That is why "
        "the API caps n at 20,000. Running the simulations in batches (e.g. 10 batches of 10,000) would keep "
        "memory flat at any n.",
        "- **Grows with N (linear):** everything that touches every season or every row: downloading, "
        "validation, flips and all-season robustness (fetching every result page by page grows faster: see above).",
        "- **Does not grow with N:** one page of results, one season's re-scoring or Monte Carlo, and any "
        "saved answer. These depend on the size of one page or one season, not on how many seasons exist.",
        "- **Fixes already in place:** saved answers (`make precompute`), the `/data/summary` route (one "
        "request instead of one per 1,000 rows), pagination, indexes on season and driver, NumPy "
        "vectorization of robustness and Monte Carlo, and the raw download cache (only new pages are fetched).",
        "",
    ]
    OUTPUT.write_text("\n".join(lines))
    print(f"\nWrote {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    report(*run())
