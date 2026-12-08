"""Checks for scripts/benchmark_scaling.py: the scaled databases it times must be right."""

import importlib.util
import shutil
import sqlite3
from pathlib import Path

import pytest

from f1whatif import db

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_scaling.py"


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("benchmark_scaling", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_scaled_database_has_factor_times_the_data(bench, tmp_path):
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    source = tmp_path / "source.sqlite"
    shutil.copy(db.db_path(), source)
    before = source.read_bytes()
    bench.build_scaled_database(source, tmp_path / "x3.sqlite", 3)
    assert source.read_bytes() == before                       # the source is never changed
    with sqlite3.connect(source) as one, sqlite3.connect(tmp_path / "x3.sqlite") as three:
        for table in bench.TABLES_WITH_SEASON:
            n1 = one.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            n3 = three.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert n3 == 3 * n1, table
        assert three.execute("SELECT COUNT(*) FROM mc_cache").fetchone()[0] == 0     # nothing saved
        assert three.execute("SELECT value FROM meta WHERE key = 'data_version'").fetchone()[0] == "benchmark-x3"
        last = one.execute("SELECT MAX(season) FROM seasons").fetchone()[0]
        assert three.execute("SELECT MAX(season) FROM seasons").fetchone()[0] == last + 2 * bench.SEASON_OFFSET


def test_acquisition_estimate(bench):
    assert bench.acquisition_hours(450) == pytest.approx(1.0)     # 450 pages = 1 hour at our safe rate
