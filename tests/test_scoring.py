"""Unit tests for rules.py and scoring.py on tiny made-up seasons."""

import pandas as pd
import pytest

from f1whatif import rules, scoring
from f1whatif.rules import Rules


def season(rows):
    """rows: (round, driver, finish_pos or None, fastest_lap_rank, multiplier)."""
    return pd.DataFrame([{
        "season": 2020, "round": rnd, "driver_id": d, "driver_name": d.upper(),
        "finish_pos": pos, "classified": int(pos is not None),
        "fastest_lap_rank": fl, "multiplier": m,
    } for rnd, d, pos, fl, m in rows])


SIMPLE = Rules("simple", (10, 6, 4))


# ---------------------------------------------------------------------------
# rules.py
# ---------------------------------------------------------------------------
def test_official_rules_by_era():
    assert rules.official_rules(1995).points[:2] == (10, 6)
    assert rules.official_rules(2005).points == (10, 8, 6, 5, 4, 3, 2, 1)
    assert rules.official_rules(2018).fastest_lap_bonus == 0
    assert rules.official_rules(2019).fastest_lap_bonus == 1
    assert rules.official_rules(2025).fastest_lap_bonus == 0
    assert rules.official_rules(2021).sprint_points == (3, 2, 1)
    assert len(rules.official_rules(2023).sprint_points) == 8
    assert rules.official_rules(2015).sprint_points == ()


def test_preset_keeps_real_sprints():
    r = rules.get_rules("p1991_2002", 2023)
    assert r.points[0] == 10 and r.sprint_points[0] == 8


def test_unknown_preset():
    with pytest.raises(KeyError):
        rules.get_rules("p1066", 2020)


@pytest.mark.parametrize("bad", [[], [10, -1], [5, 10], list(range(25, 0, -1))])
def test_invalid_custom_tables_rejected(bad):
    with pytest.raises(ValueError):
        rules.custom_rules(bad)


def test_valid_custom_table():
    assert rules.custom_rules([5, 5, 1]).points == (5.0, 5.0, 1.0)


# ---------------------------------------------------------------------------
# scoring.py
# ---------------------------------------------------------------------------
def test_basic_scoring_and_dnf():
    results = season([
        (1, "a", 1, None, 1.0), (1, "b", 2, None, 1.0), (1, "c", None, None, 1.0),
        (2, "b", 1, None, 1.0), (2, "a", 3, None, 1.0), (2, "c", 2, None, 1.0),
    ])
    table = scoring.score_season(results, SIMPLE).set_index("driver_id")
    assert table.loc["b", "points"] == 16 and table.loc["b", "position"] == 1
    assert table.loc["a", "points"] == 14
    assert table.loc["c", "points"] == 6     # DNF in race 1 scores nothing
    assert table.loc["a", "wins"] == 1


def test_quirk_multiplier_on_and_off():
    results = season([(1, "a", 1, None, 2.0), (1, "b", 2, None, 2.0)])
    assert scoring.score_season(results, SIMPLE).iloc[0]["points"] == 20
    assert scoring.score_season(results, SIMPLE, quirks=False).iloc[0]["points"] == 10


def test_fastest_lap_bonus_only_in_top_n():
    r = Rules("fl", (10, 6, 4), fastest_lap_bonus=1, fastest_lap_top=2)
    results = season([(1, "a", 1, None, 1.0), (1, "b", 2, 1, 1.0),        # b: fastest + top 2 -> +1
                      (2, "a", 1, None, 1.0), (2, "b", 3, 1, 1.0)])       # b: fastest but 3rd -> no bonus
    table = scoring.score_season(results, r).set_index("driver_id")
    assert table.loc["b", "points"] == 6 + 1 + 4


def test_sprint_points_added():
    r = Rules("s", (10, 6), sprint_points=(3, 2, 1))
    results = season([(1, "a", 1, None, 1.0), (1, "b", 2, None, 1.0)])
    sprints = pd.DataFrame({"driver_id": ["b", "a"], "finish_pos": [1, 2], "classified": [1, 1]})
    table = scoring.score_season(results, r, sprints).set_index("driver_id")
    assert table.loc["a", "points"] == 12 and table.loc["b", "points"] == 9


def test_best_n_drops_worst_scores():
    r = Rules("best2", (10, 6, 4), best_n=2)
    results = season([(1, "a", 1, None, 1.0), (2, "a", 3, None, 1.0), (3, "a", 2, None, 1.0)])
    assert scoring.score_season(results, r).iloc[0]["points"] == 16   # 10 + 6, the 4 is dropped


def test_countback_breaks_ties():
    # a and b both on 10 points; a has a win, b has none -> a ahead.
    r = Rules("t", (6, 5, 4))
    results = season([(1, "a", 1, None, 1.0), (1, "b", 2, None, 1.0),
                      (2, "b", 2, None, 1.0), (2, "a", 3, None, 1.0)])
    table = scoring.score_season(results, r)
    assert table["points"].tolist() == [10, 10]
    assert table["driver_id"].tolist() == ["a", "b"]


def test_identical_countback_earlier_best_result_wins():
    # c and d: one 3rd place each; d got it in round 1, c in round 2 -> d ahead.
    results = season([(1, "x", 1, None, 1.0), (1, "y", 2, None, 1.0), (1, "d", 3, None, 1.0),
                      (2, "x", 1, None, 1.0), (2, "y", 2, None, 1.0), (2, "c", 3, None, 1.0)])
    order = scoring.score_season(results, SIMPLE)["driver_id"].tolist()
    assert order.index("d") < order.index("c")


# ---------------------------------------------------------------------------
# Found by the outside (Codex) review: rank on exact totals, round only for display
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("factor", [1e-7, 1, 1e7])
def test_scaling_the_table_never_changes_the_order(factor):
    """Multiplying every value of a pure race table by a positive number must keep the same order."""
    import sqlite3
    from f1whatif import db
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    with sqlite3.connect(db.db_path()) as conn:
        for season in (2016, 2008, 1994):
            results, _ = scoring.load_season(conn, season)
            base = scoring.score_season(results, Rules("base", rules.PRESETS["p2010"].points))
            scaled = scoring.score_season(results, Rules("scaled", [p * factor for p in rules.PRESETS["p2010"].points]))
            assert scaled["driver_id"].tolist() == base["driver_id"].tolist(), (season, factor)
            if season == 2016:
                assert scaled.iloc[0]["driver_id"] == "rosberg"     # 385 vs 380 under the 2010 table


def test_tiny_differences_on_top_of_a_tie_still_count():
    """Second outside-review case: 1991-2002 table + 1e-9 x the 2010 table. Rosberg and Hamilton tie
    on the 1991-2002 part (136 each); the tiny extra (0.000000385 vs 0.000000380) must decide it."""
    import sqlite3
    from f1whatif import db
    if not db.db_path().exists():
        pytest.skip("data/f1.sqlite not found; run `make data` first")
    table = [a + 1e-9 * b for a, b in zip([10, 6, 4, 3, 2, 1, 0, 0, 0, 0], [25, 18, 15, 12, 10, 8, 6, 4, 2, 1])]
    with sqlite3.connect(db.db_path()) as conn:
        results, _ = scoring.load_season(conn, 2016)
    standings = scoring.score_season(results, Rules("tiny", table))
    assert standings.iloc[0]["driver_id"] == "rosberg"


def test_exact_totals_treat_decimals_as_written():
    """0.1 + 0.2 is not 0.3 in floating point; the exact totals must say they are equal."""
    totals = scoring.exact_totals(["a", "a", "b"], [0.1, 0.2, 0.3])
    assert totals["a"] == totals["b"]
