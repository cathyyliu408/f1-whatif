"""Page 3: browse and download the cleaned race results."""

import pandas as pd
import streamlit as st

import api_client
import ui

calls = ui.Calls()
ui.header("Data explorer", "Every cleaned race result: one row per driver per race. Filter, then download as CSV.", kicker="Timing sheets · every result")

all_seasons = ui.seasons(calls)
c1, c2 = st.columns([1, 2])
with c1:
    season = ui.season_select(all_seasons, 2025, key="explorer_season")
season_rows = calls(api_client.all_results, season)
season_df = pd.DataFrame(season_rows)
drivers = season_df.drop_duplicates("driver_id").sort_values("driver_name")
with c2:
    choice = st.selectbox("Driver", ["All drivers"] + drivers["driver_name"].tolist(), key="explorer_driver")

if choice == "All drivers":
    df = season_df
else:
    driver_id = drivers.loc[drivers["driver_name"] == choice, "driver_id"].iloc[0]
    rows = calls(api_client.all_results, season, driver_id)
    df = pd.DataFrame(rows)

columns = ["round", "driver_name", "constructor_id", "grid", "position_text", "finish_pos", "classified",
           "points_official", "laps", "status", "status_category", "fastest_lap_rank"]
c1, c2, c3 = st.columns(3)
c1.metric("Rows", f"{len(df):,}")
c2.metric("Races", df["round"].nunique())
c3.metric("Did not finish", int((df["classified"] == 0).sum()))

st.dataframe(df[columns], hide_index=True, height=480,
             column_config={"finish_pos": st.column_config.NumberColumn("finish_pos", format="%d"),
                            "fastest_lap_rank": st.column_config.NumberColumn("fastest_lap_rank", format="%d")})
st.caption("position_text is the official result (a number, or R = retired, D = disqualified, W = withdrawn); "
           "finish_pos is empty when the driver was not classified. status_category is our grouping of status.")

name = f"f1_results_{season}" + ("" if choice == "All drivers" else f"_{choice.replace(' ', '_')}")
st.download_button("Download these rows as CSV", df.to_csv(index=False).encode(), f"{name}.csv", "text/csv",
                   icon="⬇️")

calls.show()
