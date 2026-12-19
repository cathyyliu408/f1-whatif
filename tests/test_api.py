"""API tests with FastAPI's TestClient (no server needed).

Uses the committed database data/f1.sqlite. Each test checks the documented
response shape and the documented error codes.
"""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from f1whatif import db

client = TestClient(app)


@pytest.fixture(autouse=True)
def needs_database():
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")


def test_overlapping_requests():
    """Several requests at once (as when a few people use the site): none may fail with a SQLite thread error."""
    async def run_requests():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as session:
            for _ in range(5):
                responses = await asyncio.gather(
                    session.get("/pipeline"), session.get("/validate"), session.get("/data/summary"))
                assert [r.status_code for r in responses] == [200, 200, 200]

    asyncio.run(run_requests())

def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_home_address_sends_visitors_to_the_docs():
    #The sidebar links to the API's home address; it used to answer 404 "Not Found".
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"] == "/docs"
    assert client.get("/").status_code == 200                   #following it lands on the docs page


def test_schema_lists_every_table_with_meanings():
    tables = {t["table"]: t for t in client.get("/schema").json()}
    assert {"results", "races", "official_standings", "cleaning_log"} <= set(tables)
    columns = {c["name"]: c for c in tables["results"]["columns"]}
    assert columns["finish_pos"]["type"] == "INTEGER"
    assert columns["status_category"]["meaning"]
    assert tables["races"]["rows"] > 1000


def test_pipeline():
    body = client.get("/pipeline").json()
    assert body["row_counts"]["results"] > 25000
    assert body["cleaning_log"][0]["step"] == "flatten + type"
    assert len(body["data_version"]) == 12


def test_results_filter_and_pagination():
    first = client.get("/data/results", params={"season": 2021, "limit": 50}).json()
    assert first["total"] > 400 and len(first["rows"]) == 50 and first["next_offset"] == 50
    assert all(r["season"] == 2021 for r in first["rows"])
    assert first["rows"][0]["round"] == 1 and first["rows"][0]["finish_pos"] == 1

    last = client.get("/data/results", params={"season": 2021, "limit": 50,
                                               "offset": first["total"] - 1}).json()
    assert len(last["rows"]) == 1 and last["next_offset"] is None


def test_results_driver_filter():
    body = client.get("/data/results", params={"season": 2008, "driver": "hamilton"}).json()
    assert body["total"] == 18
    assert {r["driver_id"] for r in body["rows"]} == {"hamilton"}


def test_results_nulls_are_json_null():
    rows = client.get("/data/results", params={"season": 1950, "limit": 1000}).json()["rows"]
    assert any(r["finish_pos"] is None for r in rows)


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 5000}, {"offset": -1}, {"season": "abc"}])
def test_results_bad_parameters_422(params):
    response = client.get("/data/results", params=params)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] in params  #names the bad field


def test_unknown_season_and_driver_404():
    assert client.get("/data/results", params={"season": 2099}).status_code == 404
    response = client.get("/data/results", params={"driver": "nobody"})
    assert response.status_code == 404 and "nobody" in response.json()["detail"]


def test_statuses():
    statuses = {s["status"]: s for s in client.get("/statuses").json()}
    assert statuses["Engine"]["category"] == "mechanical"
    assert statuses["Retired"]["category"] == "other"


def test_rules():
    presets = client.get("/rules").json()
    assert [r["name"] for r in presets] == ["p1950s", "p1961_1990", "p1991_2002", "p2003_2009", "p2010"]
    with_season = client.get("/rules", params={"season": 2021}).json()
    assert with_season[-1]["name"] == "official 2021" and with_season[-1]["sprint_points"] == [3, 2, 1]


def test_validate_one_season():
    body = client.get("/validate", params={"season": 2008}).json()
    assert body["all_match"] is True
    assert body["seasons"][0]["champion_ours"] == "hamilton"
    assert body["seasons"][0]["differences"] == []


def test_validate_all_seasons():
    body = client.get("/validate").json()
    assert body["seasons_checked"] >= 35 and body["all_match"] is True


def test_validate_errors():
    response = client.get("/validate", params={"season": 1988})
    assert response.status_code == 400 and "1991" in response.json()["detail"]
    assert client.get("/validate", params={"season": 2099}).status_code == 404


#---------------------------------------------------------------------------
#Negative seeds are rejected
#---------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/analysis/robustness?season=2008&seed=-1",
                                  "/analysis/montecarlo?season=2008&seed=-1",
                                  "/analysis/montecarlo/convergence?season=2008&seed=-1"])
def test_negative_seed_is_422_not_500(path):
    response = client.get(path)
    assert response.status_code == 422 and "seed" in str(response.json()["detail"])


def test_custom_20_place_table_gives_disqualified_driver_nothing():
    """1 point for each of 20 places = 1 point per classified finish. Russell's Belgium 2024
    disqualification (listed 20th) must not count, nor Hamilton's at the 2023 US GP."""
    import sqlite3
    with sqlite3.connect(db.db_path()) as conn:
        for season, driver, dsq_round in [(2024, "russell", 14), (2023, "hamilton", 18)]:
            finishes = conn.execute("SELECT COUNT(*) FROM results WHERE season = ? AND driver_id = ? "
                                    "AND position_text GLOB '[0-9]*' AND round != ?",
                                    (season, driver, dsq_round)).fetchone()[0]
            body = client.post("/analysis/rescore", json={"season": season, "rules": {"points": [1] * 20}}).json()
            points = next(r["points"] for r in body["standings_new"] if r["driver_id"] == driver)
            assert points == finishes, (season, driver)


def test_tiny_custom_table_keeps_the_right_champion():
    points = [p * 1e-7 for p in [25, 18, 15, 12, 10, 8, 6, 4, 2, 1]]
    body = client.post("/analysis/rescore", json={"season": 2016, "rules": {"points": points}}).json()
    assert body["champion_new"] == "rosberg"


def test_data_summary_matches_the_results_table():
    body = client.get("/data/summary").json()
    assert body["results"] == client.get("/data/results", params={"limit": 1}).json()["total"]
    assert body["seasons"] == len(body["per_season"]) == 77
    assert sum(s["results"] for s in body["per_season"]) == body["results"]
    assert all(sum(s["by_category"].values()) == s["results"] for s in body["per_season"])


def test_convergence_uses_the_selected_settings():
    params = {"season": 2008, "rules": "p1991_2002", "luck": "none"}
    conv = client.get("/analysis/montecarlo/convergence", params=params).json()
    assert conv["drivers"][0]["driver_id"] == "massa" and conv["drivers"][0]["estimates"][-1] == 1.0
    default = client.get("/analysis/montecarlo/convergence", params={"season": 2008}).json()
    mc = client.get("/analysis/montecarlo", params={"season": 2008}).json()
    hamilton = next(d for d in default["drivers"] if d["driver_id"] == "hamilton")
    assert hamilton["estimates"][-1] == mc["luck_index"]     #last point = the answer at n = 10,000


def test_luck_other_does_not_reroll_disqualifications():
    body = client.get("/analysis/montecarlo", params={"season": 2024, "luck": "other", "n": 100}).json()
    assert all(r["status"] not in ("Disqualified", "Excluded", "Underweight") for r in body["rerolls"])


def test_flips_and_robustness_include_driver_names():
    """The dashboard shows names, not IDs like 'hamilton', in the flip grid and the robustness table."""
    flips = client.get("/analysis/flips", params={"rules": "p1991_2002"}).json()
    row = next(r for r in flips["seasons"] if r["season"] == 2008)
    assert (row["champion_official_name"], row["champion_new_name"]) == ("Lewis Hamilton", "Felipe Massa")
    rob = client.get("/analysis/robustness", params={"season": 2007}).json()["seasons"][0]
    assert set(rob["driver_names"]) == set(rob["title_share"])
    assert rob["driver_names"]["raikkonen"] == "Kimi Räikkönen"


def test_summary_lists_every_official_champion():
    seasons = {r["season"]: r for r in client.get("/data/summary").json()["per_season"]}
    assert all(r["champion_name"] for r in seasons.values())
    assert (seasons[2008]["champion_name"], seasons[2008]["champion_points"], seasons[2008]["champion_wins"]) \
        == ("Lewis Hamilton", 98.0, 5)
    assert (seasons[1988]["champion_name"], seasons[1988]["champion_points"]) == ("Ayrton Senna", 90.0)   #after dropped scores
