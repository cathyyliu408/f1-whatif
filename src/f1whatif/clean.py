"""Phase 2: turn the raw Jolpica JSON in data/raw/ into the SQLite database data/f1.sqlite.

Steps (each writes row counts to the cleaning_log table):
  1. Flatten + type   one row per driver per race; numbers stored as numbers
  2. Classified flag  numeric positionText = classified finisher; R / W / D = not classified.
                      Exception: a numeric position whose status says Disqualified, Excluded or
                      Not classified (4 rows, e.g. Russell, Belgium 2024) is NOT a finish.
  3. Status category  map each status to finished / mechanical / driver_error / collision / other,
                      using the human-reviewed file status_map.csv
  4. Race quirk flags races that paid half or double points (multiplier != 1)
  5. Sprint results   separate table (2021 onward)
  6. Official standings  final driver standings, used only for validation
  7. Era tag          seasons before 1991 marked approximate

Nothing in data/raw/ is changed or deleted: cleaning only reads it and adds tables.

Run it with:
    python -m f1whatif.clean            # build data/f1.sqlite
    python -m f1whatif.clean --report   # only print the status report (nothing is written)
"""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from f1whatif import db
from f1whatif.acquire import FIRST_SEASON, LAST_SEASON

RAW_DIR = Path("data/raw")
STATUS_MAP_PATH = Path(__file__).parent / "status_map.csv"

CATEGORIES = {"finished", "mechanical", "driver_error", "collision", "other"}
EXACT_FROM = 1991  #seasons before this are labelled approximate

#Official points for positions 1, 2, 3, ... in each era, used to detect half/double-points races.
#(rules.py will hold the full rules objects; these are only the race-points tables.)
ERA_TABLES = [
    (1950, 1959, [8, 6, 4, 3, 2]),
    (1960, 1960, [8, 6, 4, 3, 2, 1]),
    (1961, 1990, [9, 6, 4, 3, 2, 1]),
    (1991, 2002, [10, 6, 4, 3, 2, 1]),
    (2003, 2009, [10, 8, 6, 5, 4, 3, 2, 1]),
    (2010, 9999, [25, 18, 15, 12, 10, 8, 6, 4, 2, 1]),
]
KNOWN_MULTIPLIERS = [0.5, 1.0, 2.0]   #a race paid half, normal or double points


def era_table(season):
    """The normal race-points table for a season, e.g. 2008 -> [10, 8, 6, 5, 4, 3, 2, 1]."""
    for first, last, table in ERA_TABLES:
        if first <= season <= last:
            return table
    raise ValueError(f"No points table for {season}")


#---------------------------------------------------------------------------
#Reading the raw cache
#---------------------------------------------------------------------------
def read_pages(raw_dir, season, endpoint):
    """Yield the MRData of every cached page for one season/endpoint, in offset order."""
    #Sort by the number in the file name (results_0, results_100, results_200, ...), not
    #alphabetically, where "results_1000" would come before "results_200".
    files = sorted((raw_dir / str(season)).glob(f"{endpoint}_*.json"),
                   key=lambda f: int(f.stem.split("_")[-1]))
    for f in files:
        yield json.loads(f.read_text())["MRData"]


MISSING = (None, "", "None")  #Jolpica writes a missing car number as the text "None" (6 rows)


def to_int(value):
    """'12' -> 12; missing -> None. Any other non-number raises an error on purpose."""
    return None if value in MISSING else int(value)


def flatten_results(raw_dir, seasons):
    """Step 1: one row per driver per race, plus one row per race.

    Jolpica pages hold 100 result rows, so one race can be split across two
    pages; we add rows page by page and keep each race's details only once.
    """
    #races is a dict keyed by (season, round): a race split across two pages is stored once.
    races, rows = {}, []
    for season in seasons:
        for page in read_pages(raw_dir, season, "results"):
            for race in page["RaceTable"]["Races"]:
                rnd = int(race["round"])
                races[(season, rnd)] = {
                    "season": season, "round": rnd, "race_name": race["raceName"],
                    "date": race["date"], "circuit_id": race["Circuit"]["circuitId"],
                }
                #One output row per driver in the race; text fields from the API become numbers here.
                for r in race["Results"]:
                    driver = r["Driver"]
                    rows.append({
                        "season": season,
                        "round": rnd,
                        "driver_id": driver["driverId"],
                        "driver_name": f'{driver["givenName"]} {driver["familyName"]}',
                        "constructor_id": r["Constructor"]["constructorId"],
                        "car_number": to_int(r.get("number")),
                        "grid": to_int(r.get("grid")),
                        "position_text": r["positionText"],
                        "points_official": float(r["points"]),
                        "laps": to_int(r.get("laps")),
                        "status": r["status"],
                        "fastest_lap_rank": to_int(r.get("FastestLap", {}).get("rank")),
                    })
    return pd.DataFrame(races.values()), pd.DataFrame(rows)


def flatten_sprints(raw_dir, seasons):
    """Step 5: one row per driver per sprint race (sprints exist from 2021)."""
    rows = []
    for season in seasons:
        for page in read_pages(raw_dir, season, "sprint"):
            for race in page["RaceTable"]["Races"]:
                for r in race["SprintResults"]:
                    rows.append({
                        "season": season,
                        "round": int(race["round"]),
                        "driver_id": r["Driver"]["driverId"],
                        "position_text": r["positionText"],
                        "points_official": float(r["points"]),
                        "status": r["status"],
                    })
    #Columns are named explicitly so an empty result (seasons before 2021) still has the right shape.
    return pd.DataFrame(rows, columns=["season", "round", "driver_id", "position_text",
                                       "points_official", "status"])


def flatten_standings(raw_dir, seasons):
    """Step 6: the official final standings of each season (only used to validate our scoring)."""
    rows = []
    for season in seasons:
        for page in read_pages(raw_dir, season, "driverStandings"):
            for standings in page["StandingsTable"]["StandingsLists"]:
                for s in standings["DriverStandings"]:
                    rows.append({
                        "season": season,
                        "driver_id": s["Driver"]["driverId"],
                        "position": to_int(s.get("position")),
                        "points": float(s["points"]),
                    })
    return pd.DataFrame(rows)


#---------------------------------------------------------------------------
#Cleaning steps
#---------------------------------------------------------------------------
#Statuses that mean "not a finish" even when Jolpica gives a numeric position. Found by an outside
#review: Russell (Belgium 2024) and Hamilton and Leclerc (USA 2023) were disqualified after the race
#but are listed 19th/20th with status "Disqualified". All such rows scored 0 official points.
NOT_A_FINISH = {"Disqualified", "Excluded", "Not classified"}

#Bump this whenever a cleaning rule changes: it is part of data_version, so answers saved in
#mc_cache before the change are no longer used.
CLEANING_VERSION = 2


def add_classified(df):
    """Step 2: classified = positionText is a number (and the status doesn't say otherwise).
    Points follow this, not the status text. position_text keeps what the provider sent."""
    df = df.copy()                                  #never change the caller's table
    #True when position_text is only digits ("3"), False for letters such as "R" (retired).
    is_number = df["position_text"].str.fullmatch(r"\d+")
    if "status" in df:
        #A numeric position is still not a finish if the status says the driver was disqualified.
        is_number &= ~df["status"].isin(NOT_A_FINISH)
    df["classified"] = is_number.astype(int)        #1 = classified finisher, 0 = not
    #finish_pos = the position as a number, or empty (<NA>) for drivers who were not classified.
    df["finish_pos"] = pd.to_numeric(df["position_text"].where(is_number), errors="coerce").astype("Int64")
    return df


def load_status_map(path=STATUS_MAP_PATH):
    """Read the human-reviewed status -> category table and check it is valid."""
    status_map = pd.read_csv(path)
    bad = set(status_map["category"]) - CATEGORIES
    if bad:
        raise ValueError(f"status_map.csv has unknown categories: {bad}")
    if status_map["status"].duplicated().any():
        raise ValueError("status_map.csv lists a status twice")
    return dict(zip(status_map["status"], status_map["category"]))


def add_status_category(df, status_map):
    """Step 3: look up each status's category. Fails loudly if a status is not in the map,
    so a new status from Jolpica can never be silently mis-categorised."""
    missing = sorted(set(df["status"]) - set(status_map))
    if missing:
        raise ValueError(f"Statuses missing from status_map.csv: {missing}")
    df = df.copy()
    #e.g. "Engine" -> "mechanical", "Collision" -> "collision", "+1 Lap" -> "finished".
    df["status_category"] = df["status"].map(status_map)
    return df


def race_multipliers(results):
    """Step 4: find races that paid half or double points.

    For each race, divide every scoring finisher's official points by what that
    position normally pays in that era ("ratio"). Two estimates of the race's factor:
      - the winner's ratio (what the spec defines), and
      - the median ratio of all scorers, which ignores one-off oddities.
    A race is flagged only when BOTH round to the same factor (0.5 or 2.0).
    Requiring agreement avoids false flags: a fastest-lap point moves only the
    winner's ratio, and 1950s shared drives (e.g. the Indianapolis 500, where
    several drivers split one car's points) move only the median.
    Returns one row per race whose multiplier is not 1, plus a list of races
    whose factor was unclear (left at 1 and printed for a human to check).
    """
    def nearest(ratio, tolerance):
        """The known factor (0.5, 1 or 2) closest to ratio, or None if none is within tolerance."""
        m = min(KNOWN_MULTIPLIERS, key=lambda k: abs(k - ratio))
        return m if abs(m - ratio) <= tolerance else None

    flags, unclear = [], []
    #Look at one race at a time, using only classified finishers (they are the ones who score).
    for (season, rnd), race in results[results["classified"] == 1].groupby(["season", "round"]):
        table = era_table(season)
        ratios, winner_ratio = [], None
        for _, r in race.iterrows():
            #ratio = points actually paid / points this position normally pays (1.0 in a normal race).
            pos = int(r["finish_pos"])
            if pos <= len(table) and r["points_official"] > 0:
                ratio = r["points_official"] / table[pos - 1]
                ratios.append(ratio)
                if pos == 1:
                    winner_ratio = ratio
        if not ratios or winner_ratio is None:
            unclear.append((season, rnd, "no points for the winner"))
            continue
        median = float(pd.Series(ratios).median())
        #The winner may carry a fastest-lap bonus point (+1/8 at most), hence the wider tolerance.
        from_winner, from_median = nearest(winner_ratio, 0.15), nearest(median, 0.1)
        if from_winner is None or from_winner != from_median:
            unclear.append((season, rnd, f"winner ratio {winner_ratio:.2f}, median ratio {median:.2f}"))
            continue
        nearest_m = from_winner
        if nearest_m != 1.0:
            note = "half points" if nearest_m == 0.5 else "double points"
            flags.append({"season": season, "round": rnd, "multiplier": nearest_m, "note": note})
    return pd.DataFrame(flags, columns=["season", "round", "multiplier", "note"]), unclear


def data_version(raw_dir):
    """A short fingerprint of the raw cache + status map + CLEANING_VERSION. If any of them changes,
    so does this, which lets saved answers in mc_cache know they are stale."""
    h = hashlib.sha256()                    #a hash: any change in the input gives a different result
    h.update(f"cleaning-v{CLEANING_VERSION}".encode())
    #Every raw file (in a fixed order) and the status map feed the hash, name and contents.
    for f in sorted(raw_dir.rglob("*.json")) + [STATUS_MAP_PATH]:
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


#---------------------------------------------------------------------------
#Status report (for the humans reviewing status_map.csv)
#---------------------------------------------------------------------------
def print_status_report(results):
    """Print every status with its count, overall and from 1991, and how often
    recent seasons use the uninformative 'Retired'."""
    print(f"{'status':28}{'all':>7}{'1991+':>7}")
    recent = results[results["season"] >= EXACT_FROM]["status"].value_counts()
    for status, n in results["status"].value_counts().items():
        print(f"{status:28}{n:7}{recent.get(status, 0):7}")
    print("\nNon-classified results labelled just 'Retired', by season:")
    dnf = results[results["position_text"] == "R"]
    by_season = dnf.groupby("season")["status"].agg(total="size", retired=lambda s: (s == "Retired").sum())
    print(by_season[by_season["retired"] > 0].to_string())


#---------------------------------------------------------------------------
#Build the database
#---------------------------------------------------------------------------
def build_database(raw_dir=RAW_DIR, db_file=None, seasons=None):
    """Run every cleaning step in order and write all tables to SQLite (replacing the old ones)."""
    seasons = list(seasons or range(FIRST_SEASON, LAST_SEASON + 1))
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    log = []                        #one entry per step; saved as the cleaning_log table at the end

    def record(step, table, before, after, note=""):
        """Note one step's row counts in the log and print them."""
        log.append({"step": step, "table_name": table, "rows_before": before,
                    "rows_after": after, "note": note, "run_at": run_at})
        print(f"  {step:22} {table:20} {before:>7} -> {after:>7}  {note}")

    print("Cleaning raw data ...")
    #Step 1: flatten the JSON into tables.
    races, results = flatten_results(raw_dir, seasons)
    record("flatten + type", "results", len(results), len(results),
           "one row per driver per race; numbers cast from text")
    record("flatten + type", "races", len(races), len(races), "one row per race")

    #Safety net: the same row can appear on two neighbouring pages; keep it once.
    before = len(results)
    results = results.drop_duplicates(["season", "round", "driver_id", "car_number"])
    record("drop duplicate rows", "results", before, len(results),
           "same driver + car + race listed twice (page overlap)")

    #Step 2: who was classified (and the 4 numeric positions that are really disqualifications).
    results = add_classified(results)
    overruled = results["position_text"].str.fullmatch(r"\d+") & results["status"].isin(NOT_A_FINISH)
    record("classified flag", "results", len(results), len(results),
           f"{int(results['classified'].sum())} classified, {int((results['classified'] == 0).sum())} not "
           f"(incl. {int(overruled.sum())} numeric positions with status Disqualified/Excluded/Not classified)")

    #Step 3: give every status a category (finished / mechanical / collision / ...).
    status_map = load_status_map()
    results = add_status_category(results, status_map)
    counts = results["status_category"].value_counts().to_dict()
    record("status categories", "results", len(results), len(results),
           ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))

    #Step 4: races that paid half or double points.
    flags, unclear = race_multipliers(results)
    record("race quirk flags", "race_flags", len(races), len(flags),
           f"races with multiplier != 1; {len(unclear)} unclear (pre-1991 shared drives etc.)")

    #Steps 5 and 6: sprint races and the official standings.
    sprints = add_classified(flatten_sprints(raw_dir, seasons))
    record("sprint results", "sprint_results", len(sprints), len(sprints), "2021 onward")

    standings = flatten_standings(raw_dir, seasons)
    record("official standings", "official_standings", len(standings), len(standings),
           "final standings, validation only")

    #Step 7: one row per season, marking those before 1991 as approximate.
    season_df = pd.DataFrame({"season": seasons})
    season_df["approximate"] = (season_df["season"] < EXACT_FROM).astype(int)
    record("era tag", "seasons", len(season_df), len(season_df),
           f"{int(season_df['approximate'].sum())} seasons before {EXACT_FROM} marked approximate")

    #A small lookup table: every status, its category and how many results have it.
    statuses = (results.groupby("status").size().rename("count").reset_index()
                .assign(category=lambda d: d["status"].map(status_map)))

    #Write everything
    #"with conn" = one transaction: either every table is written or, on an error, none is.
    conn = db.connect(db_file)
    with conn:
        db.create_schema(conn)
        db.write_table(conn, "seasons", season_df)
        db.write_table(conn, "races", races)
        db.write_table(conn, "results", results[[
            "season", "round", "driver_id", "driver_name", "constructor_id", "car_number", "grid",
            "position_text", "finish_pos", "classified", "points_official", "laps", "status",
            "status_category", "fastest_lap_rank"]])
        db.write_table(conn, "sprint_results", sprints[[
            "season", "round", "driver_id", "finish_pos", "classified", "points_official", "status"]])
        db.write_table(conn, "statuses", statuses[["status", "category", "count"]])
        db.write_table(conn, "race_flags", flags)
        db.write_table(conn, "official_standings", standings)
        db.write_table(conn, "cleaning_log", pd.DataFrame(log))
        db.write_table(conn, "meta", pd.DataFrame([
            {"key": "data_version", "value": data_version(raw_dir)},
            {"key": "built_at", "value": run_at},
            {"key": "seasons", "value": f"{seasons[0]}-{seasons[-1]}"},
        ]))
    conn.close()

    #Things a human should check by hand
    print("\nRaces with a points multiplier (check these by hand):")
    for _, f in flags.iterrows():
        name = races.set_index(["season", "round"]).loc[(f["season"], f["round"]), "race_name"]
        print(f"  {f['season']} round {f['round']:>2} {name:30} x{f['multiplier']}")
    if unclear:
        print(f"\nRaces where the multiplier was unclear (left at 1): {len(unclear)}")
        for season, rnd, why in unclear:
            print(f"  {season} round {rnd}: {why}")
    print(f"\nWrote {db_file or db.db_path()}")


def main(argv=None):
    """Command line: `python -m f1whatif.clean` builds the database; `--report` only prints statuses."""
    parser = argparse.ArgumentParser(description="Clean raw F1 data into SQLite.")
    parser.add_argument("--report", action="store_true", help="only print the status report")
    args = parser.parse_args(argv)
    if args.report:
        _, results = flatten_results(RAW_DIR, range(FIRST_SEASON, LAST_SEASON + 1))
        print_status_report(results)
    else:
        build_database()


if __name__ == "__main__":
    main()
