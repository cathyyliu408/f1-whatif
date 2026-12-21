# F1 What-If Simulator

BIS 634 final project. We re-score every Formula 1 championship since 1950 under
different points systems, test how robust each title is to small rule changes, and
simulate away mechanical failures to see how much luck decided each title.

Stack: Python, SQLite, FastAPI (API), Streamlit (dashboard), pytest (tests).
Data: [Jolpica-F1](https://github.com/jolpica/jolpica-f1) (CC BY-NC-SA 4.0).

## Final report
The full design document is in [docs/design.md](docs/report.md). It covers the data
pipeline, the analyses, the API, the dashboard, scalability, limitations, and
screenshots of every page (images in [docs/screenshots/](docs/screenshots/)).

## Live site
Hosting setup is in [docs/deploy.md](docs/deploy.md) (API on Render, dashboard on Streamlit Community Cloud).
- Dashboard: https://f1-whatif-bis634.streamlit.app
- API: https://f1-whatif-api.onrender.com (interactive docs at [/docs](https://f1-whatif-api.onrender.com/docs))

Both run on free plans that sleep when unused: the first visit can take about a minute to wake up.

## Setup
    python3 -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt

## Run
    make data        # download + clean everything into data/f1.sqlite
    make api         # start the API at http://localhost:8000 (docs at /docs)
    make dashboard   # start the dashboard (needs the API running)
    make test        # run all tests
    make benchmark   # time the pipeline at 2N and 10N -> docs/scalability_benchmark.md

## API
`make api` starts it at http://localhost:8000. Open http://localhost:8000/docs to try every
route in the browser. Full reference with examples: [docs/api.md](docs/api.md).

| Route | Returns |
|---|---|
| `GET /` | redirects to the interactive docs (`/docs`) |
| `GET /health` | `{"status": "ok"}` |
| `GET /schema` | every table and column with its type and meaning |
| `GET /pipeline` | row counts per table + the cleaning log |
| `GET /data/results` | cleaned results; filter by `season`, `driver`; paginated with `limit`, `offset` |
| `GET /data/summary` | counts per season (races, drivers, results, how races ended) in one answer |
| `GET /statuses` | each status text and its category |
| `GET /rules` | the points-system presets |
| `GET /validate` | our standings vs the official ones, 1991 onward |
| `GET /analysis/rescore` (+ `POST`) | one season re-scored under a preset (or your own table) |
| `GET /analysis/flips` | every season under one points system: where the title changes |
| `GET /analysis/robustness` | share of nearby points tables in which the champion still wins |
| `GET /analysis/montecarlo` | title chances if bad luck is re-rolled (1991 on) |
| `GET /analysis/montecarlo/convergence` | the estimate after 100 … 10,000 simulations |

## Dashboard
Start the API first (`make api`), then in a second terminal `make dashboard`; it opens at
http://localhost:8501. Every number on it comes from the API through `dashboard/api_client.py`:
the dashboard never reads the database or runs the analyses itself, and each page lists the exact
API URLs it used in an expander at the bottom.

| Page | What you can do |
|---|---|
| Overview | races, drivers and how races ended, every world champion, 1950–2026 |
| Pipeline | the six stages, live row counts, the cleaning log, every table and column |
| Data explorer | filter results by season and driver, download as CSV |
| What-if re-scoring | re-score a season under a preset or your own points table; title-race chart; flip grid |
| Title robustness | ±delta slider; robustness of every season; robustness curve for one season |
| Luck simulator | choose what counts as bad luck, method, N, seed; title chances with 95% intervals, histogram, convergence |
| Validation | our standings vs the official ones, 1991–2026 |
| API docs | copyable example requests, and a "try it" button |
| About and limitations | assumptions, data limits, credits |

To point the dashboard at an API running somewhere else: `API_URL=https://... make dashboard`
(the hosted dashboard sets `API_URL` in its Streamlit secrets instead).

## Data
Source: every Formula 1 race result 1950–2026 from the Jolpica-F1 API.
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
| mc_cache | saved answers for the dashboard's default settings: Monte Carlo, flips, robustness, validation (`make precompute`) |
| meta | the data version (a fingerprint of the raw data), build time, and seasons covered |

To browse it, open `data/f1.sqlite` with the VS Code "SQLite Viewer" extension.

## Data license
The race data come from the [Jolpica-F1 API](https://github.com/jolpica/jolpica-f1) and are used under
the [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International license](https://creativecommons.org/licenses/by-nc-sa/4.0/)
(CC BY-NC-SA 4.0). `data/f1.sqlite` is an adapted version of that data, and we share it under the same license.

Changes we made to the original data:
- flattened the JSON responses into tables and converted text to numbers
- grouped the 136 status texts into five categories (`src/f1whatif/status_map.csv`)
- marked which results were classified, and treated 4 disqualified results that had a numeric position as non-finishers
- flagged the 7 races that paid half or double points
- added our own tables: the cleaning log and saved analysis results

This is a non-commercial student project. Formula 1 is a trademark of Formula One Licensing B.V.;
this project is not affiliated with Formula 1.

## Layout
- `src/f1whatif/` — data pipeline, scoring, and the three analyses
- `api/` — FastAPI app
- `dashboard/` — Streamlit app: `app.py` (menu), `views/` (one file per page), `api_client.py` (the only way it gets data)
- `tests/` — pytest tests
- `scripts/benchmark_scaling.py` — scalability benchmark (results in `docs/scalability_benchmark.md`)
- `docs/` — final design document (`design.md`) and its screenshots, API docs, hosting notes, scalability benchmark

## Authors
- Cathy Liu 
- Ashley Huang
