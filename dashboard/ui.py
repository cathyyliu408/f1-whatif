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


# Racing-inspired page decoration (our own design). Colours match .streamlit/config.toml.
RACE_RED, ASPHALT, CARBON_LINE, LIGHT = "#E8112D", "#0E0E11", "#2C2C35", "#F1F1F3"
STYLE = f"""
<style>
.chequer {{ height: 10px; border-radius: 2px; margin: 0 0 0.9rem 0;
  background: repeating-conic-gradient({LIGHT} 0 25%, {ASPHALT} 0 50%) 0 0 / 10px 10px; }}
.kicker {{ color: {RACE_RED}; font-weight: 700; letter-spacing: 0.18em; text-transform: uppercase;
  font-size: 0.8rem; border-left: 4px solid {RACE_RED}; padding-left: 0.6rem; margin-bottom: -0.4rem; }}
.lights {{ display: flex; gap: 0.7rem; margin: 0.2rem 0 1rem 0; }}
.lights span {{ width: 26px; height: 26px; border-radius: 50%; background: {RACE_RED};
  box-shadow: 0 0 12px {RACE_RED}; border: 3px solid #26262E; }}
</style>
"""


def style():
    """Load the page decoration styles (called once per run, from app.py)."""
    st.html(STYLE)


def header(title, intro, kicker=None):
    """Page title with a chequered strip and a short race-style label above it."""
    st.html('<div class="chequer"></div>' + (f'<div class="kicker">{kicker}</div>' if kicker else ""))
    st.title(title)
    st.markdown(intro)


def starting_lights():
    """Five red starting lights (decoration on the Overview page)."""
    st.html('<div class="lights" aria-hidden="true">' + "<span></span>" * 5 + "</div>")


def caption(text):
    """One line under every chart: what to look for."""
    st.caption(f"**What to look for:** {text}")


def chart(fig, height=420, title=None):
    """Show a Plotly chart with our palette. The title is written above the chart (not inside it),
    so it never collides with the legend."""
    if title:
        st.markdown(f"**{title}**")
    fig.update_layout(height=height, colorway=PALETTE, margin=dict(l=10, r=10, t=40, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                      font=dict(family="Titillium Web, Arial, sans-serif", size=13))
    fig.update_xaxes(gridcolor=CARBON_LINE, zerolinecolor=CARBON_LINE)
    fig.update_yaxes(gridcolor=CARBON_LINE, zerolinecolor=CARBON_LINE)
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


def finish_line(fig, last_x, rows=12, cols=3):
    """Decoration only: a chequered strip just after the last race, like a finish line.
    It sits beside the data (never on top of it) and encodes nothing."""
    left, width = last_x + 0.35, 0.6                # in x units (rounds), right of the last points
    square = width / cols
    for row in range(rows):
        for col in range(cols):
            fig.add_shape(type="rect", xref="x", yref="paper", layer="below", line_width=0,
                          x0=left + col * square, x1=left + (col + 1) * square,
                          y0=row / rows, y1=(row + 1) / rows,
                          fillcolor=LIGHT if (row + col) % 2 == 0 else ASPHALT)
    fig.add_shape(type="rect", xref="x", yref="paper", layer="below", line=dict(color=LIGHT, width=1),
                  x0=left, x1=left + width, y0=0, y1=1)          # outline, so the dark squares show
    fig.add_annotation(x=left + width / 2, y=1.0, xref="x", yref="paper", yanchor="bottom",
                       text="🏁 Finish", showarrow=False, font=dict(size=12))
    fig.update_xaxes(range=[0.5, left + width + 0.2])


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
