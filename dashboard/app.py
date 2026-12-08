"""F1 What-If dashboard (Streamlit). Start the API first (`make api`), then `make dashboard`.

This file only sets up the page list; each page is a file in dashboard/views/
(not "pages/": Streamlit would treat that folder as a second, automatic page list).
All data comes from the API through api_client.py.
"""

from pathlib import Path

import streamlit as st

import api_client
import ui

#Browser tab title and icon; "wide" uses the full width of the screen. Must be the first Streamlit call.
st.set_page_config(page_title="F1 What-If Simulator", page_icon="🏎️", layout="wide")
st.logo(str(Path(__file__).parent / "assets" / "logo.svg"), size="large")   #our own chequered-flag logo
ui.style()                  #our racing theme (fonts, colours, red stripe); see ui.py

#The sidebar menu: section title -> its pages. url_path is the address, e.g. .../luck.
pages = {
    "The data": [
        st.Page("views/1_overview.py", title="Overview", icon="🏁", url_path="overview", default=True),
        st.Page("views/2_pipeline.py", title="Pipeline", icon="🛠️", url_path="pipeline"),
        st.Page("views/3_data_explorer.py", title="Data explorer", icon="🔎", url_path="data-explorer"),
    ],
    "The analyses": [
        st.Page("views/4_rescore.py", title="What-if re-scoring", icon="🔁", url_path="rescore"),
        st.Page("views/5_robustness.py", title="Title robustness", icon="📏", url_path="robustness"),
        st.Page("views/6_luck.py", title="Luck simulator", icon="🎲", url_path="luck"),
    ],
    "Can you trust it?": [
        st.Page("views/7_validation.py", title="Validation", icon="✅", url_path="validation"),
        st.Page("views/8_api_docs.py", title="API docs", icon="📖", url_path="api-docs"),
        st.Page("views/9_about.py", title="About and limitations", icon="ℹ️", url_path="about"),
    ],
}
page = st.navigation(pages)          #draws the menu and returns the page the visitor chose

#The API status box at the bottom of the sidebar, shown on every page.
with st.sidebar:
    try:
        #The free hosted API sleeps after 15 minutes without visitors; the first request wakes it.
        with st.spinner("Connecting to the API (if it was asleep, this takes up to a minute)..."):
            api_client.health()
        st.success(f"**Green flag:** API connected: {api_client.API_URL}", icon="🟢")
    except api_client.APIError as error:
        st.error(f"**Red flag:** {error.message}", icon="🚩")
    st.caption("BIS 634 final project · Cathy Liu & Ashley Huang · data: Jolpica-F1")

page.run()                           #run the chosen page's file (one of dashboard/views/)
