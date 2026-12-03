"""Headline validation: our calculator, run with the real rules, must reproduce
the official final standings for every season from 1991 to the last season.

One test per season, so a failure names the exact season. Uses the committed
database data/f1.sqlite (run `make data` first if it is missing).

What "match" means:
  - points: every driver's points equal the official points;
  - order: the drivers Jolpica ranks appear in the same order in our table.
    (Jolpica gives no position to some drivers: most 0-point drivers, and
    Michael Schumacher in 1997, who was disqualified from the championship
    but kept his points. Those drivers are checked on points only.)
"""

import sqlite3

import pytest

from f1whatif import db, scoring
from f1whatif.acquire import LAST_SEASON
from f1whatif.rules import official_rules

VALIDATED_SEASONS = list(range(1991, LAST_SEASON + 1))


@pytest.fixture(scope="module")
def conn():
    path = db.db_path()
    if not path.exists():
        pytest.skip(f"{path} not found; run `make data` first")
    connection = sqlite3.connect(path)
    yield connection
    connection.close()


@pytest.mark.parametrize("season", VALIDATED_SEASONS)
def test_official_standings_reproduced(conn, season):
    results, sprints = scoring.load_season(conn, season)
    ours = scoring.score_season(results, official_rules(season), sprints).set_index("driver_id")
    official = db.read_table(conn, "SELECT driver_id, position, points FROM official_standings WHERE season = ?",
                             (season,)).set_index("driver_id")

    # 1. Points: every official driver, same points (to 0.01).
    joined = official.join(ours[["points"]].rename(columns={"points": "points_ours"}), how="left")
    joined = joined.fillna({"points_ours": 0})
    wrong = joined[(joined["points"] - joined["points_ours"]).abs() > 0.01]
    assert wrong.empty, f"{season} points differ:\n{wrong[['points', 'points_ours']]}"

    # Nobody outside the official table should score points in ours.
    extra = ours[~ours.index.isin(official.index) & (ours["points"] > 0)]
    assert extra.empty, f"{season} drivers with points missing from official standings:\n{extra}"

    # 2. Order: ranked official drivers appear in the same order in our table.
    ranked = official.dropna(subset=["position"]).sort_values("position")
    our_order = ours.loc[ranked.index].sort_values("position").index.tolist()
    assert our_order == ranked.index.tolist(), (
        f"{season} order differs:\nofficial: {ranked.index.tolist()[:10]}\nours:     {our_order[:10]}")


def test_known_champions(conn):
    """A few champions anyone can check, including close and tie-break cases."""
    expected = {1994: "michael_schumacher", 2007: "raikkonen", 2008: "hamilton",
                2010: "vettel", 2016: "rosberg", 2021: "max_verstappen"}
    for season, driver in expected.items():
        results, sprints = scoring.load_season(conn, season)
        assert scoring.champion(scoring.score_season(results, official_rules(season), sprints)) == driver
