"""Tests for Analysis 1 (re-scoring and the flip finder) and its API routes."""

import sqlite3
import typing

import pytest
from fastapi.testclient import TestClient

from api.main import RulesName, app
from f1whatif import db, rules
from f1whatif.analyses import rescore

client = TestClient(app)


@pytest.fixture(scope="module")
def conn():
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    connection = sqlite3.connect(db.db_path())
    yield connection
    connection.close()


# ---------------------------------------------------------------------------
# The analysis itself
# ---------------------------------------------------------------------------
def test_official_rules_never_change_the_champion(conn):
    """Built-in check: re-scoring with the real rules must give the real champion (1991+)."""
    rows = rescore.flips(conn, rules.official_rules, seasons=range(1991, 2026))
    assert not any(r["champion_changed"] for r in rows)
    assert all(r["kendall_tau_top10"] > 0.99 for r in rows)


def test_known_flip_2008_under_old_points(conn):
    # Under 10-6-4-3-2-1 (1991-2002), Massa's 6 wins beat Hamilton's consistency.
    r = rescore.rescore(conn, 2008, rules.get_rules("p1991_2002", 2008))
    assert r["champion_official"] == "hamilton"
    assert r["champion_new"] == "massa" and r["champion_changed"]
    assert 0 < r["kendall_tau_top10"] < 1


def test_schumacher_1997_stays_excluded(conn):
    r = rescore.rescore(conn, 1997, rules.get_rules("p2010", 1997))
    assert "michael_schumacher" not in [row["driver_id"] for row in r["standings_new"]]
    assert any("Excluded" in note for note in r["notes"])


def test_cumulative_points_end_at_final_totals(conn):
    r = rescore.rescore(conn, 2021, rules.official_rules(2021))
    final_round = max(p["round"] for p in r["cumulative"])
    final = {p["driver_id"]: p["cumulative_points"] for p in r["cumulative"] if p["round"] == final_round}
    totals = {row["driver_id"]: row["points"] for row in r["standings_new"]}
    for driver, points in final.items():
        assert points == pytest.approx(totals[driver])


def test_quirks_off_changes_double_points_season(conn):
    on = rescore.rescore(conn, 2014, rules.official_rules(2014), quirks=True)
    off = rescore.rescore(conn, 2014, rules.official_rules(2014), quirks=False)
    assert on["standings_new"][0]["points"] > off["standings_new"][0]["points"]


def test_pre_1991_is_labelled_approximate(conn):
    r = rescore.rescore(conn, 1988, rules.official_rules(1988))
    assert r["approximate"] and r["notes"]


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------
def test_api_rules_names_match_presets():
    assert set(typing.get_args(RulesName)) == set(rules.PRESET_NAMES)


def test_get_rescore(conn):
    body = client.get("/analysis/rescore", params={"season": 2008, "rules": "p1991_2002"}).json()
    assert body["champion_new"] == "massa" and body["champion_changed"] is True
    assert body["rules"]["points"][:3] == [10, 6, 4]
    assert len(body["cumulative"]) > 0 and len(body["standings_official"]) > 10


def test_post_rescore_custom_table(conn):
    # Winner-takes-all: only wins count, so the driver with the most wins is champion.
    body = client.post("/analysis/rescore", json={"season": 2008, "rules": {"points": [1]}}).json()
    assert body["champion_new"] == "massa"   # 6 wins vs Hamilton's 5
    assert body["rules"]["name"] == "custom"


@pytest.mark.parametrize("bad", [[10, 20], [-1], list(range(21, 0, -1))])
def test_post_rescore_invalid_table_422(conn, bad):
    response = client.post("/analysis/rescore", json={"season": 2008, "rules": {"points": bad}})
    assert response.status_code == 422


def test_rescore_errors(conn):
    assert client.get("/analysis/rescore", params={"season": 2099}).status_code == 404
    assert client.get("/analysis/rescore", params={"season": 2008, "rules": "nonsense"}).status_code == 422
    assert client.get("/analysis/rescore").status_code == 422   # season is required


def test_get_flips(conn):
    body = client.get("/analysis/flips", params={"rules": "p2010"}).json()
    assert body["seasons_checked"] == 77
    flipped = {r["season"] for r in body["seasons"] if r["champion_changed"]}
    assert 1994 in flipped and 1999 in flipped
    assert body["flips_count"] == len(flipped)

    official = client.get("/analysis/flips", params={"rules": "official"}).json()
    assert official["flips_count_exact"] == 0
