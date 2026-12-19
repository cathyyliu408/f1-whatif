"""Page 9: assumptions, limitations, credits (static text, no API calls)."""

import streamlit as st

import api_client
import ui

#This page is text only. The facts in it (41 seasons before 1991, 136 statuses, 7 half/double-points
#races) match the database; update them if the data changes.
ui.header("About and limitations", """
**F1 What-If Simulator**: a BIS 634 final project by Cathy Liu and Ashley Huang.
It re-scores every Formula 1 championship since 1950 under different points systems, tests how robust each
title is to small changes in the points table, and simulates away mechanical failures.
""", kicker="Paddock notes")

st.subheader("What the three analyses assume")
st.markdown("""
- **Same races, different scoring.** Re-scoring and robustness keep the real race results. In reality drivers and teams
  would have raced differently under other rules (e.g. taking fewer risks when 2nd place is worth more). So the
  answers say *what the rules did with these results*, not what would really have happened.
- **Robustness** changes only the race points table, each place by a random amount up to ±δ (Uniform), then
  re-sorts it. Sprint points and the fastest-lap bonus stay as they were.
- **Luck simulator**: a lost race is replaced by a finish drawn from the same driver's finishes that season
  (their form that year), ignoring the circuit and how that race was going. Drivers with fewer than 3 finishes
  also use their teammate's. Everyone behind moves down one place.
""")

st.subheader("Limitations of the data")
st.markdown("""
- **Before 1991** the real rules had dropped scores (only a driver's best N results counted) and shared drives
  (two drivers sharing one car's points). We don't model these, so seasons before 1991 are **approximate**:
  38 of their 41 champions still match, but we only claim exact results from 1991 on.
- **Status categories** (mechanical, collision, driver error, other) are our own grouping of 136 status texts.
  Some calls are judgment calls (e.g. "Accident" without saying who caused it).
- **2023–2026 say only "Retired"** for most retirements, so the default luck simulator re-rolls almost nothing
  in those seasons. Their 100% luck index says nothing about luck.
- **Classified retirements** (a car that broke in the last laps but was still classified, like Massa in
  Hungary 2008) keep their real place.
- **Half- and double-points races** are detected from the points actually awarded (7 races, checked by hand).
- **Michael Schumacher 1997** was excluded from the championship and is left out of every 1997 table.
""")

st.subheader("Data source and license")
st.markdown("""
Race results 1950–2026 from the **[Jolpica-F1 API](https://github.com/jolpica/jolpica-f1)**, the community
successor to the Ergast API, used under **CC BY-NC-SA 4.0** (attribution, non-commercial, share-alike).
This site is a non-commercial student project. Formula 1 is a trademark of Formula One Licensing B.V.;
this project is not affiliated with Formula 1.
""")

st.subheader("How it is built")
#f-string: the API's address is filled in, so the page always names the API it is really using.
st.markdown(f"""
Python · SQLite · FastAPI (the API, at `{api_client.API_URL}`) · Streamlit + Plotly (this dashboard) · pytest.
The dashboard gets every number from the API; it never reads the database or runs the analyses itself.
Charts use the Okabe-Ito color-blind-safe palette, and the real champion is always marked with ★ as well as
a color.
""")
