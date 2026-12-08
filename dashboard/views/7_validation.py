"""Page 7: does our calculator reproduce the official standings?"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import api_client
import ui

calls = ui.Calls()
ui.header("Validation", """
Before trusting any what-if, we check the calculator on what really happened: **run with the real rules of each
season, does it give exactly the official final standings** (every driver's points, and the order)?
We check every season from 1991 on. Before 1991, dropped scores and shared drives make exact matching
impossible, so those seasons are marked approximate everywhere on this site.
""", kicker="Scrutineering · does it match?")

report = calls(api_client.validate)              #every season from 1991 (a saved answer)
seasons = pd.DataFrame(report["seasons"])        #one row per season checked

c1, c2, c3 = st.columns(3)
c1.metric("Seasons checked", report["seasons_checked"])
c2.metric("Seasons matching exactly", report["seasons_matching"])
c3.metric("Driver results compared", f"{seasons['drivers_compared'].sum():,}")
#A green or red banner, depending on whether every season matched.
if report["all_match"]:
    st.success(f"**Green flag:** all {report['seasons_checked']} seasons match the official standings: every "
               "driver's points and the full order, including tie-breaks.", icon="🟢")
else:
    st.error("**Red flag:** some seasons do not match; see the differences below.", icon="🚩")

#One bar per season; colour AND a ✓/✗ symbol show the result (never colour alone).
fig = go.Figure(go.Bar(x=seasons["season"], y=seasons["drivers_compared"],
                       marker_color=[ui.GREEN if m else ui.VERMILION for m in seasons["match"]],
                       text=["✓" if m else "✗" for m in seasons["match"]], textposition="outside",
                       hovertext=[f"{c}: official {o}, ours {u}" for c, o, u in
                                  zip(seasons["season"], seasons["champion_official"], seasons["champion_ours"])],
                       hoverinfo="text"))
fig.update_xaxes(title="Season")
fig.update_yaxes(title="Drivers compared (count)")
ui.chart(fig, 340)
ui.caption("one bar per season, green with ✓ = every driver's points and place match the official table "
           "(red with ✗ would mean a mismatch).")

#assign() adds columns: a readable result, and the number of differences instead of the full list.
table = seasons.assign(result=seasons["match"].map({True: "✓ match", False: "✗ differences"}),
                       differences=seasons["differences"].map(len))
st.dataframe(table[["season", "result", "champion_official", "champion_ours", "drivers_compared", "differences"]],
             hide_index=True, height=320)

#Details for any season that does not match (none today, so nothing is shown).
mismatched = [s for s in report["seasons"] if s["differences"]]
for s in mismatched:
    with st.expander(f"{s['season']}: {len(s['differences'])} differences"):
        st.dataframe(pd.DataFrame(s["differences"]), hide_index=True)

st.markdown("""
**Other checks** (automated tests, run with `make test`):
- Re-scoring with the real rules never changes a champion from 1991 on.
- Robustness with no change to the table (±0%) is 100% for every season.
- The luck simulator with nothing counted as bad luck gives the real champion 100% in every season, and its
  scores equal the main calculator's exactly; five random seeds agree within their 95% intervals.
""")

calls.show()          #the "API calls used on this page" box
