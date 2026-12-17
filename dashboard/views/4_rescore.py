"""Page 4: Analysis 1, what-if re-scoring and the flip finder."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import api_client
import ui

calls = ui.Calls()
ui.header("What-if re-scoring", """
Keep every race result exactly as it happened, but change **how many points each place is worth**.
Does the same driver still win the title?
""", kicker="Analysis 1 · re-scoring")

#Controls: season | points system | half/double-points toggle.
all_seasons = ui.seasons(calls)
c1, c2, c3 = st.columns([1, 2, 1])
with c1:
    season = ui.season_select(all_seasons, 2008, key="rescore_season")
presets = calls(api_client.rules)
#Preset name -> readable description for the dropdown ("|" joins the two dicts).
labels = {"official": "The real rules of that season"} | {r["name"]: r["description"] for r in presets}
with c2:
    mode = st.radio("Points system", ["Preset", "Make your own"], horizontal=True, key="rescore_mode")
    if mode == "Preset":
        preset = st.selectbox("Preset", list(labels), index=list(labels).index("p1991_2002"),
                              format_func=lambda k: labels[k], key="rescore_preset")
    else:
        text = st.text_input("Points for 1st, 2nd, 3rd, ... (comma-separated, never increasing, up to 20)",
                             "25, 18, 15, 12, 10, 8, 6, 4, 2, 1", key="rescore_points")
        fl = st.number_input("Bonus for the fastest lap (if finishing in the top 10)", 0, 10, 0, key="rescore_fl")
with c3:
    quirks = st.toggle("Half/double-points races", True, key="rescore_quirks",
                       help="A few races paid half points (stopped early) or double (2014 Abu Dhabi).")

#Ask the API to re-score the season: GET for a preset, POST for the visitor's own table.
if mode == "Preset":
    result = calls(api_client.rescore, season, preset, quirks)
else:
    #"25, 18, 15" -> [25.0, 18.0, 15.0]; semicolons are accepted too, empty pieces skipped.
    try:
        points = [float(p) for p in text.replace(";", ",").split(",") if p.strip()]
    except ValueError:
        st.error("**Red flag:** points must be numbers separated by commas, e.g. 10, 6, 4, 3, 2, 1", icon="🚩")
        st.stop()
    #The API checks the table (never increasing, 1-20 places, no negatives) and answers 422 if it is invalid.
    result = calls(api_client.rescore_custom, season, tuple(points), fl, 10, quirks)
    st.caption("Custom rules here have no sprint points.")

#driver_id -> name, from both tables.
names = {r["driver_id"]: r["driver_name"] for r in result["standings_new"] + result["standings_official"]}
official, new = result["champion_official"], result["champion_new"]

#The three headline numbers. delta_color="inverse" shows the "title changes hands" note in red.
m1, m2, m3 = st.columns(3)
m1.metric("Real champion", names[official])
m2.metric("Champion under these rules", names[new],
          delta="title changes hands" if result["champion_changed"] else "same champion",
          delta_color="inverse" if result["champion_changed"] else "off")
m3.metric("Kendall's tau, official top 10", f"{result['kendall_tau_top10']:.2f}",
          help="How similar the order of the official top 10 is under these rules: 1 = same order, 0 = unrelated.")
if result["approximate"]:
    st.warning(f"**Yellow flag:** {season} is before 1991: dropped scores and shared drives are not modelled, "
               "so this re-scoring is approximate.", icon="🟡")
for note in result["notes"]:
    if note.startswith("Seasons before"):
        continue                    #already shown as the yellow flag above
    if "Excluded" in note:          #Schumacher 1997: in F1 the black flag means disqualification
        st.info(f"**Black flag:** {note}", icon="🏴")
    else:
        st.info(note)

#Title race chart
st.subheader("The title race under these rules")
cum = pd.DataFrame(result["cumulative"])
cum["driver"] = [ui.name_with_mark(names[d], d == official) for d in cum["driver_id"]]
#Legend order = final points, highest first.
order = cum.groupby("driver")["cumulative_points"].max().sort_values(ascending=False).index.tolist()
fig = px.line(cum, x="round", y="cumulative_points", color="driver", markers=True, hover_data=["race_name"],
              category_orders={"driver": order}, color_discrete_map=ui.driver_colors(order),
              labels={"round": "Race (round number)", "cumulative_points": "Points so far",
                      "driver": "Driver", "race_name": "Race"})
ui.finish_line(fig, cum["round"].max())
ui.chart(fig, 460)
ui.caption("where the lines cross is where the lead changed; the gap at the finish (🏁) decides the title. "
           "The real champion is marked ★.")

#Standings, new vs official, styled like a timing tower: P1, P2, ... and the gap to the leader.
st.subheader("Standings: these rules vs official")
new_t = pd.DataFrame(result["standings_new"])[["position", "driver_id", "driver_name", "points", "wins"]]
off_t = pd.DataFrame(result["standings_official"])[["driver_id", "position", "points"]]
#Join the two tables by driver; the official columns get the suffix "_official".
table = new_t.merge(off_t, on="driver_id", how="left", suffixes=("", "_official"))
table["gap"] = ui.gap_to_leader(table["points"])
table["places_gained"] = table["position_official"] - table["position"]   #positive = better under these rules
table["driver_name"] = [ui.name_with_mark(n, d == official) for n, d in zip(table["driver_name"], table["driver_id"])]
table = table[["position", "driver_name", "points", "gap", "wins", "position_official", "points_official",
               "places_gained"]]
st.dataframe(table.head(20), hide_index=True,
             column_config={"position": st.column_config.NumberColumn("pos", format="P%d"),
                            "driver_name": "driver", "points": "points", "gap": "gap to leader",
                            "position_official": st.column_config.NumberColumn("official pos", format="P%d"),
                            "points_official": "official points",
                            "places_gained": st.column_config.NumberColumn("places gained", format="%+d")})
st.caption("Like a timing tower: P1 is the champion under these rules, and the gap shows how far behind each "
           "driver finished. Small gaps at the top are the titles a different points system could flip.")

#Flip grid
st.subheader("Which titles change hands? Every season × every preset")
include_old = st.toggle("Include seasons before 1991 (approximate)", False, key="flips_old")
#Collect one row per (season, preset): did the champion change? One saved API answer per preset.
grid = []
for name in [r["name"] for r in presets]:
    flips = calls(api_client.flips, name, quirks)
    api_client.forget_if_incomplete(api_client.flips, all("champion_new_name" in r for r in flips["seasons"]))
    for row in flips["seasons"]:
        grid.append(row | {"preset": name})
grid = pd.DataFrame(grid)
if not include_old:
    grid = grid[grid["season"] >= ui.FIRST_EXACT_SEASON]
#Reshape into a grid: one row per preset, one column per season, 1 = champion changed, 0 = same.
matrix = grid.pivot(index="preset", columns="season", values="champion_changed").astype(int)
#Names arrived in the API later than IDs; if an answer has no names (e.g. an old cached answer while
#the API is redeploying), show the driver ID instead of crashing.
for name_col, id_col in [("champion_new_name", "champion_new"), ("champion_official_name", "champion_official")]:
    grid[name_col] = grid[name_col].fillna(grid[id_col]) if name_col in grid else grid[id_col]
hover = grid.pivot(index="preset", columns="season", values="champion_new_name")
real = grid.pivot(index="preset", columns="season", values="champion_official_name")
#Hover text for every cell, e.g. "2008: Lewis Hamilton → Felipe Massa".
text = [[f"{s}: {real.loc[p, s]} → {hover.loc[p, s]}" if matrix.loc[p, s] else f"{s}: {real.loc[p, s]} (same)"
         for s in matrix.columns] for p in matrix.index]
#Heatmap: a coloured cell per (preset, season). xgap/ygap leave thin gaps between cells.
fig = go.Figure(go.Heatmap(z=matrix.values, x=matrix.columns, y=[labels[p] for p in matrix.index],
                           text=text, hoverinfo="text", colorscale=[[0, "#2A2A33"], [1, ui.VERMILION]],
                           showscale=False, xgap=2, ygap=2))
fig.update_xaxes(title="Season")
fig.update_yaxes(title="Points system")
ui.chart(fig, 330)
changed = grid[grid["champion_changed"].astype(bool)]
ui.caption(f"red = the champion changes, dark grey = same champion ({len(changed)} season–preset pairs shown). Hover a cell for the names. "
           "1994, 1999 and 2008 flip under several systems: those titles depended on the points table.")

calls.show()          #the "API calls used on this page" box
