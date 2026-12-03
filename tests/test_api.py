"""API tests with FastAPI's TestClient (no server needed).

Uses the committed database data/f1.sqlite. Each test checks the documented
response shape and the documented error codes.
"""

import pytest
from fastapi.testclient import TestClient

from api.main import app
from f1whatif import db

client = TestClient(app)


@pytest.fixture(autouse=True)
def needs_database():
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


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
    assert response.json()["detail"][0]["loc"][-1] in params  # names the bad field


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
