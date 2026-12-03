"""Shared pieces for every dashboard page: API calls with error handling,
the "API calls used" expander, chart captions and colours."""

import plotly.graph_objects as go
import streamlit as st

import api_client

# Okabe-Ito palette: distinguishable with the common kinds of colour blindness.
BLUE, ORANGE, GREEN, PINK, SKY, VERMILION, YELLOW, GREY = (
    "#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#999999")
PALETTE = [BLUE, ORANGE, GREEN, PINK, SKY, VERMILION, YELLOW, GREY]
CATEGORY_COLORS = {"finished": GREEN, "mechanical": VERMILION, "collision": ORANGE,
                   "driver_error": PINK, "other": GREY}
CATEGORY_ORDER = ["finished", "mechanical", "collision", "driver_error", "other"]
CHAMPION_MARK = " ★ real champion"

FIRST_EXACT_SEASON = 1991     # from 1991 on, our scoring reproduces the official standings exactly


class Calls:
    """Collects the API URLs a page uses, then lists them in an expander at the bottom."""

    def __init__(self):
        self.urls = []

    def __call__(self, fn, *args, **kwargs):
        """Call an api_client function; on an error show it and stop the page."""
        try:
            data, url = fn(*args, **kwargs)
        except api_client.APIError as error:
            self.urls.append(error.url)
            st.error(error.message)
            self.show()
            st.stop()
        self.urls += url if isinstance(url, list) else [url]
        return data

    def show(self):
        with st.expander(f"API calls used on this page ({len(self.urls)})"):
            st.caption("Every number on this page comes from these requests to our API. "
                       "Paste one into a browser to see the raw JSON.")
            shown = self.urls if len(self.urls) <= 6 else self.urls[:3] + [f"... {len(self.urls) - 5} more ..."] + self.urls[-2:]
            st.code("\n".join(shown), language=None, wrap_lines=True)


def header(title, intro):
    st.title(title)
    st.markdown(intro)


def caption(text):
    """One line under every chart: what to look for."""
    st.caption(f"**What to look for:** {text}")


def chart(fig, height=420, title=None):
    """Show a Plotly chart with our palette. The title is written above the chart (not inside it),
    so it never collides with the legend."""
    if title:
        st.markdown(f"**{title}**")
    fig.update_layout(height=height, colorway=PALETTE, margin=dict(l=10, r=10, t=40, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
    st.plotly_chart(fig, width="stretch")


def seasons(calls):
    """All seasons in the database, from /pipeline's "seasons" (e.g. "1950-2025")."""
    first, last = calls(api_client.pipeline)["seasons"].split("-")
    return list(range(int(first), int(last) + 1))


def season_select(options, default, key, label="Season"):
    return st.selectbox(label, options, index=options.index(default) if default in options else len(options) - 1,
                        key=key)


def name_with_mark(name, is_champion):
    """The real champion is marked by a label as well as a colour."""
    return name + (CHAMPION_MARK if is_champion else "")


def driver_colors(labels):
    """Colours for driver lines: the real champion (label ending in ★ real champion) is always orange."""
    others = iter([c for c in PALETTE if c != ORANGE] * 3)
    return {label: ORANGE if label.endswith(CHAMPION_MARK) else next(others) for label in labels}


def percent_axis(fig, axis="y", title=None):
    update = dict(tickformat=".0%", range=[0, 1.05])
    if title:
        update["title"] = title
    (fig.update_yaxes if axis == "y" else fig.update_xaxes)(**update)


def empty_figure(message):
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper")
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return fig
