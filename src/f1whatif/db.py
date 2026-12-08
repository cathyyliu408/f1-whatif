"""SQLite helpers: where the database lives, its tables, and simple read/write.

Everything that touches data/f1.sqlite goes through this file, so the table
definitions live in exactly one place (SCHEMA below).
"""

import os
import sqlite3
from pathlib import Path

import pandas as pd

DEFAULT_DB_PATH = "data/f1.sqlite"

#One CREATE TABLE per table. Column types are SQLite types:
#INTEGER, REAL (decimal number), TEXT. "NOT NULL" columns must always have a value; the others may be empty.
#PRIMARY KEY = the column(s) that identify a row; SQLite refuses two rows with the same key.
#Inside the SQL text, "--" starts a comment.
SCHEMA = """
CREATE TABLE seasons (
    season       INTEGER PRIMARY KEY,
    approximate  INTEGER NOT NULL      -- 1 = before 1991: re-scoring is approximate
);

CREATE TABLE races (
    season      INTEGER NOT NULL,
    round       INTEGER NOT NULL,
    race_name   TEXT NOT NULL,
    date        TEXT NOT NULL,         -- YYYY-MM-DD
    circuit_id  TEXT NOT NULL,
    PRIMARY KEY (season, round)
);

CREATE TABLE results (
    season            INTEGER NOT NULL,
    round             INTEGER NOT NULL,
    driver_id         TEXT NOT NULL,
    driver_name       TEXT NOT NULL,
    constructor_id    TEXT NOT NULL,
    car_number        INTEGER,         -- needed in the 1950s, when one driver could drive two cars in a race
    grid              INTEGER,
    position_text     TEXT NOT NULL,   -- "1".."n" if classified, else R / W / D
    finish_pos        INTEGER,         -- the number when classified, else NULL
    classified        INTEGER NOT NULL,-- 1 = classified finisher (scores points by position)
    points_official   REAL NOT NULL,
    laps              INTEGER,
    status            TEXT NOT NULL,
    status_category   TEXT NOT NULL,   -- finished / mechanical / driver_error / collision / other
    fastest_lap_rank  INTEGER          -- 1 = fastest lap of the race; NULL when not recorded
);

CREATE TABLE sprint_results (
    season           INTEGER NOT NULL,
    round            INTEGER NOT NULL,
    driver_id        TEXT NOT NULL,
    finish_pos       INTEGER,
    classified       INTEGER NOT NULL,
    points_official  REAL NOT NULL,
    status           TEXT NOT NULL
);

CREATE TABLE statuses (
    status    TEXT PRIMARY KEY,
    category  TEXT NOT NULL,
    count     INTEGER NOT NULL
);

CREATE TABLE race_flags (
    season      INTEGER NOT NULL,
    round       INTEGER NOT NULL,
    multiplier  REAL NOT NULL,         -- 0.5 = half points, 2.0 = double points
    note        TEXT,
    PRIMARY KEY (season, round)
);

CREATE TABLE official_standings (
    season     INTEGER NOT NULL,
    driver_id  TEXT NOT NULL,
    position   INTEGER,
    points     REAL NOT NULL,
    PRIMARY KEY (season, driver_id)
);

CREATE TABLE cleaning_log (
    step         TEXT NOT NULL,
    table_name   TEXT NOT NULL,
    rows_before  INTEGER NOT NULL,
    rows_after   INTEGER NOT NULL,
    note         TEXT,
    run_at       TEXT NOT NULL
);

CREATE TABLE mc_cache (
    key           TEXT PRIMARY KEY,
    data_version  TEXT NOT NULL,
    params_json   TEXT NOT NULL,
    result_json   TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- Indexes make "WHERE season = ?" and "WHERE driver_id = ?" fast for the API.
CREATE INDEX idx_results_season ON results(season);
CREATE INDEX idx_results_driver ON results(driver_id);
"""

#Plain-English description of each table and column, served by the API's /schema route.
SCHEMA_DOCS = {
    "seasons": ("One row per season.", {
        "season": "Year, e.g. 2021",
        "approximate": "1 if before 1991 (re-scoring is approximate: dropped scores and shared drives not modelled)",
    }),
    "races": ("One row per Grand Prix.", {
        "season": "Year", "round": "Race number within the season (1, 2, ...)",
        "race_name": "e.g. 'Monaco Grand Prix'", "date": "Race date, YYYY-MM-DD",
        "circuit_id": "Jolpica circuit id, e.g. 'monaco'",
    }),
    "results": ("One row per driver per race (Grand Prix only).", {
        "season": "Year", "round": "Race number",
        "driver_id": "Jolpica driver id, e.g. 'hamilton'", "driver_name": "Full name",
        "constructor_id": "Team id, e.g. 'mercedes'",
        "car_number": "Car number (empty for 6 early rows)",
        "grid": "Starting position (0 = pit lane)",
        "position_text": "Official result: a number if classified, else R (retired), W (withdrew) or D (disqualified)",
        "finish_pos": "Finishing position as a number; empty if not classified",
        "classified": "1 if classified (scores points by position), else 0",
        "points_official": "Points actually awarded in this race",
        "laps": "Laps completed", "status": "Jolpica status text, e.g. 'Engine', '+1 Lap'",
        "status_category": "finished / mechanical / driver_error / collision / other (from status_map.csv)",
        "fastest_lap_rank": "1 = fastest lap of the race; empty before 2004",
    }),
    "sprint_results": ("One row per driver per sprint race (2021 onward).", {
        "season": "Year", "round": "Round of the race weekend", "driver_id": "Driver id",
        "finish_pos": "Sprint finishing position; empty if not classified",
        "classified": "1 if classified", "points_official": "Sprint points awarded",
        "status": "Jolpica status text",
    }),
    "statuses": ("Every status text and the category we assigned it.", {
        "status": "Status text", "category": "finished / mechanical / driver_error / collision / other",
        "count": "Number of results with this status",
    }),
    "race_flags": ("Races that paid half or double points.", {
        "season": "Year", "round": "Race number",
        "multiplier": "0.5 = half points, 2.0 = double points", "note": "Short explanation",
    }),
    "official_standings": ("Official final driver standings (used only for validation).", {
        "season": "Year", "driver_id": "Driver id",
        "position": "Final championship position; empty if unranked (most 0-point drivers, Schumacher 1997)",
        "points": "Official final points",
    }),
    "cleaning_log": ("Row counts before and after every cleaning step.", {
        "step": "Cleaning step", "table_name": "Table affected", "rows_before": "Rows before the step",
        "rows_after": "Rows after the step", "note": "What the step did", "run_at": "When the database was built (UTC)",
    }),
    "mc_cache": ("Saved answers for default settings: Monte Carlo, validation, flips, robustness (`make precompute`).", {
        "key": "Cache key (analysis + parameters)", "data_version": "Data fingerprint the result was computed on",
        "params_json": "Parameters", "result_json": "Result", "created_at": "When computed",
    }),
    "meta": ("Facts about this build of the database.", {
        "key": "data_version / built_at / seasons", "value": "Its value",
    }),
}

#Every table, in the order create_schema() drops them.
TABLES = [
    "seasons", "races", "results", "sprint_results", "statuses", "race_flags",
    "official_standings", "cleaning_log", "mc_cache", "meta",
]


def db_path():
    """The database file: $DB_PATH if set, else data/f1.sqlite."""
    return Path(os.environ.get("DB_PATH", DEFAULT_DB_PATH))


def connect(path=None):
    """Open a connection to the database (creating the folder if needed)."""
    path = Path(path) if path else db_path()     #tests pass their own temporary file here
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path)


def create_schema(conn):
    """Drop every table and create them all again, empty."""
    for table in TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {table}")   #table names are our own constants, never user input
    conn.executescript(SCHEMA)                          #runs every CREATE statement in SCHEMA


def write_table(conn, table, df):
    """Append the rows of a DataFrame to an existing table (columns matched by name)."""
    df.to_sql(table, conn, if_exists="append", index=False)


def read_table(conn, query, params=()):
    """Run a SELECT and return the result as a DataFrame."""
    #Values are passed separately as params and fill the "?" placeholders in the query, so a value
    #from a web request can never change the SQL itself (this prevents SQL injection).
    return pd.read_sql_query(query, conn, params=params)
