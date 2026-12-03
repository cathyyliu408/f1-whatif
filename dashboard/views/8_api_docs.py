"""Page 8: how to call the API yourself."""

import streamlit as st

import api_client
import ui

calls = ui.Calls()
ui.header("API docs", f"""
Everything on this site comes from our API, and you can call it yourself: paste any example below into a browser,
or use `curl` / Python `requests`. Interactive docs (try every route with a form):
**[{api_client.API_URL}/docs]({api_client.API_URL}/docs)**. Full reference with example answers: `docs/api.md`.
""", kicker="Telemetry · the API")

ROUTES = [
    ("Data", "/health", {}, "Is the API running?"),
    ("Data", "/schema", {}, "Every table and column, with its meaning"),
    ("Data", "/pipeline", {}, "Rows per table and the cleaning log"),
    ("Data", "/data/results", {"season": 2008, "driver": "hamilton", "limit": 5},
     "Cleaned results, filtered and paginated (limit up to 1000, then use next_offset)"),
    ("Data", "/statuses", {}, "Every status text and its category"),
    ("Data", "/rules", {"season": 2008}, "The points-system presets (+ that season's real rules)"),
    ("Checks", "/validate", {"season": 2008}, "Our standings vs the official ones (1991 on; omit season for all)"),
    ("Analysis", "/analysis/rescore", {"season": 2008, "rules": "p1991_2002"},
     "Re-score one season under another points system"),
    ("Analysis", "/analysis/flips", {"rules": "p2010"}, "Every season under one system: where does the title change?"),
    ("Analysis", "/analysis/robustness", {"season": 2008, "delta": 0.2, "curve": True},
     "Share of nearby points tables in which the champion still wins (omit season for all)"),
    ("Analysis", "/analysis/montecarlo", {"season": 2008, "luck": ["mechanical", "collision"], "n": 2000},
     "Title chances if bad luck is re-rolled (1991 on)"),
    ("Analysis", "/analysis/montecarlo/convergence", {"season": 2008},
     "Title chance after 100, 200, ..., 10,000 simulations"),
]

for section in ["Data", "Checks", "Analysis"]:
    st.subheader(section)
    for _, path, params, what in [r for r in ROUTES if r[0] == section]:
        st.markdown(f"**GET `{path}`**: {what}")
        st.code(api_client.url_for(path, params), language=None)

st.markdown("**POST `/analysis/rescore`**: re-score with your own points table (JSON body)")
st.code(f"""curl -X POST {api_client.API_URL}/analysis/rescore \\
  -H "Content-Type: application/json" \\
  -d '{{"season": 2008, "rules": {{"points": [10, 6, 4, 3, 2, 1]}}}}'""", language="bash")

st.markdown("**From Python**")
st.code(f"""import requests
r = requests.get("{api_client.API_URL}/analysis/montecarlo", params={{"season": 2008}})
print(r.json()["luck_index"])""", language="python")

st.subheader("Errors")
st.markdown("""
| Status | When | Example |
|---|---|---|
| 422 | A parameter has the wrong type or is out of range (the answer names the field) | `?season=abc`, `?n=5` |
| 404 | The season or driver is not in our data | `?season=2099` |
| 400 | Valid, but outside what the analysis covers (plain-English `detail`) | `/analysis/montecarlo?season=1988` |
| 503 | The database has not been built yet (`make data`) | |
""")

st.subheader("Try one")
labels = [api_client.url_for(p, q) for _, p, q, _ in ROUTES]
choice = st.selectbox("Example request", labels, index=labels.index(api_client.url_for("/analysis/rescore",
                                                                                       ROUTES[7][2])))
if st.button("Send request", type="primary"):
    path, params = next((p, q) for _, p, q, _ in ROUTES if api_client.url_for(p, q) == choice)
    data = calls(api_client.get, path, params)
    st.json(data, expanded=1)

calls.show()
