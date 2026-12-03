"""Tests for acquire.py. HTTP is faked: these tests never call the real API."""

import json

import pytest

from f1whatif import acquire


# ---------------------------------------------------------------------------
# Fakes: stand-ins for requests.Session and its responses
# ---------------------------------------------------------------------------
class FakeResponse:
    def __init__(self, status_code, data=None, headers=None):
        self.status_code = status_code
        self._data = data
        self.headers = headers or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        raise acquire.requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """Returns the queued responses in order and records every call."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        return self.responses.pop(0)


def page(total, offset):
    """A minimal Jolpica-shaped response."""
    return {"MRData": {"total": str(total), "offset": str(offset), "limit": "100"}}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test writes to a temp folder, never sleeps, and starts with a fresh rate limiter."""
    monkeypatch.setattr(acquire, "RAW_DIR", tmp_path)
    monkeypatch.setattr(acquire.time, "sleep", lambda seconds: None)
    acquire._recent_requests.clear()
    return tmp_path


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def test_pages_until_total_reached(tmp_path):
    # 250 rows -> offsets 0, 100, 200 -> exactly 3 requests.
    session = FakeSession([FakeResponse(200, page(250, o)) for o in (0, 100, 200)])
    pages = acquire.fetch_all_pages("2023/results", tmp_path / "2023", "results", session)

    assert pages == 3
    assert [params["offset"] for _, params in session.calls] == [0, 100, 200]
    assert all(params["limit"] == 100 for _, params in session.calls)
    for offset in (0, 100, 200):
        assert (tmp_path / "2023" / f"results_{offset}.json").exists()


def test_cached_pages_are_not_downloaded_again(tmp_path):
    cache = tmp_path / "2023" / "results_0.json"
    cache.parent.mkdir()
    cache.write_text(json.dumps(page(50, 0)))

    session = FakeSession([])  # any request would fail: the queue is empty
    pages = acquire.fetch_all_pages("2023/results", tmp_path / "2023", "results", session)

    assert pages == 1
    assert session.calls == []


def test_retries_on_429_and_500_then_succeeds(tmp_path):
    session = FakeSession([
        FakeResponse(429, headers={"Retry-After": "5"}),
        FakeResponse(503),
        FakeResponse(200, page(10, 0)),
    ])
    data = acquire.get_json("https://example/x.json", {"offset": 0}, session)

    assert data["MRData"]["total"] == "10"
    assert len(session.calls) == 3


def test_gives_up_after_max_retries():
    session = FakeSession([FakeResponse(500)] * acquire.MAX_RETRIES)
    with pytest.raises(RuntimeError):
        acquire.get_json("https://example/x.json", {}, session)


def test_client_error_is_not_retried():
    # 404 means the URL is wrong: fail immediately instead of retrying.
    session = FakeSession([FakeResponse(404)])
    with pytest.raises(acquire.requests.HTTPError):
        acquire.get_json("https://example/x.json", {}, session)
    assert len(session.calls) == 1


def test_sprints_only_from_2021(tmp_path):
    session = FakeSession([FakeResponse(200, page(1, 0)) for _ in range(5)])
    acquire.download_season(2020, session)
    acquire.download_season(2021, session)

    urls = [url for url, _ in session.calls]
    assert not any("2020/sprint" in u for u in urls)
    assert any("2021/sprint" in u for u in urls)
    assert (tmp_path / "2021" / "sprint_0.json").exists()


def test_hourly_limit_pauses(monkeypatch):
    """When SAFE_PER_HOUR requests were made in the last hour, the next one waits."""
    sleeps = []
    monkeypatch.setattr(acquire.time, "sleep", sleeps.append)
    monkeypatch.setattr(acquire, "SAFE_PER_HOUR", 3)
    now = acquire.time.monotonic()
    acquire._recent_requests.extend([now - 10, now - 5, now - 1])

    acquire.wait_for_rate_limit()

    assert sleeps and sleeps[0] > 3500  # waits until the oldest request is an hour old
