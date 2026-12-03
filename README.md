# F1 What-If Simulator

BIS 634 final project. We re-score every Formula 1 championship since 1950 under
different points systems, test how robust each title is to small rule changes, and
simulate away mechanical failures to see how much luck decided each title.

Stack: Python, SQLite, FastAPI (API), Streamlit (dashboard), pytest (tests).
Data: [Jolpica-F1](https://github.com/jolpica/jolpica-f1) (CC BY-NC-SA 4.0).

## Setup
    python3 -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt

## Run
    make data        # download + clean everything into data/f1.sqlite
    make api         # start the API at http://localhost:8000 (docs at /docs)
    make dashboard   # start the dashboard (needs the API running)
    make test        # run all tests

## API
`make api` starts it at http://localhost:8000. Open http://localhost:8000/docs to try every
route in the browser. Full reference with examples: [docs/api.md](docs/api.md).

| Route | Returns |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `GET /schema` | every table and column with its type and meaning |
| `GET /pipeline` | row counts per table + the cleaning log |
| `GET /data/results` | cleaned results; filter by `season`, `driver`; paginated with `limit`, `offset` |
| `GET /statuses` | each status text and its category |
| `GET /rules` | the points-system presets |
| `GET /validate` | our standings vs the official ones, 1991 onward |

## Data
Source: every Formula 1 race result 1950–2025 from the Jolpica-F1 API.
`make data` downloads it (cached in `data/raw/`, not committed) and builds
`data/f1.sqlite` (committed), with these tables:

| Table | What it holds |
|---|---|
| results | one row per driver per race: position, points, status, status category |
| races | season, round, name, date, circuit |
| sprint_results | sprint races, 2021 onward |
| official_standings | official final standings (used only for validation) |
| statuses | every status text and its category (from `src/f1whatif/status_map.csv`) |
| race_flags | races that paid half or double points |
| seasons | each season; before 1991 marked approximate |
| cleaning_log | row counts before and after every cleaning step |

To browse it, open `data/f1.sqlite` with the VS Code "SQLite Viewer" extension.

## Layout
- `src/f1whatif/` — data pipeline, scoring, and the three analyses
- `api/` — FastAPI app
- `dashboard/` — Streamlit pages (they only call the API)
- `tests/` — pytest tests
- `docs/` — design document, API docs, decision log

## Authors
- Cathy Liu 
- Ashley Huang
