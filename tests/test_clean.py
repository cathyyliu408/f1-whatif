"""Tests for clean.py and db.py, on tiny hand-made raw files (no real data needed)."""

import json
import sqlite3

import pandas as pd
import pytest

from f1whatif import clean, db


# ---------------------------------------------------------------------------
# Helpers that write small Jolpica-shaped files into a temporary data/raw/
# ---------------------------------------------------------------------------
def result(pos_text, driver, points, status="Finished", number="1", fl_rank=None):
    r = {
        "number": number, "positionText": pos_text, "points": str(points),
        "Driver": {"driverId": driver, "givenName": driver.title(), "familyName": "Test"},
        "Constructor": {"constructorId": "team"}, "grid": "1", "laps": "50", "status": status,
    }
    if fl_rank:
        r["FastestLap"] = {"rank": str(fl_rank)}
    return r


def race(rnd, results):
    return {"round": str(rnd), "raceName": f"Race {rnd}", "date": f"2014-0{rnd}-01",
            "Circuit": {"circuitId": f"c{rnd}"}, "Results": results}


def write_page(raw, season, endpoint, offset, mrdata):
    path = raw / str(season) / f"{endpoint}_{offset}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"MRData": mrdata}))


@pytest.fixture
def raw(tmp_path):
    """Season 2014 with 2 races. Race 2 (double points) is split across two pages,
    as happens with real 100-row pages."""
    raw = tmp_path / "raw"
    race1 = race(1, [result("1", "ham", 25, fl_rank=1), result("2", "ros", 18),
                     result("R", "vet", 0, status="Engine")])
    race2_part1 = race(2, [result("1", "ros", 50), result("2", "ham", 36)])
    race2_part2 = race(2, [result("R", "vet", 0, status="Collision")])
    write_page(raw, 2014, "results", 0, {"RaceTable": {"Races": [race1, race2_part1]}})
    write_page(raw, 2014, "results", 100, {"RaceTable": {"Races": [race2_part2]}})
    write_page(raw, 2014, "driverStandings", 0, {"StandingsTable": {"StandingsLists": [{"DriverStandings": [
        {"position": "1", "points": "68", "Driver": {"driverId": "ros"}},
        {"position": "2", "points": "61", "Driver": {"driverId": "ham"}},
        {"position": "3", "points": "0", "Driver": {"driverId": "vet"}},
    ]}]}})
    return raw


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def test_flatten_merges_race_split_across_pages(raw):
    races, results = clean.flatten_results(raw, [2014])
    assert len(races) == 2
    assert len(results) == 6
    assert (results["round"] == 2).sum() == 3
    assert results["points_official"].dtype == float


def test_missing_car_number_becomes_none():
    assert clean.to_int("None") is None
    assert clean.to_int("") is None
    assert clean.to_int("44") == 44


def test_classified_flag():
    df = pd.DataFrame({"position_text": ["1", "12", "R", "W", "D"]})
    out = clean.add_classified(df)
    assert out["classified"].tolist() == [1, 1, 0, 0, 0]
    assert out["finish_pos"].tolist()[:2] == [1, 12]
    assert out["finish_pos"].isna().tolist() == [False, False, True, True, True]


def test_real_status_map_is_valid():
    status_map = clean.load_status_map()
    assert set(status_map.values()) == clean.CATEGORIES
    assert status_map["Engine"] == "mechanical"
    assert status_map["Retired"] == "other"      # agreed: cause unknown
    assert status_map["Puncture"] == "other"     # agreed: bad luck, not a breakdown
    assert status_map["Out of fuel"] == "mechanical"  # agreed: team error
    assert status_map["+3 Laps"] == "finished"


def test_unknown_status_fails_loudly():
    df = pd.DataFrame({"status": ["Finished", "Abducted by aliens"]})
    with pytest.raises(ValueError, match="Abducted"):
        clean.add_status_category(df, {"Finished": "finished"})


def make_race(season, rnd, points):
    """Classified results paying `points` for positions 1, 2, 3, ..."""
    return pd.DataFrame({"season": season, "round": rnd, "classified": 1,
                         "finish_pos": range(1, len(points) + 1), "points_official": points})


def test_race_multipliers():
    results = pd.concat([
        make_race(2014, 1, [25, 18, 15, 12, 10]),          # normal
        make_race(2014, 19, [50, 36, 30, 24, 20]),         # double points
        make_race(2021, 12, [12.5, 9, 7.5, 6, 5]),         # half points
        make_race(2019, 1, [26, 18, 15, 12, 10]),          # winner has fastest-lap bonus: still 1
        make_race(1953, 2, [9, 3, 2, 1.5, 1]),             # shared drives: winner full, others split
    ])
    flags, unclear = clean.race_multipliers(results)
    assert dict(zip(zip(flags["season"], flags["round"]), flags["multiplier"])) == {
        (2014, 19): 2.0, (2021, 12): 0.5}
    assert [(s, r) for s, r, _ in unclear] == [(1953, 2)]


def test_build_database_end_to_end(raw, tmp_path):
    db_file = tmp_path / "test.sqlite"
    clean.build_database(raw_dir=raw, db_file=db_file, seasons=[2014])

    conn = sqlite3.connect(db_file)
    tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(db.TABLES) <= tables

    results = pd.read_sql("SELECT * FROM results", conn)
    assert len(results) == 6
    assert set(results["status_category"]) == {"finished", "mechanical", "collision"}
    assert results.loc[results["driver_id"] == "ham", "fastest_lap_rank"].iloc[0] == 1

    flags = pd.read_sql("SELECT * FROM race_flags", conn)
    assert flags[["round", "multiplier"]].values.tolist() == [[2, 2.0]]

    log = pd.read_sql("SELECT * FROM cleaning_log", conn)
    assert len(log) >= 7 and (log["rows_after"] <= log["rows_before"]).all()

    seasons = pd.read_sql("SELECT * FROM seasons", conn)
    assert seasons["approximate"].tolist() == [0]
    conn.close()


# ---------------------------------------------------------------------------
# Found by the outside (Codex) review: disqualified drivers with a numeric position
# ---------------------------------------------------------------------------
def test_disqualified_with_numeric_position_is_not_a_finish():
    df = pd.DataFrame({"position_text": ["1", "20", "R", "19"],
                       "status": ["Finished", "Disqualified", "Engine", "Not classified"]})
    out = clean.add_classified(df)
    assert out["classified"].tolist() == [1, 0, 0, 0]
    assert out["finish_pos"].isna().tolist() == [False, True, True, True]
    assert out["position_text"].tolist() == ["1", "20", "R", "19"]      # provider's value kept


def test_russell_belgium_2024_is_not_classified_in_the_database():
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    with sqlite3.connect(db.db_path()) as conn:
        row = conn.execute("SELECT position_text, finish_pos, classified, status FROM results "
                           "WHERE season = 2024 AND round = 14 AND driver_id = 'russell'").fetchone()
    assert row == ("20", None, 0, "Disqualified")
