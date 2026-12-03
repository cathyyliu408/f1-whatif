"""Tests for saved.py: saved and remembered answers must be exactly the computed ones."""

import json
import shutil
import sqlite3

import pytest

from f1whatif import db, saved


@pytest.fixture(scope="module")
def conn():
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    connection = sqlite3.connect(db.db_path())
    yield connection
    connection.close()


@pytest.fixture
def copy(tmp_path):
    """A copy of the database, so tests never change the real one."""
    path = tmp_path / "copy.sqlite"
    shutil.copy(db.db_path(), path)
    connection = sqlite3.connect(path)
    yield connection
    connection.close()


def fresh(conn, analysis, params):
    return json.loads(json.dumps(saved.REPORTS[analysis](conn, **params)))


def test_every_default_answer_is_saved(conn):
    """If this fails, the database was rebuilt without `make precompute`."""
    missing = [(a, p) for a, p in saved.defaults() if saved.load(conn, a, p) is None]
    assert not missing, f"run `make precompute`; missing: {missing[:3]}"


@pytest.mark.parametrize("analysis, params", [
    ("validate", {}),
    ("flips", {"rules_name": "p2010", "quirks": True}),
    ("flips", {"rules_name": "official", "quirks": False}),
    ("robustness", {"rules_name": "official", "delta": 0.2, "k": 1000, "seed": 42, "quirks": True}),
])
def test_saved_answer_equals_computed_answer(conn, analysis, params):
    assert saved.load(conn, analysis, params) == fresh(conn, analysis, params)


def test_answer_after_data_change_is_computed_not_old(copy):
    params = {"rules_name": "p2010", "quirks": True}
    copy.execute("UPDATE meta SET value = 'rebuilt' WHERE key = 'data_version'")
    assert saved.load(copy, "flips", params) is None                     # old answer is ignored
    assert saved.answer(copy, "flips", **params) == fresh(copy, "flips", params)


def test_answer_is_remembered_and_never_written(copy):
    params = {"rules_name": "official", "delta": 0.2, "k": 50, "seed": 1, "quirks": True}   # not saved
    rows_before = copy.execute("SELECT COUNT(*) FROM mc_cache").fetchone()[0]
    first = saved.answer(copy, "robustness", **params)
    assert saved.answer(copy, "robustness", **params) is first           # second time: from memory
    assert copy.execute("SELECT COUNT(*) FROM mc_cache").fetchone()[0] == rows_before


def test_memory_has_a_limit(copy, monkeypatch):
    monkeypatch.setattr(saved, "_memory", {})
    monkeypatch.setattr(saved, "MEMORY_LIMIT", 2)
    for quirks, name in [(True, "p2010"), (False, "p2010"), (True, "p1950s")]:
        saved.answer(copy, "flips", rules_name=name, quirks=quirks)
    assert len(saved._memory) == 2


def test_precompute_saves_every_default(copy, tmp_path, monkeypatch):
    monkeypatch.setattr(saved, "defaults", lambda: iter([("validate", {}),
                                                         ("flips", {"rules_name": "p2010", "quirks": True})]))
    copy.execute("DELETE FROM mc_cache WHERE key NOT LIKE 'montecarlo:%'")
    copy.commit()
    saved.precompute(tmp_path / "copy.sqlite")
    assert saved.load(copy, "validate", {}) is not None
    assert saved.load(copy, "flips", {"rules_name": "p2010", "quirks": True}) is not None
