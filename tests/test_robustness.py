"""Tests for Analysis 2 (title robustness) and its API route."""

import sqlite3

import numpy as np
import pytest
from fastapi.testclient import TestClient

from api.main import app
from f1whatif import db, rules, scoring
from f1whatif.analyses import robustness

client = TestClient(app)


@pytest.fixture(scope="module")
def conn():
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    connection = sqlite3.connect(db.db_path())
    yield connection
    connection.close()


def all_seasons(conn):
    return [s for (s,) in conn.execute("SELECT season FROM seasons ORDER BY season")]


# ---------------------------------------------------------------------------
# The random tables
# ---------------------------------------------------------------------------
def test_perturbed_tables_shape_order_and_range():
    rng = np.random.default_rng(0)
    tables = robustness.perturbed_tables([25, 18, 15, 12, 10], delta=0.2, k=500, rng=rng)
    assert tables.shape == (500, 5)
    assert (np.diff(tables, axis=1) <= 0).all()            # never increases down the table
    assert tables.min() >= 10 * 0.8 and tables.max() <= 25 * 1.2


def test_delta_zero_gives_the_original_table():
    tables = robustness.perturbed_tables([10, 6, 4], 0.0, 3, np.random.default_rng(1))
    assert (tables == [10, 6, 4]).all()


# ---------------------------------------------------------------------------
# The analysis
# ---------------------------------------------------------------------------
def test_fast_scoring_matches_score_season(conn):
    """The matrix shortcut must pick the same champion as score_season() for every season."""
    for season in all_seasons(conn):
        r = rules.official_rules(season)
        sm = robustness.SeasonMatrix(conn, season, r)
        results, sprints = scoring.load_season(conn, season)
        slow = scoring.score_season(results, r, sprints)
        slow = slow[slow["driver_id"].isin(sm.drivers)]          # without excluded drivers (Schumacher 1997)
        assert sm.reference_champion() == slow.iloc[0]["driver_id"], season


def test_delta_zero_is_100_percent_for_every_season(conn):
    """Built-in check from the project plan: no change to the table = the champion always wins."""
    for season in all_seasons(conn):
        out = robustness.season_robustness(conn, season, rules.official_rules(season), delta=0, k=20)
        assert out["robustness"] == 1.0, season


def test_same_seed_same_answer(conn):
    a = robustness.season_robustness(conn, 2008, rules.official_rules(2008), seed=7)
    b = robustness.season_robustness(conn, 2008, rules.official_rules(2008), seed=7)
    assert a == b


def test_close_title_is_less_robust_than_dominant_one(conn):
    close = robustness.season_robustness(conn, 2008, rules.official_rules(2008))       # won by 1 point
    dominant = robustness.season_robustness(conn, 2023, rules.official_rules(2023))    # won by 290 points
    assert close["robustness"] < 0.9 and dominant["robustness"] == 1.0
    assert sum(close["title_share"].values()) == pytest.approx(1.0)


def test_curve_starts_at_one_and_covers_all_deltas(conn):
    curve = robustness.robustness_curve(conn, 2008, rules.official_rules(2008), k=300)
    assert [p["delta"] for p in curve] == robustness.CURVE_DELTAS
    assert curve[0]["robustness"] == 1.0
    assert curve[-1]["robustness"] < 1.0


# ---------------------------------------------------------------------------
# API route
# ---------------------------------------------------------------------------
def test_api_all_seasons(conn):
    body = client.get("/analysis/robustness", params={"k": 200}).json()
    assert len(body["seasons"]) == 76 and body["curve"] is None
    assert all(0 <= s["robustness"] <= 1 for s in body["seasons"])


def test_api_one_season_with_curve(conn):
    body = client.get("/analysis/robustness", params={"season": 2008, "curve": True, "k": 300}).json()
    assert body["seasons"][0]["champion_reference"] == "hamilton"
    assert len(body["curve"]) == 11 and body["curve"][0]["robustness"] == 1.0


@pytest.mark.parametrize("params", [{"delta": 0.9}, {"delta": -0.1}, {"k": 0}, {"k": 50000},
                                    {"rules": "nonsense"}])
def test_api_bad_parameters_422(conn, params):
    assert client.get("/analysis/robustness", params=params).status_code == 422


def test_api_errors(conn):
    response = client.get("/analysis/robustness", params={"curve": True})
    assert response.status_code == 400 and "season" in response.json()["detail"]
    assert client.get("/analysis/robustness", params={"season": 2099}).status_code == 404
