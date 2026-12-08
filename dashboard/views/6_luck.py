"""Page 6: Analysis 3, the Monte Carlo luck simulator."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import api_client
import ui

calls = ui.Calls()
ui.header("Luck simulator", """
**If cars had not broken down, who would have won?** Every result lost to bad luck (by default: a mechanical
failure, and the driver was not classified) is replaced by a finish drawn at random from that driver's own
finishes that season; everyone behind moves down one place. We simulate the season thousands of times and count
the champions. **Luck index = how often the real champion still wins** (low = a lucky title). From 1991 on.
""", kicker="Analysis 3 · Monte Carlo")

seasons = [s for s in ui.seasons(calls) if s >= ui.FIRST_EXACT_SEASON]     #the simulator covers 1991 on
presets = calls(api_client.rules)
labels = {"official": "The real rules of that season"} | {r["name"]: r["description"] for r in presets}

#A form: changing the controls does nothing until "Run simulation" is pressed, so a big simulation
#is not started after every single click.
with st.form("luck_form"):
    c1, c2, c3 = st.columns(3)
    with c1:
        season = ui.season_select(seasons, 2008, key="luck_season")
        rules = st.selectbox("Points system", list(labels), format_func=lambda k: labels[k], key="luck_rules")
    with c2:
        st.markdown("**What counts as bad luck**")
        #One checkbox per category; luck = the categories that are ticked.
        luck = [cat for cat, label, default in [("mechanical", "Mechanical failure", True),
                                                ("collision", "Collision", False),
                                                ("driver_error", "Driver error (spin, crash)", False),
                                                ("other", "Other / unknown ('Retired'; not disqualifications)", False)]
                if st.checkbox(label, default, key=f"luck_{cat}")]
    with c3:
        method = st.radio("Replacement finish", ["bootstrap", "median"], key="luck_method",
                          format_func={"bootstrap": "Random draw from their finishes",
                                       "median": "Their middle finish"}.get)
        n = st.select_slider("Simulated seasons", [1000, 2000, 5000, 10000, 20000], 10000, key="luck_n")
        seed = st.number_input("Random seed", 0, 10_000, 42, key="luck_seed")
    st.form_submit_button("Run simulation", type="primary")

#Run the simulation through the API (tuple(luck): cached functions need hashable arguments).
with st.spinner("Simulating..."):
    result = calls(api_client.montecarlo, season, rules, tuple(luck), method, n, seed)

drivers = pd.DataFrame(result["drivers"])        #one row per driver, most likely champion first
champ = result["champion_official"]
drivers["driver"] = [ui.name_with_mark(nm, d == champ) for nm, d in zip(drivers["driver_name"], drivers["driver_id"])]

#Headline numbers: the luck index, the most likely champion, and how many results were re-rolled.
m1, m2, m3 = st.columns(3)
m1.metric(f"Luck index: {result['champion_official_name']}", f"{result['luck_index']:.1%}",
          help="Share of simulated seasons the real champion still wins.")
m2.metric("Most likely champion", drivers.iloc[0]["driver_name"], f"{drivers.iloc[0]['probability']:.1%}",
          delta_color="off")
m3.metric("Results re-rolled", result["rerolled_results"],
          help=f"{result['rerolled_with_teammate']} used the teammate's finishes too; "
               f"{result['not_rerolled']} had no finishes to draw from.")
st.caption(("Saved result (precomputed)" if result["from_cache"] else "Computed live") +
           f" · {result['n']:,} simulations · seed {result['seed']}")
#Warn when almost nothing was re-rolled (common from 2023, when most retirements say only "Retired").
if result["rerolled_results"] < 5:
    st.warning("**Yellow flag:** very few results were re-rolled, so the luck index says little here. From 2023 "
               "on, most retirements are recorded only as 'Retired' (category 'other'): tick 'Other' to include "
               "them.", icon="🟡")

#Title probabilities with 95% intervals
st.subheader("Chance of winning the title")
ui.podium(list(zip(drivers["driver"], drivers["probability"]))[:3])
#Bar chart: everyone who won at least one simulation, plus the real champion; at most 8 bars.
top = drivers[(drivers["probability"] > 0) | (drivers["driver_id"] == champ)].head(8)
#error_x draws the 95% interval as a whisker; array/arrayminus = distance to the upper/lower end.
fig = go.Figure(go.Bar(
    x=top["probability"], y=top["driver"], orientation="h",
    marker_color=[ui.ORANGE if d == champ else ui.BLUE for d in top["driver_id"]],
    error_x=dict(type="data", symmetric=False, array=top["ci_high"] - top["probability"],
                 arrayminus=top["probability"] - top["ci_low"], color="#D0D0D8", thickness=2),
    #Long bars: the number inside the bar. Short bars, where it would not fit: no text here,
    #an annotation just after the whisker instead (below), so it never overlaps the whisker.
    text=[f"{p:.1%}" if p >= 0.1 else "" for p in top["probability"]], textposition="inside",
    insidetextanchor="start", textangle=0))
for driver, p, high in zip(top["driver"], top["probability"], top["ci_high"]):
    if p < 0.1:
        fig.add_annotation(x=high, y=driver, text=f"{p:.1%}", showarrow=False, xanchor="left", xshift=6)
fig.update_yaxes(autorange="reversed", title="")
ui.percent_axis(fig, "x", "Share of simulated seasons won (%), with 95% interval")
ui.chart(fig, 120 + 45 * len(top))
ui.caption("the real champion (★, orange) against everyone who won at least one simulation. "
           "The whiskers are 95% intervals; at 10,000 simulations they are at most ±1 percentage point.")

#Histogram of final points, top 2
left, right = st.columns(2)
with left:
    st.subheader("Final points in the simulations")
    hist = result["histogram"]               #counts per points range, for the top 2 drivers
    edges = hist["bin_edges"]
    fig = go.Figure()
    others = iter([ui.BLUE, ui.GREEN])           #the real champion is always orange
    #Each driver is a step outline with a light fill (not solid overlapping bars, whose colours mixed into
    #an unreadable brown where they overlapped). The step line follows the histogram's bins exactly.
    for d, counts in hist["counts"].items():
        color = ui.ORANGE if d == champ else next(others)
        #Each bar becomes two points (its left and right edge) at the same height: a "staircase" line.
        steps_x = [x for a, b in zip(edges[:-1], edges[1:]) for x in (a, b)]
        steps_y = [c for c in counts for _ in (0, 1)]
        fig.add_scatter(x=steps_x, y=steps_y, mode="lines", line=dict(color=color, width=2.5),
                        fill="tozeroy", fillcolor=ui.with_alpha(color, 0.15),
                        name=drivers.set_index("driver_id").loc[d, "driver"],
                        hovertemplate="%{x:g} points: %{y} simulations<extra></extra>")
        #Dashed line: the driver's points with no re-rolls.
        fig.add_vline(x=hist["actual_points"][d], line_dash="dash", line_color=color,
                      annotation_text=f"no re-rolls: {hist['actual_points'][d]:g}",
                      annotation_position="top right" if d == champ else "top left")
    fig.update_xaxes(title="Final championship points")
    fig.update_yaxes(title="Simulated seasons (count)")
    ui.chart(fig, 400)
    ui.caption("how far each driver's points move when their bad luck is re-rolled; dashed lines are their points "
               "under the selected rules with no re-rolls (the real totals when the rules are the real ones).")
with right:
    st.subheader("Did we run enough simulations?")
    conv = calls(api_client.convergence, season, seed, rules, tuple(luck), method)
    #Long form for Plotly: one row per (number of simulations, driver, estimate).
    rows = [{"n": n_, "driver": ui.name_with_mark(d["driver_name"], d["driver_id"] == champ), "estimate": e}
            for d in conv["drivers"] for n_, e in zip(conv["ns"], d["estimates"])]
    conv_df = pd.DataFrame(rows)
    fig = px.line(conv_df, x="n", y="estimate", color="driver", markers=True, log_x=True,
                  color_discrete_map=ui.driver_colors(conv_df["driver"].unique()),
                  labels={"n": "Simulations so far (log scale)", "estimate": "Estimated title chance (%)",
                          "driver": "Driver"})
    ui.percent_axis(fig)
    ui.chart(fig, 400)
    ui.caption("the lines should be flat on the right: more simulations would not change the answer. "
               "Same settings and seed as above, so the last point equals the title chance shown above "
               "(at 10,000 simulations).")

st.subheader("Points won or lost to bad luck")
#The table: pick columns, then rename them to plain-English headings.
table = drivers[["driver", "actual_points", "mean_points", "points_lost_to_bad_luck", "rerolled_results",
                 "probability"]].rename(columns={"actual_points": "points, no re-rolls", "mean_points": "average simulated points",
                                                 "points_lost_to_bad_luck": "points lost to bad luck",
                                                 "rerolled_results": "results re-rolled", "probability": "title chance"})
st.dataframe(table.head(15), hide_index=True,
             column_config={"title chance": st.column_config.NumberColumn(format="percent"),
                            "points lost to bad luck": st.column_config.NumberColumn(format="%+.1f")})
st.caption("“Points, no re-rolls” = the season as it happened, scored with the selected points system "
           "(the real totals only when the rules are the real ones). "
           "Points lost to bad luck = average simulated points − points with no re-rolls: positive = the driver would "
           "have scored more without bad luck; negative = they lose points because re-rolled rivals are put in "
           "ahead of them.")

with st.expander(f"The {result['rerolled_results']} re-rolled results"):
    st.dataframe(pd.DataFrame(result["rerolls"]), hide_index=True)

calls.show()          #the "API calls used on this page" box
