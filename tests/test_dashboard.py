"""Tests for the Streamlit dashboard.

The dashboard talks to the API over HTTP. Here we swap its HTTP session for FastAPI's TestClient,
so every page runs against our real API in-process: no server, no network.
"""

import re
import sys
from pathlib import Path

import pytest
import streamlit as st
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from api.main import app
from f1whatif import db

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
sys.path.insert(0, str(DASHBOARD))          # the pages import api_client and ui from dashboard/
import api_client  # noqa: E402

PAGES = sorted((DASHBOARD / "views").glob("*.py"))


class InProcess(TestClient):
    """FastAPI's TestClient, ignoring the timeout argument that real HTTP calls need."""

    def __init__(self):
        super().__init__(app)

    def get(self, url, timeout=None, **kwargs):
        return super().get(url, **kwargs)

    def post(self, url, timeout=None, **kwargs):
        return super().post(url, **kwargs)


@pytest.fixture
def api(monkeypatch):
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    monkeypatch.setattr(api_client, "_http", InProcess())
    st.cache_data.clear()
    yield
    st.cache_data.clear()


# ---------------------------------------------------------------------------
# api_client
# ---------------------------------------------------------------------------
def test_url_for_builds_query_strings():
    assert api_client.url_for("/health") == f"{api_client.API_URL}/health"
    url = api_client.url_for("/analysis/montecarlo", {"season": 2008, "luck": ["mechanical", "collision"],
                                                      "curve": True, "driver": None})
    assert url.endswith("/analysis/montecarlo?season=2008&luck=mechanical&luck=collision&curve=true")


def test_client_returns_data_and_url(api):
    data, url = api_client.rescore(2008, "p1991_2002")
    assert data["champion_new"] == "massa"
    assert url.endswith("/analysis/rescore?season=2008&rules=p1991_2002&quirks=true")


def test_client_turns_api_errors_into_messages(api):
    with pytest.raises(api_client.APIError) as error:
        api_client.montecarlo(1988)
    assert error.value.status == 400 and "1991" in error.value.message
    with pytest.raises(api_client.APIError) as error:
        api_client.rescore_custom(2008, (1, 5))                 # increasing points: rejected with 422
    assert error.value.status == 422


def test_client_explains_when_the_api_is_down(monkeypatch):
    monkeypatch.setattr(api_client, "API_URL", "http://127.0.0.1:9")        # nothing listens on port 9
    with pytest.raises(api_client.APIError) as error:
        api_client.health()
    assert "Can't reach the API at http://127.0.0.1:9" in error.value.message


def test_api_url_comes_from_env_then_secrets_then_localhost(monkeypatch):
    monkeypatch.setenv("API_URL", "https://example-api.onrender.com/")
    assert api_client.find_api_url() == "https://example-api.onrender.com"       # trailing / removed
    monkeypatch.delenv("API_URL")
    monkeypatch.setattr(st, "secrets", {"API_URL": "https://from-secrets.example"})
    assert api_client.find_api_url() == "https://from-secrets.example"
    monkeypatch.setattr(st, "secrets", {})
    assert api_client.find_api_url() == api_client.LOCAL_API


def test_all_results_follows_pages(api):
    first, _ = api_client.results(limit=1)
    rows, urls = api_client.all_results()                      # every season: 1,000 rows per page
    assert len(rows) == first["total"] and len(urls) == -(-first["total"] // 1000)


# ---------------------------------------------------------------------------
# Requirement: the dashboard only uses the API
# ---------------------------------------------------------------------------
def test_dashboard_never_imports_analysis_code_or_the_database():
    for file in DASHBOARD.rglob("*.py"):
        code = file.read_text()
        assert not re.search(r"^\s*(from|import)\s+(f1whatif|api\b|sqlite3)", code, re.M), file.name


# ---------------------------------------------------------------------------
# Every page runs without errors and lists the API calls it used
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("page", PAGES, ids=[p.stem for p in PAGES])
def test_page_runs(api, page):
    at = AppTest.from_file(str(page), default_timeout=60).run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    if page.stem != "9_about":                                  # the About page is static text
        assert any("API calls used" in e.label for e in at.expander)


def test_luck_page_default_is_2008(api):
    at = AppTest.from_file(str(DASHBOARD / "views" / "6_luck.py"), default_timeout=60).run()
    labels = [m.label for m in at.metric]
    assert any("Lewis Hamilton" in label for label in labels)
    assert at.metric[0].value == "18.4%"


def test_rescore_page_shows_error_for_bad_custom_points(api):
    at = AppTest.from_file(str(DASHBOARD / "views" / "4_rescore.py"), default_timeout=60).run()
    at.radio(key="rescore_mode").set_value("Make your own").run()
    at.text_input(key="rescore_points").set_value("1, 5, 10").run()
    assert at.error and "422" in at.error[0].value                # increasing table: the API says no


def test_gap_to_leader_labels():
    import ui
    assert ui.gap_to_leader([98, 97, 75, 74.5]) == ["Leader", "+1 pt", "+23 pts", "+23.5 pts"]


def test_with_alpha():
    import ui
    assert ui.with_alpha("#0072B2", 0.15) == "rgba(0, 114, 178, 0.15)"


@pytest.mark.parametrize("page", ["4_rescore", "5_robustness"])
def test_pages_survive_answers_without_driver_names(api, monkeypatch, page):
    """While the API redeploys, the dashboard can get (and cache) older answers without the name
    fields. That crashed both pages on 2026-12-03; they must fall back to driver IDs instead."""
    original = api_client._send

    def without_names(method, url, body=None):
        data = original(method, url, body)
        rows = data.get("seasons") if isinstance(data, dict) else None
        for row in rows if isinstance(rows, list) else []:          # /pipeline's "seasons" is a string
            for key in ("champion_official_name", "champion_new_name", "driver_names"):
                row.pop(key, None)
        return data

    monkeypatch.setattr(api_client, "_send", without_names)
    at = AppTest.from_file(str(DASHBOARD / "views" / f"{page}.py"), default_timeout=60).run()
    assert not at.exception, at.exception


def test_champions_wall_skips_seasons_without_a_champion(monkeypatch):
    import ui
    shown = []
    monkeypatch.setattr(ui.st, "html", shown.append)
    rows = [{"season": 2008, "champion_name": "Lewis Hamilton", "champion_points": 98.0, "champion_wins": 5},
            {"season": 2009, "champion_name": None}]                       # e.g. an older API answer
    assert ui.champions_wall(rows) == 1
    assert "Lewis Hamilton" in shown[0] and "5 wins · 98 pts" in shown[0]


def test_podium_is_drawn_in_podium_order(monkeypatch):
    import ui
    shown = []
    monkeypatch.setattr(ui.st, "html", shown.append)
    ui.podium([("Felipe Massa", 0.8161), ("Lewis Hamilton ★ real champion", 0.1839), ("Kimi Räikkönen", 0.0)])
    label, visible = shown[0].split('">', 1)              # screen-reader label, then the visible podium
    assert visible.index("Lewis Hamilton") < visible.index("Felipe Massa") < visible.index("Kimi")   # P2, P1, P3
    assert "P1 Felipe Massa 81.6%" in label


def test_overview_heals_itself_after_an_incomplete_cached_answer(api, monkeypatch):
    """During a deploy the new dashboard can get an old summary without champions. The page must not
    crash, and the next load must ask the API again (not reuse the incomplete answer for an hour)."""
    original, summary_requests = api_client._send, []

    def old_api(method, url, body=None):
        data = original(method, url, body)
        if "/data/summary" in url:
            summary_requests.append(url)
            for row in data["per_season"]:
                for key in ("champion_id", "champion_name", "champion_points", "champion_wins"):
                    row.pop(key, None)
        return data

    monkeypatch.setattr(api_client, "_send", old_api)
    page = str(DASHBOARD / "views" / "1_overview.py")
    at = AppTest.from_file(page, default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("reload" in c.value for c in at.caption)
    AppTest.from_file(page, default_timeout=60).run()
    assert len(summary_requests) == 2          # the incomplete answer was not kept in the cache
