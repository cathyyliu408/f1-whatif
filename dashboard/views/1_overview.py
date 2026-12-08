"""Page 1: what the data is (descriptive only, no analysis)."""

import pandas as pd
import plotly.express as px
import streamlit as st

import api_client
import ui

#Every page starts the same way: a Calls object (it records the API URLs used) and a header.
calls = ui.Calls()
ui.header("F1 What-If Simulator", """
In Formula 1, drivers score points for where they finish in each race, and the driver with the most points
at the end of the season is champion. **How many points each place is worth has changed many times**
(8 for a win in 1950, 10 in 1991, 25 since 2010), and cars break down.
This site asks how much those two things decided the titles: **would the champion change under another
points system, under a slightly different one, or if cars had not broken down?**
""", kicker="Lights out · 1950–2026")
ui.starting_lights()

#One request: the API counts races, drivers and results per season (GET /data/summary), so this page
#stays fast however much data there is (it used to download all 25,873 rows in 26 pages).
summary = calls(api_client.summary)
status_table = calls(api_client.statuses)
per_season = pd.DataFrame(summary["per_season"])     #one row per season

#Four headline numbers side by side.
c1, c2, c3, c4 = st.columns(4)
c1.metric(f"Seasons ({summary['first_season']}–{summary['last_season']})", summary["seasons"])
c2.metric("Races", f"{summary['races']:,}")
c3.metric("Race results", f"{summary['results']:,}")
c4.metric("Drivers", f"{summary['drivers']:,}")

st.subheader("How big was each season?")
left, right = st.columns(2)              #two charts next to each other
with left:
    fig = px.bar(per_season, x="season", y="races", labels={"season": "Season", "races": "Races (count)"},
                 color_discrete_sequence=[ui.BLUE])
    ui.chart(fig, 340, "Races per season")
    ui.caption("the calendar grew from 7 races in 1950 to 23–24 in recent seasons, so a single race matters less now.")
with right:
    fig = px.line(per_season, x="season", y="drivers", markers=True,
                  labels={"season": "Season", "drivers": "Drivers who started a race (count)"},
                  color_discrete_sequence=[ui.ORANGE])
    ui.chart(fig, 340, "Drivers per season")
    ui.caption("the 1950s had many one-off entries (including the Indianapolis 500); since the 1990s about 20–35.")

st.subheader("How did races end?")
#Turn the per-season counts into shares: one column per category, each row divided by its total,
#then "melt" into long form (season, category, share), which Plotly's area chart expects.
shares = (pd.DataFrame(list(per_season["by_category"]), index=per_season["season"]).fillna(0)
          .reindex(columns=ui.CATEGORY_ORDER, fill_value=0))
shares.index.name = "season"
shares = shares.div(shares.sum(axis=1), axis=0).reset_index().melt(
    id_vars="season", var_name="category", value_name="share")
fig = px.area(shares, x="season", y="share", color="category", category_orders={"category": ui.CATEGORY_ORDER},
              color_discrete_map=ui.CATEGORY_COLORS,
              labels={"season": "Season", "share": "Share of all race results", "category": "How the race ended"})
ui.percent_axis(fig)
ui.chart(fig, 420, "How each race result ended, by season (share of results)")
ui.caption("mechanical failures (red) were about a third of all results until the 1990s and about 3% in the 2020s. "
           "The wider grey 'other' band from 2023 is a data limit: recent results often say only 'Retired'.")

st.subheader("Every world champion")
shown = ui.champions_wall(summary["per_season"])
#If the answer came from an older API without champion fields, drop it from the cache so a reload asks again.
if not api_client.forget_if_incomplete(api_client.summary, all(r.get("champion_name") for r in summary["per_season"])):
    st.caption("The champions will appear when you reload the page (the API was still updating).")
if shown:
    names = [r["champion_name"] for r in summary["per_season"] if r.get("champion_name")]
    #The highest number of titles, and every driver who has that many.
    top = max(names.count(n) for n in set(names))
    leaders = " and ".join(sorted(n for n in set(names) if names.count(n) == top))     #ties are shared
    st.caption(f"{shown} seasons, {len(set(names))} different champions; the most titles: {leaders} "
               f"({top}{' each' if ' and ' in leaders else ''}). Points are the official totals (before 1991 only a driver's best results "
               "counted). Hover a card for the full name.")

with st.expander("Every status and the category we gave it"):
    st.dataframe(pd.DataFrame(status_table), hide_index=True, height=300)
    st.caption("Categories come from our hand-reviewed status_map.csv. Only 'mechanical' failures are re-rolled "
               "by the luck simulator by default.")

calls.show()          #the "API calls used on this page" box
