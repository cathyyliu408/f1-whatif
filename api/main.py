"""F1 What-If API (FastAPI).

Start it with `make api`, then open http://localhost:8000/docs for interactive
documentation generated from this file. docs/api.md has an example request and
response for every route.

The dashboard gets ALL its data from these routes; it never reads the
database or runs the analyses itself.

Error behaviour (same for every route):
  422  a parameter has the wrong type or is out of range (FastAPI checks this
       automatically from the type hints below, and names the bad field)
  404  the season (or driver) does not exist in our data
  400  the request is valid but outside the project's scope, with a
       plain-English "detail" message (e.g. /validate for a season before 1991)
  503  the database file has not been built yet (run `make data`)
"""

import math
import sqlite3
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from f1whatif import db, rules, saved, validation
from f1whatif.analyses import rescore as rescore_analysis
from f1whatif.analyses import montecarlo as montecarlo_analysis
from f1whatif.analyses import robustness as robustness_analysis

#The names a user may pass as ?rules=... ; anything else is rejected with 422.
RulesName = Literal["official", "p1950s", "p1961_1990", "p1991_2002", "p2003_2009", "p2010"]

#The web application. Each @app.get / @app.post function below becomes one URL (a "route").
#FastAPI reads each function's parameters and type hints to check requests and to build /docs.
app = FastAPI(
    title="F1 What-If API",
    description=(
        "Every Formula 1 race result since 1950 (from Jolpica-F1), cleaned and stored in SQLite, "
        "plus analyses that re-score championships under different points systems. "
        "BIS 634 final project."
    ),
    version="1.0",
)


#---------------------------------------------------------------------------
#Database connection: one per request, closed afterwards
#---------------------------------------------------------------------------
def get_conn():
    """Give a route a database connection. Routes ask for it with conn=Depends(get_conn)."""
    path = db.db_path()
    if not path.exists():
        raise HTTPException(503, f"Database {path} not found. Run `make data` first.")
    #FastAPI can open the connection on one worker thread and run the route on another.
    #check_same_thread=False allows that; each request still has its own connection, used by one thread at a time.
    conn = sqlite3.connect(path, check_same_thread=False)
    try:
        yield conn            #the route runs here
    finally:
        conn.close()          #always closed afterwards, even if the route raised an error


def all_seasons(conn):
    """Every season in the database, oldest first."""
    return [s for (s,) in conn.execute("SELECT season FROM seasons ORDER BY season")]


def check_season(conn, season):
    """404 with a helpful message if the season is not in our data."""
    seasons = all_seasons(conn)
    if season not in seasons:
        raise HTTPException(404, f"Season {season} not found. Available: {seasons[0]}-{seasons[-1]}.")


def records(df):
    """DataFrame -> list of dicts that JSON can encode (NaN / missing -> null)."""
    #astype(object) turns NumPy numbers into plain Python ones, which JSON understands.
    rows = df.astype(object).to_dict("records")
    return [{k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in row.items()}
            for row in rows]


#---------------------------------------------------------------------------
#Response shapes (shown in /docs)
#Each class lists the fields of one JSON answer and their types. FastAPI checks every answer
#against its shape and shows the shapes in /docs.
#---------------------------------------------------------------------------
class Health(BaseModel):
    status: str


class Column(BaseModel):
    name: str
    type: str
    meaning: str


class Table(BaseModel):
    table: str
    description: str
    rows: int
    columns: list[Column]


class Pipeline(BaseModel):
    stages: list[str]
    data_version: str
    built_at: str
    seasons: str
    row_counts: dict[str, int]
    cleaning_log: list[dict[str, Any]]


class ResultsPage(BaseModel):
    total: int
    limit: int
    offset: int
    next_offset: int | None
    rows: list[dict[str, Any]]


class SeasonSummary(BaseModel):
    season: int
    races: int
    drivers: int
    results: int
    by_category: dict[str, int]
    champion_id: str | None = None          #the official world champion (from official_standings)
    champion_name: str | None = None
    champion_points: float | None = None
    champion_wins: int | None = None


class Summary(BaseModel):
    seasons: int
    first_season: int
    last_season: int
    races: int
    results: int
    drivers: int
    per_season: list[SeasonSummary]


class StatusRow(BaseModel):
    status: str
    category: str
    count: int


class RulesOut(BaseModel):
    name: str
    points: list[float]
    sprint_points: list[float]
    fastest_lap_bonus: int
    fastest_lap_top: int | None
    best_n: int | None
    description: str


class Difference(BaseModel):
    driver_id: str
    problem: str
    official: Any
    ours: Any


class SeasonValidation(BaseModel):
    season: int
    match: bool
    champion_official: str | None
    champion_ours: str
    drivers_compared: int
    differences: list[Difference]


class ValidationReport(BaseModel):
    seasons_checked: int
    seasons_matching: int
    all_match: bool
    seasons: list[SeasonValidation]


#---------------------------------------------------------------------------
#Routes
#---------------------------------------------------------------------------
#The home address (https://.../ with nothing after it) has no data of its own, so it sends the visitor
#to the interactive docs instead of answering "Not Found". include_in_schema=False keeps this
#convenience out of the route list in /docs.
@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/docs")          #the browser is told to open /docs instead


#tags group the routes into sections in /docs.
@app.get("/health", response_model=Health, tags=["meta"])
def health():
    """Is the API running? Returns {"status": "ok"}."""
    return {"status": "ok"}


@app.get("/schema", response_model=list[Table], tags=["data"])
def schema(conn=Depends(get_conn)):
    """Every table in the database: what it holds, how many rows, and each column's type and meaning."""
    out = []
    for table, (description, meanings) in db.SCHEMA_DOCS.items():
        #PRAGMA table_info asks SQLite for a table's columns: (index, name, type, ...).
        columns = [{"name": name, "type": ctype or "TEXT", "meaning": meanings.get(name, "")}
                   for _, name, ctype, *_ in conn.execute(f"PRAGMA table_info({table})")]
        rows = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        out.append({"table": table, "description": description, "rows": rows, "columns": columns})
    return out


@app.get("/pipeline", response_model=Pipeline, tags=["data"])
def pipeline(conn=Depends(get_conn)):
    """How the data got here: the pipeline stages, rows per table, and the cleaning log
    (row counts before and after every cleaning step)."""
    meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())     #{"data_version": ..., ...}
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in db.SCHEMA_DOCS}
    log = db.read_table(conn, "SELECT step, table_name, rows_before, rows_after, note FROM cleaning_log")
    return {
        "stages": ["acquire (Jolpica-F1 API, cached)", "clean", "store (SQLite)", "analyze", "API", "dashboard"],
        "data_version": meta.get("data_version", ""),
        "built_at": meta.get("built_at", ""),
        "seasons": meta.get("seasons", ""),
        "row_counts": counts,
        "cleaning_log": records(log),
    }


@app.get("/data/results", response_model=ResultsPage, tags=["data"])
def data_results(
    season: int | None = Query(None, description="Only this season, e.g. 2021", ge=1950),
    driver: str | None = Query(None, description="Only this driver_id, e.g. 'hamilton'"),
    limit: int = Query(100, description="Rows per page", ge=1, le=1000),
    offset: int = Query(0, description="Rows to skip (for paging)", ge=0),
    conn=Depends(get_conn),
):
    """Cleaned race results, one row per driver per race, ordered by season, round and finishing position.
    Paginated: use `next_offset` to fetch the next page (null on the last page)."""
    #Query(...) above: FastAPI rejects a limit over 1000 or a negative offset with 422 before we get here.
    if season is not None:
        check_season(conn, season)
    #Build the WHERE part from the filters that were given. Values go in params (the "?" slots),
    #never into the SQL text itself.
    where, params = [], []
    if season is not None:
        where.append("season = ?")
        params.append(season)
    if driver is not None:
        if not conn.execute("SELECT 1 FROM results WHERE driver_id = ? LIMIT 1", (driver,)).fetchone():
            raise HTTPException(404, f"Driver '{driver}' not found. Use a driver_id such as 'hamilton'.")
        where.append("driver_id = ?")
        params.append(driver)
    clause = f"WHERE {' AND '.join(where)}" if where else ""

    total = conn.execute(f"SELECT COUNT(*) FROM results {clause}", params).fetchone()[0]
    #"finish_pos IS NULL" sorts classified finishers first, then the drivers who did not finish.
    rows = db.read_table(
        conn,
        f"SELECT * FROM results {clause} ORDER BY season, round, finish_pos IS NULL, finish_pos LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    next_offset = offset + limit if offset + limit < total else None     #None = this was the last page
    return {"total": total, "limit": limit, "offset": offset, "next_offset": next_offset, "rows": records(rows)}


@app.get("/data/summary", response_model=Summary, tags=["data"])
def data_summary(conn=Depends(get_conn)):
    """Counts for the whole dataset and for each season: races, drivers, results, how results ended
    (by status category), and the official champion (name, points, wins). The database does the counting, so this is one small answer however many
    rows there are: the dashboard's Overview uses it instead of downloading every result."""
    #Whole dataset: seasons, first and last season, races (a race = season + round), results, drivers.
    totals = conn.execute("SELECT COUNT(DISTINCT season), MIN(season), MAX(season), "
                          "COUNT(DISTINCT season || '-' || round), COUNT(*), COUNT(DISTINCT driver_id) "
                          "FROM results").fetchone()
    #Per season: one dict each, keyed by season so the loops below can fill them in.
    per_season = {season: {"season": season, "races": races, "drivers": drivers, "results": n, "by_category": {}}
                  for season, races, drivers, n in conn.execute(
                      "SELECT season, COUNT(DISTINCT round), COUNT(DISTINCT driver_id), COUNT(*) "
                      "FROM results GROUP BY season ORDER BY season")}
    #How results ended, per season, e.g. {"finished": 300, "mechanical": 40, ...}.
    for season, category, n in conn.execute(
            "SELECT season, status_category, COUNT(*) FROM results GROUP BY season, status_category"):
        per_season[season]["by_category"][category] = n
    #The official champion of each season, with their points and race wins (for the Overview's champions wall).
    for season, driver_id, name, points, wins in conn.execute(
            "SELECT o.season, o.driver_id, "
            "  (SELECT r.driver_name FROM results r WHERE r.season = o.season AND r.driver_id = o.driver_id LIMIT 1), "
            "  o.points, "
            "  (SELECT COUNT(*) FROM results r WHERE r.season = o.season AND r.driver_id = o.driver_id "
            "     AND r.classified = 1 AND r.finish_pos = 1) "
            "FROM official_standings o WHERE o.position = 1"):
        if season in per_season:
            per_season[season] |= {"champion_id": driver_id, "champion_name": name,
                                   "champion_points": points, "champion_wins": wins}
    #Pair the six totals with their names, then add the per-season list.
    keys = ["seasons", "first_season", "last_season", "races", "results", "drivers"]
    return dict(zip(keys, totals)) | {"per_season": list(per_season.values())}


@app.get("/statuses", response_model=list[StatusRow], tags=["data"])
def statuses(conn=Depends(get_conn)):
    """Every status text (why a car finished or stopped) and the category we gave it.
    Only 'mechanical' failures are re-rolled by the luck simulator."""
    return records(db.read_table(conn, "SELECT status, category, count FROM statuses ORDER BY count DESC"))


@app.get("/rules", response_model=list[RulesOut], tags=["data"])
def list_rules(
    season: int | None = Query(None, description="Also show the official rules of this season"),
    conn=Depends(get_conn),
):
    """All points-system presets. With `season`, the list also includes that season's official rules."""
    out = [r.to_dict() for r in rules.PRESETS.values()]
    if season is not None:
        check_season(conn, season)
        out.append(rules.official_rules(season).to_dict())
    return out


@app.get("/validate", response_model=ValidationReport, tags=["validation"])
def validate(
    season: int | None = Query(None, description="One season (1991 or later); omit for all of 1991 onward"),
    conn=Depends(get_conn),
):
    """Does our calculator, run with the real rules, reproduce the official final standings?
    Checks every driver's points and the order of ranked drivers."""
    first = validation.FIRST_EXACT_SEASON
    if season is not None:
        check_season(conn, season)
        if season < first:
            raise HTTPException(
                400, f"Validation covers {first} onward. Before {first}, dropped scores and shared drives "
                     f"are not modeled, so {season} is re-scored only approximately.")
        return saved.validation_report(conn, [season])  #one season: fast enough to compute now
    return saved.answer(conn, "validate")            #every season: saved in advance (see saved.py)


#---------------------------------------------------------------------------
#Analysis 1: re-scoring and the flip finder
#---------------------------------------------------------------------------
#One row of a championship table.
class StandingRow(BaseModel):
    position: int
    driver_id: str
    driver_name: str
    points: float
    wins: int | None = None


class CumulativePoint(BaseModel):
    round: int
    race_name: str
    driver_id: str
    cumulative_points: float


class RescoreResult(BaseModel):
    season: int
    rules: RulesOut
    quirks: bool
    approximate: bool
    champion_official: str
    champion_new: str
    champion_changed: bool
    kendall_tau_top10: float
    standings_new: list[StandingRow]
    standings_official: list[StandingRow]
    notes: list[str]
    cumulative: list[CumulativePoint]


class FlipRow(BaseModel):
    season: int
    approximate: bool
    champion_official: str
    champion_new: str
    champion_official_name: str
    champion_new_name: str
    champion_changed: bool
    kendall_tau_top10: float


class FlipsResult(BaseModel):
    rules: str
    quirks: bool
    seasons_checked: int
    flips_count: int
    flips_count_exact: int
    seasons: list[FlipRow]


class CustomRules(BaseModel):
    """A user-defined points system (e.g. from the dashboard sliders)."""
    points: list[float] = Field(..., description="Points for 1st, 2nd, 3rd, ... (1-20 values, never increasing)",
                                examples=[[25, 18, 15, 12, 10, 8, 6, 4, 2, 1]])
    sprint_points: list[float] = Field([], description="Sprint points for 1st, 2nd, ... (empty = none)")
    fastest_lap_bonus: int = Field(0, ge=0, description="Extra points for the fastest lap")
    fastest_lap_top: int | None = Field(10, description="Fastest-lap bonus only if finishing in this top N")
    best_n: int | None = Field(None, ge=1, description="Count only each driver's best N races (null = all)")


#The JSON body of POST /analysis/rescore.
class RescoreRequest(BaseModel):
    season: int = Field(..., examples=[2008])
    rules: CustomRules
    quirks: bool = True


def run_rescore(conn, season, rules_obj, quirks):
    """Shared by the GET and POST routes: 404 for an unknown season, else re-score it."""
    check_season(conn, season)
    return rescore_analysis.rescore(conn, season, rules_obj, quirks)


@app.get("/analysis/rescore", response_model=RescoreResult, tags=["analysis"])
def rescore_get(
    season: int = Query(..., description="Season to re-score, e.g. 2008"),
    rules_name: RulesName = Query("official", alias="rules", description="Points system preset"),
    quirks: bool = Query(True, description="Apply half/double-points races (true) or treat all races alike"),
    conn=Depends(get_conn),
):
    """Re-score one season under a preset points system and compare with the official result:
    new vs official standings, whether the champion changes, Kendall's tau for the official top 10,
    and cumulative points race by race (for the title-race chart)."""
    #alias="rules": the URL says ?rules=..., but in Python the variable is rules_name (rules is a module).
    return run_rescore(conn, season, rules.get_rules(rules_name, season), quirks)


@app.post("/analysis/rescore", response_model=RescoreResult, tags=["analysis"])
def rescore_post(body: RescoreRequest, conn=Depends(get_conn)):
    """Same as GET, but with your own points table in the JSON body.
    Invalid tables (negative, increasing, more than 20 positions) return 422."""
    try:
        #model_dump() turns the request's rules into a dict; ** passes its fields as arguments.
        custom = rules.custom_rules(**body.rules.model_dump())
    except ValueError as error:                  #e.g. points that increase: tell the user why
        raise HTTPException(422, f"Invalid points table: {error}")
    return run_rescore(conn, body.season, custom, body.quirks)


@app.get("/analysis/flips", response_model=FlipsResult, tags=["analysis"])
def flips(
    rules_name: RulesName = Query("p2010", alias="rules", description="Points system to apply to every season"),
    quirks: bool = Query(True, description="Apply half/double-points races"),
    conn=Depends(get_conn),
):
    """Re-score every season under one points system and list where the champion changes.
    `flips_count_exact` counts only 1991 onward (earlier seasons are approximate)."""
    return saved.answer(conn, "flips", rules_name=rules_name, quirks=quirks)   #saved in advance (see saved.py)


#---------------------------------------------------------------------------
#Analysis 2: title robustness (sensitivity analysis)
#---------------------------------------------------------------------------
class SeasonRobustness(BaseModel):
    season: int
    approximate: bool
    champion_reference: str
    champion_name: str
    robustness: float
    title_share: dict[str, float]
    driver_names: dict[str, str]


class CurvePoint(BaseModel):
    delta: float
    robustness: float


class RobustnessResult(BaseModel):
    rules: str
    quirks: bool
    delta: float
    k: int
    seed: int
    seasons: list[SeasonRobustness]
    curve: list[CurvePoint] | None


@app.get("/analysis/robustness", response_model=RobustnessResult, tags=["analysis"])
def robustness(
    season: int | None = Query(None, description="One season; omit for every season"),
    delta: float = Query(0.2, ge=0, le=0.5, description="Max relative change per position (0.2 = up to +/-20%)"),
    k: int = Query(1000, ge=1, le=10000, description="Number of random nearby points tables"),
    seed: int = Query(42, ge=0, description="Random seed, 0 or more (same seed = same result)"),
    curve: bool = Query(False, description="Also return robustness for delta = 0, 0.05, ..., 0.5 (needs season)"),
    rules_name: RulesName = Query("official", alias="rules", description="Points table to perturb"),
    quirks: bool = Query(True, description="Apply half/double-points races"),
    conn=Depends(get_conn),
):
    """How safe was each title? Makes K random points tables near the chosen one (each position's
    points times 1 + e, e ~ Uniform(-delta, delta), then re-sorted so a higher place is never worth
    less) and reports the share of tables in which the champion under the unchanged table still wins.
    delta = 0 always gives 1.0."""
    if curve and season is None:
        raise HTTPException(400, "curve=true needs a season, e.g. /analysis/robustness?season=2008&curve=true")
    if season is not None:
        #One season: quick enough to compute every time.
        check_season(conn, season)
        rows = [robustness_analysis.season_robustness(conn, season, rules.get_rules(rules_name, season),
                                                      delta, k, seed, quirks)]
    else:
        #Every season: the dashboard's settings are saved in advance; others are remembered (see saved.py).
        rows = saved.answer(conn, "robustness", rules_name=rules_name, delta=delta, k=k, seed=seed, quirks=quirks)
    curve_points = None
    if curve:
        curve_points = robustness_analysis.robustness_curve(conn, season, rules.get_rules(rules_name, season),
                                                            k, seed, quirks)
    return {"rules": rules_name, "quirks": quirks, "delta": delta, "k": k, "seed": seed,
            "seasons": rows, "curve": curve_points}


#---------------------------------------------------------------------------
#Analysis 3: Monte Carlo luck simulator
#---------------------------------------------------------------------------
#What may count as bad luck (?luck=... can be repeated). "none" = nothing is re-rolled.
LuckName = Literal["mechanical", "collision", "driver_error", "other", "none"]
MethodName = Literal["bootstrap", "median"]


#One driver's line in the luck simulator's answer.
class DriverProbability(BaseModel):
    driver_id: str
    driver_name: str
    probability: float
    ci_low: float
    ci_high: float
    actual_points: float
    mean_points: float
    points_lost_to_bad_luck: float
    rerolled_results: int


class Reroll(BaseModel):
    round: int
    driver_id: str
    status: str


class Histogram(BaseModel):
    bin_edges: list[float]
    counts: dict[str, list[int]]
    actual_points: dict[str, float]


class MonteCarloResult(BaseModel):
    season: int
    rules: str
    luck: list[str]
    method: str
    n: int
    seed: int
    champion_official: str
    champion_official_name: str
    luck_index: float
    rerolled_results: int
    rerolled_with_teammate: int
    not_rerolled: int
    rerolls: list[Reroll]
    drivers: list[DriverProbability]
    histogram: Histogram
    from_cache: bool


class ConvergenceDriver(BaseModel):
    driver_id: str
    driver_name: str
    estimates: list[float]


class ConvergenceResult(BaseModel):
    season: int
    seed: int
    ns: list[int]
    drivers: list[ConvergenceDriver]


def check_montecarlo_season(conn, season):
    """Turn the two possible season problems into the right HTTP errors."""
    check_season(conn, season)                                     #404 if unknown
    try:
        montecarlo_analysis.check_season(conn, season)             #400 if before 1991
    except montecarlo_analysis.OutOfScope as e:
        raise HTTPException(400, str(e))


@app.get("/analysis/montecarlo", response_model=MonteCarloResult, tags=["analysis"])
def montecarlo(
    season: int = Query(..., description="Season, 1991 or later"),
    rules_name: RulesName = Query("official", alias="rules", description="Points system used to score each simulation"),
    luck: list[LuckName] = Query(["mechanical"], description="What counts as bad luck (repeat to combine, "
                                                                  "e.g. luck=mechanical&luck=collision; 'none' = nothing)"),
    method: MethodName = Query("bootstrap", description="bootstrap = random draw from the driver's own finishes; "
                                                         "median = their middle finish"),
    n: int = Query(10000, ge=100, le=20000, description="Number of simulated seasons"),
    seed: int = Query(42, ge=0, description="Random seed, 0 or more (same seed = same result)"),
    conn=Depends(get_conn),
):
    """If cars had not broken down, who would have won? Each result lost to bad luck (not classified,
    status in `luck`) is replaced by a finish drawn from that driver's own finishes that season
    (fewer than 3: the teammate's too); everyone behind moves down one place. Repeated n times.
    luck_index = the real champion's share of simulated titles. The default settings are precomputed
    (`make precompute`), so they return instantly with from_cache = true."""
    check_montecarlo_season(conn, season)
    #Remove "none" and duplicates; sorted so the same choice always gives the same cache key.
    chosen = sorted(set(luck) - {"none"})
    return montecarlo_analysis.simulate_cached(conn, season, rules_name, chosen, method, n, seed)


@app.get("/analysis/montecarlo/convergence", response_model=ConvergenceResult, tags=["analysis"])
def montecarlo_convergence(
    season: int = Query(..., description="Season, 1991 or later"),
    seed: int = Query(42, ge=0, description="Random seed, 0 or more"),
    rules_name: RulesName = Query("official", alias="rules", description="Points system (as in /analysis/montecarlo)"),
    luck: list[LuckName] = Query(["mechanical"], description="What counts as bad luck (as in /analysis/montecarlo)"),
    method: MethodName = Query("bootstrap", description="Replacement finish (as in /analysis/montecarlo)"),
    conn=Depends(get_conn),
):
    """Do we run enough simulations? The title probability of the top 3 drivers after the first
    100, 200, 500, ..., 10,000 simulations of one run with these settings (same settings and seed as
    /analysis/montecarlo, so the last point equals its answer at n = 10,000). The lines should flatten out."""
    check_montecarlo_season(conn, season)
    chosen = sorted(set(luck) - {"none"})
    return montecarlo_analysis.convergence(conn, season, seed, rules_name, chosen, method)
