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

## Layout
- `src/f1whatif/` — data pipeline, scoring, and the three analyses
- `api/` — FastAPI app
- `dashboard/` — Streamlit pages (they only call the API)
- `tests/` — pytest tests
- `docs/` — design document, API docs, decision log

## Authors
- Cathy Liu 
- Ashley Huang