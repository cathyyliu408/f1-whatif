"""Page 2: how the data got here (stages, live row counts, cleaning log, schema)."""

import pandas as pd
import plotly.express as px
import streamlit as st

import api_client
import ui

calls = ui.Calls()
ui.header("Pipeline", "From the Jolpica-F1 API to this page in six stages. The numbers are live from our database.", kicker="Pit lane · how the data gets here")

info = calls(api_client.pipeline)          #stages, row counts and cleaning log (GET /pipeline)
tables = calls(api_client.schema)          #every table and column (GET /schema)
counts = info["row_counts"]

c1, c2, c3 = st.columns(3)
c1.metric("Seasons", info["seasons"])
c2.metric("Data version", info["data_version"], help="Fingerprint of the raw download + status map. "
          "Saved Monte Carlo results are only used if they were computed on this version.")
c3.metric("Database built", info["built_at"][:10])

#The pipeline diagram, written in Graphviz's DOT language: boxes (nodes) joined by arrows (edges).
#rankdir=LR draws it left to right. The live row counts are filled into the labels.
st.graphviz_chart(f"""
digraph {{
  rankdir=LR; bgcolor="transparent";
  node [shape=box, style="rounded,filled", fillcolor="#1A1A20", color="#E8112D", penwidth=2,
        fontcolor="#F1F1F3", fontname="Helvetica"];
  edge [color="#A9A9B3", penwidth=1.5];
  acquire [label="1. Acquire\\nJolpica-F1 API\\n(cached JSON, rate-limited)"];
  clean   [label="2. Clean\\ntypes, duplicates,\\nstatus categories,\\nhalf-points races"];
  store   [label="3. Store\\nSQLite\\n{counts['results']:,} results\\n{counts['races']:,} races"];
  analyze [label="4. Analyze\\nre-scoring, robustness,\\nMonte Carlo\\n({counts['mc_cache']} saved answers)"];
  api     [label="5. API\\nFastAPI\\n(JSON)"];
  dash    [label="6. Dashboard\\nStreamlit\\n(this site)"];
  acquire -> clean -> store -> analyze -> api -> dash;
}}
""")
ui.caption("each stage only talks to the next one: this dashboard never reads the database; it asks the API.")

st.subheader("Rows in each table")
row_counts = pd.DataFrame({"table": list(counts), "rows": list(counts.values())})
#log_x below: a log scale, because table sizes range from about 10 rows to 26,000.
row_counts["label"] = [f"{n:,}" for n in row_counts["rows"]]          #25,873 rather than 25873
fig = px.bar(row_counts, x="rows", y="table", orientation="h", log_x=True, text="label",
             labels={"rows": "Rows (log scale)", "table": "Table"}, color_discrete_sequence=[ui.BLUE])
#Numbers just past the end of each bar and always horizontal. (Inside the bars, Plotly turned the numbers
#of the short bars sideways to make them fit.) The x axis gets room on the right for the longest label.
fig.update_traces(textposition="outside", textangle=0, cliponaxis=False)
fig.update_xaxes(range=[0, 5])                                       #10^0 = 1 to 10^5 = 100,000 rows
fig.update_yaxes(categoryorder="total ascending")
ui.chart(fig, 380)
ui.caption("results is the main table (one row per driver per race); the others describe or check it.")

st.subheader("Cleaning log")
log = pd.DataFrame(info["cleaning_log"])
log["rows_removed"] = log["rows_before"] - log["rows_after"]        #computed here, for readability
st.dataframe(log[["step", "table_name", "rows_before", "rows_after", "rows_removed", "note"]], hide_index=True)
st.caption("Row counts before and after every cleaning step, so nothing disappears silently.")

st.subheader("Tables and columns")
#One collapsible box per table, listing its columns and what they mean.
for table in tables:
    with st.expander(f"{table['table']} ({table['rows']:,} rows): {table['description']}"):
        st.dataframe(pd.DataFrame(table["columns"]), hide_index=True)

calls.show()          #the "API calls used on this page" box
