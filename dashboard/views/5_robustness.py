"""Page 5: Analysis 2, title robustness (sensitivity to the points table)."""

import pandas as pd
import plotly.express as px
import streamlit as st

import api_client
import ui

calls = ui.Calls()
ui.header("Title robustness", """
Instead of another era's points table, take the real one and **change every place's points a little at random**
(e.g. 25-18-15 might become 27-17-15). We make 1,000 such nearby tables per season (you can change this below).
**Robustness = the share of them in which the same driver is still champion.**
100% = the title was safe; near 50% = a small rule change could have flipped it.
""", kicker="Analysis 2 · sensitivity")

#Controls: size of the changes | number of random tables | random seed.
c1, c2, c3 = st.columns([2, 1, 1])
with c1:
    delta = st.slider("How much each place's points may change (±)", 0.0, 0.5, 0.2, 0.05, format="%.2f",
                      key="rob_delta", help="0.2 = each place's points multiplied by a random number from 0.8 to 1.2.")
    delta = round(delta, 2)    #0.15, not 0.15000000000000002, so the API finds its saved answer
with c2:
    k = st.select_slider("Random tables per season", [200, 500, 1000, 2000, 5000], 1000, key="rob_k")
with c3:
    seed = st.number_input("Random seed", 0, 10_000, 42, key="rob_seed",
                           help="The same seed always gives the same answer.")
st.caption(f"±{delta:.0%} means each place's points are multiplied by a random number between "
           f"{1 - delta:.2f} and {1 + delta:.2f}, then the table is sorted so a higher place is never worth less.")

#Every season at once (season=None). At the default settings the API returns a saved answer.
#Only 1,000 tables with seed 42 are saved in advance. Any other setting is worked out live on the free
#hosted API, which takes about 25-60 s, so say so instead of leaving the page faded with no message.
if k == 1000 and seed == 42:
    data = calls(api_client.robustness, None, delta, k, seed)
else:
    with st.spinner(f"Working out {k:,} random tables for every season. This can take up to a minute..."):
        data = calls(api_client.robustness, None, delta, k, seed)
df = pd.DataFrame(data["seasons"])
#Colour the bars by era: grey before 1991 (approximate scoring), blue from 1991 (exact).
df["era"] = df["approximate"].map({True: "before 1991 (approximate)", False: "1991 on (exact)"})
df["champion"] = df["champion_name"]

st.subheader(f"Every season at ±{delta:.0%}")
fig = px.bar(df, x="season", y="robustness", color="era", hover_data=["champion"],
             color_discrete_map={"before 1991 (approximate)": ui.GREY, "1991 on (exact)": ui.BLUE},
             labels={"season": "Season", "robustness": "Robustness (share of nearby tables, %)", "era": ""})
ui.percent_axis(fig)
ui.chart(fig, 400)
exact = df[~df["approximate"]]                       #"~" means "not": seasons from 1991 on
fragile = exact.nsmallest(3, "robustness")            #the three least robust titles, for the caption
ui.caption(f"short bars are fragile titles. From 1991 on, {int((exact['robustness'] == 1).sum())} of {len(exact)} "
           f"titles are 100% robust; the most fragile are "
           + ", ".join(f"{r.season} {r.champion_name} ({r.robustness:.0%})" for r in fragile.itertuples()) + ".")

st.subheader("One season: robustness as the changes get bigger")
season = ui.season_select(df["season"].tolist(), 2008, key="rob_season")
#One season with curve=True: robustness at every change size from 0% to 50%.
one = calls(api_client.robustness, season, delta, k, seed, True)
curve = pd.DataFrame(one["curve"])
row = one["seasons"][0]
left, right = st.columns([3, 2])
with left:
    fig = px.line(curve, x="delta", y="robustness", markers=True,
                  labels={"delta": "Maximum change per place (±, share of its points)",
                          "robustness": f"Robustness of {row['champion_name']}'s title (%)"})
    fig.update_xaxes(tickformat=".0%")
    ui.percent_axis(fig)
    #A dotted line where the slider is, linking this chart to the one above.
    fig.add_vline(x=delta, line_dash="dot", line_color=ui.GREY, annotation_text="slider")
    ui.chart(fig, 380)
    ui.caption("the line starts at 100% (no change = same champion, our built-in check). "
               "The faster it drops, the more the title depended on the exact points table.")
with right:
    #Who won how many of the random tables (title_share: driver_id -> share).
    share = pd.DataFrame({"driver": list(row["title_share"]), "share of tables won": list(row["title_share"].values())})
    names = row.get("driver_names", {})          #older API answers have no names: fall back to IDs
    api_client.forget_if_incomplete(api_client.robustness, "driver_names" in row)
    share["driver"] = [ui.name_with_mark(names.get(d, d), d == row["champion_reference"])
                       for d in share["driver"]]
    st.markdown(f"**Who wins the {k:,} tables at ±{delta:.0%}**")
    st.dataframe(share, hide_index=True, width="stretch",
                 column_config={"share of tables won": st.column_config.NumberColumn(format="percent")})

calls.show()          #the "API calls used on this page" box
