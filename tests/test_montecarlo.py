"""Tests for Analysis 3 (Monte Carlo luck simulator) and its API routes."""

import shutil
import sqlite3

import numpy as np
import pytest
from fastapi.testclient import TestClient

from api.main import app
from f1whatif import db, rules, scoring
from f1whatif.analyses import montecarlo as mc

client = TestClient(app)


@pytest.fixture(scope="module")
def conn():
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    connection = sqlite3.connect(db.db_path())
    yield connection
    connection.close()


def seasons_from_1991(conn):
    return [s for (s,) in conn.execute("SELECT season FROM seasons WHERE season >= 1991 ORDER BY season")]


def driver(result, driver_id):
    return next(d for d in result["drivers"] if d["driver_id"] == driver_id)


# ---------------------------------------------------------------------------
# A tiny made-up season, small enough to check by hand
# ---------------------------------------------------------------------------
@pytest.fixture
def tiny(tmp_path):
    """4 races, 1991-2002 points (10, 6, 4, 3, 2, 1).
    Race 1: A 1st, B 2nd, C 3rd; D's engine fails.   Races 2-4: D 1st, A 2nd, B 3rd, C 4th."""
    connection = sqlite3.connect(tmp_path / "tiny.sqlite")
    db.create_schema(connection)
    connection.execute("INSERT INTO seasons VALUES (2000, 0)")
    rows = []
    for rnd in range(1, 5):
        connection.execute("INSERT INTO races VALUES (2000, ?, ?, '2000-01-01', 'x')", (rnd, f"Race {rnd}"))
        order = ["a", "b", "c"] if rnd == 1 else ["d", "a", "b", "c"]
        for place, d in enumerate(order, start=1):
            rows.append((2000, rnd, d, d.upper(), f"team_{d}", None, None, str(place), place, 1, 0, None,
                         "Finished", "finished", None))
        if rnd == 1:
            rows.append((2000, rnd, "d", "D", "team_d", None, None, "R", None, 0, 0, None, "Engine",
                         "mechanical", None))
    connection.executemany("INSERT INTO results VALUES (" + ",".join("?" * 15) + ")", rows)
    connection.executemany("INSERT INTO official_standings (season, driver_id, position, points) VALUES "
                           "(2000, ?, ?, ?)", [("d", 1, 30), ("a", 2, 28), ("b", 3, 18), ("c", 4, 13)])
    connection.commit()
    yield connection
    connection.close()


def test_insert_and_shift_by_hand(tiny):
    """D always finished 1st, so the re-roll puts D 1st in race 1 and A, B, C each move down one."""
    sim = mc.Simulation(tiny, 2000, rules.PRESETS["p1991_2002"])
    points, champs = sim.run(n=50, seed=0)
    got = dict(zip(sim.drivers, points[0]))
    assert got == {"d": 40, "a": 24, "b": 16, "c": 12}      # actual season: D 30, A 28, B 18, C 13
    assert (points == points[0]).all()                       # every draw is 1st, so every simulation is the same
    assert {sim.drivers[c] for c in champs} == {"d"}


def test_teammate_used_when_fewer_than_3_finishes(conn):
    results, _ = scoring.load_season(conn, 2008)
    own, used = mc.finish_pool(results, "hamilton", "mclaren", 1)
    assert not used and len(own) == (results[(results.driver_id == "hamilton")].classified == 1).sum()
    results = results[~((results.driver_id == "hamilton") & (results["round"] > 2))]   # keep only 2 races
    pool, used = mc.finish_pool(results, "hamilton", "mclaren", 1)
    assert used and len(pool) > 2


# ---------------------------------------------------------------------------
# Checks on the real data
# ---------------------------------------------------------------------------
def test_no_bad_luck_matches_score_season(conn):
    """With nothing re-rolled, every simulation must equal score_season() exactly (all presets)."""
    for season in seasons_from_1991(conn):
        for name in rules.PRESET_NAMES:
            r = rules.get_rules(name, season)
            sim = mc.Simulation(conn, season, r, luck=())
            points, champs = sim.run(n=2, seed=0)
            results, sprints = scoring.load_season(conn, season)
            slow = scoring.score_season(results, r, sprints)
            assert np.allclose(points[0], slow.set_index("driver_id").loc[sim.drivers, "points"]), (season, name)
            slow = slow[~slow["driver_id"].isin(sim.excluded)]      # Schumacher 1997 cannot be champion
            assert sim.drivers[champs[0]] == slow.iloc[0]["driver_id"], (season, name)


def test_zero_luck_gives_real_champion_100_percent(conn):
    """Built-in check from the project plan: nothing counts as bad luck -> the real champion always wins."""
    for season in seasons_from_1991(conn):
        out = mc.simulate(conn, season, luck=(), n=100)
        assert out["luck_index"] == 1.0 and out["rerolled_results"] == 0, season


def test_five_seeds_agree_within_the_ci(conn):
    runs = [mc.simulate(conn, 2008, seed=s) for s in (1, 2, 3, 4, 5)]
    for d in ("hamilton", "massa"):
        rows = [driver(r, d) for r in runs]
        for a in rows:
            for b in rows:
                assert a["ci_low"] <= b["ci_high"] and b["ci_low"] <= a["ci_high"], d   # intervals overlap


def test_convergence_moves_less_than_one_point(conn):
    """From N = 5,000 to N = 10,000 no estimate moves by 1 percentage point or more (every season)."""
    for season in seasons_from_1991(conn):
        out = mc.convergence(conn, season)
        i, j = out["ns"].index(5000), out["ns"].index(10000)
        for d in out["drivers"]:
            assert abs(d["estimates"][i] - d["estimates"][j]) < 0.01, (season, d["driver_id"])


def test_same_seed_same_answer(conn):
    assert mc.simulate(conn, 2008, n=500, seed=7) == mc.simulate(conn, 2008, n=500, seed=7)


def test_known_case_2016_hamilton_malaysia(conn):
    """Hamilton's engine failure in Malaysia 2016 (round 16) is re-rolled and gives him points back."""
    out = mc.simulate(conn, 2016)
    assert {"round": 16, "driver_id": "hamilton", "status": "Engine"} in out["rerolls"]
    assert driver(out, "hamilton")["points_lost_to_bad_luck"] > 0
    assert out["champion_official"] == "rosberg" and out["luck_index"] < 0.5


def test_probabilities_add_up_and_ci_is_sensible(conn):
    out = mc.simulate(conn, 2008, n=2000)
    assert sum(d["probability"] for d in out["drivers"]) == pytest.approx(1.0, abs=1e-3)
    for d in out["drivers"]:
        assert 0 <= d["ci_low"] <= d["probability"] <= d["ci_high"] <= 1
    assert set(out["histogram"]["counts"]) == {d["driver_id"] for d in out["drivers"][:2]}
    assert all(sum(c) == 2000 for c in out["histogram"]["counts"].values())


def test_before_1991_is_out_of_scope(conn):
    with pytest.raises(mc.OutOfScope):
        mc.simulate(conn, 1990)


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------
def test_cache_is_used_and_goes_stale(conn, tmp_path):
    copy = tmp_path / "copy.sqlite"
    shutil.copy(db.db_path(), copy)                 # never touch the real database in tests
    c = sqlite3.connect(copy)
    mc.precompute(copy, seasons=[2008])
    hit = mc.simulate_cached(c, 2008)
    assert hit["from_cache"] is True
    assert hit == mc.simulate(c, 2008) | {"from_cache": True}
    assert mc.simulate_cached(c, 2008, n=500)["from_cache"] is False          # not precomputed
    c.execute("UPDATE meta SET value = 'new-data' WHERE key = 'data_version'")  # data rebuilt -> stale
    assert mc.simulate_cached(c, 2008)["from_cache"] is False
    c.close()


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------
def test_api_montecarlo(conn):
    body = client.get("/analysis/montecarlo", params={"season": 2008, "n": 1000}).json()
    assert body["champion_official"] == "hamilton" and body["luck"] == ["mechanical"]
    assert body["drivers"][0]["driver_id"] == "massa"
    edges = body["histogram"]["bin_edges"]
    assert all(len(c) == len(edges) - 1 for c in body["histogram"]["counts"].values())
    assert edges[0] <= 98 <= edges[-1]               # Hamilton's real 98 points are on the chart


def test_api_luck_options(conn):
    none = client.get("/analysis/montecarlo", params={"season": 2008, "n": 200, "luck": "none"}).json()
    assert none["luck_index"] == 1.0 and none["luck"] == []
    both = client.get("/analysis/montecarlo",
                      params=[("season", 2008), ("n", 200), ("luck", "mechanical"), ("luck", "collision")]).json()
    assert both["luck"] == ["collision", "mechanical"] and both["rerolled_results"] > none["rerolled_results"]


def test_api_convergence(conn):
    body = client.get("/analysis/montecarlo/convergence", params={"season": 2008}).json()
    assert body["ns"] == mc.CONVERGENCE_NS and len(body["drivers"]) >= 2
    assert all(len(d["estimates"]) == len(body["ns"]) for d in body["drivers"])


@pytest.mark.parametrize("params", [{}, {"season": 2008, "n": 10}, {"season": 2008, "n": 999999},
                                    {"season": 2008, "luck": "weather"}, {"season": 2008, "method": "guess"},
                                    {"season": 2008, "rules": "nonsense"}])
def test_api_bad_parameters_422(conn, params):
    assert client.get("/analysis/montecarlo", params=params).status_code == 422


def test_api_errors(conn):
    response = client.get("/analysis/montecarlo", params={"season": 1988})
    assert response.status_code == 400 and "1991" in response.json()["detail"]
    assert client.get("/analysis/montecarlo", params={"season": 2099}).status_code == 404
    assert client.get("/analysis/montecarlo/convergence", params={"season": 1988}).status_code == 400


def test_wilson_interval_is_never_zero_width():
    """Found by the outside (Codex) review: the old interval collapsed to [0, 0] at 0 wins."""
    low, high = mc.confidence_interval(0.0, 10_000)
    assert low == 0.0 and 0 < high < 0.001
    low, high = mc.confidence_interval(1.0, 10_000)
    assert 0.999 < low < 1.0 and high == pytest.approx(1.0)
    low, high = mc.confidence_interval(0.1839, 10_000)
    assert low < 0.1839 < high and high - low < 0.02


def test_penalties_are_never_rerolled(conn):
    """Second outside-review case: with luck=other, Russell's Belgium 2024 disqualification was re-rolled."""
    out = mc.simulate(conn, 2024, luck=("other", "mechanical", "collision", "driver_error"), n=100)
    assert not [r for r in out["rerolls"] if r["status"] in mc.PENALTIES]
    assert {"round": 14, "driver_id": "russell", "status": "Disqualified"} not in out["rerolls"]
    results, _ = scoring.load_season(conn, 2008)
    assert all(r["status"] not in mc.PENALTIES for r in mc.rerolls_for(results, ["other"]))
