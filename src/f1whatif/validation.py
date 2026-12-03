"""Compare our standings (real rules) with Jolpica's official final standings.

Used by the API's /validate route. tests/test_validation.py checks the same
thing independently, so a bug here cannot hide a scoring error.
"""

from f1whatif import db, scoring
from f1whatif.rules import official_rules

FIRST_EXACT_SEASON = 1991


def compare_season(conn, season):
    """Return a dict: does our table match the official one, and where does it differ?

    Points are compared for every driver in the official table. Order is
    compared for the drivers Jolpica ranks (it leaves most 0-point drivers,
    and Schumacher 1997, unranked).
    """
    results, sprints = scoring.load_season(conn, season)
    ours = scoring.score_season(results, official_rules(season), sprints).set_index("driver_id")
    official = db.read_table(
        conn, "SELECT driver_id, position, points FROM official_standings WHERE season = ?", (season,)
    ).set_index("driver_id")

    differences = []
    for driver_id, row in official.iterrows():
        our_points = float(ours["points"].get(driver_id, 0.0))
        if abs(our_points - row["points"]) > 0.01:
            differences.append({"driver_id": driver_id, "problem": "points",
                                "official": float(row["points"]), "ours": our_points})

    ranked = official.dropna(subset=["position"]).sort_values("position").index.tolist()
    our_order = sorted(ranked, key=lambda d: ours.loc[d, "position"])
    for rank, (want, got) in enumerate(zip(ranked, our_order), start=1):
        if want != got:
            differences.append({"driver_id": want, "problem": "order",
                                "official": f"P{rank}", "ours": f"{got} is P{rank} in our table"})

    official_champion = ranked[0] if ranked else None
    return {
        "season": season,
        "match": not differences,
        "champion_official": official_champion,
        "champion_ours": scoring.champion(ours.reset_index()),
        "drivers_compared": len(official),
        "differences": differences,
    }
