"""Shared pieces for every dashboard page: API calls with error handling,
the "API calls used" expander, chart captions and colours."""

import html

import streamlit as st

import api_client

#Okabe-Ito palette: distinguishable with the common kinds of colour blindness.
BLUE, ORANGE, GREEN, PINK, SKY, VERMILION, YELLOW, GREY = (
    "#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#999999")
PALETTE = [BLUE, ORANGE, GREEN, PINK, SKY, VERMILION, YELLOW, GREY]    #order Plotly uses for lines/bars
#The same colour for each way a race can end, on every chart.
CATEGORY_COLORS = {"finished": GREEN, "mechanical": VERMILION, "collision": ORANGE,
                   "driver_error": PINK, "other": GREY}
CATEGORY_ORDER = ["finished", "mechanical", "collision", "driver_error", "other"]
CHAMPION_MARK = " ★ real champion"     #added to the real champion's name, so it never relies on colour alone

FIRST_EXACT_SEASON = 1991     #from 1991 on, our scoring reproduces the official standings exactly


class Calls:
    """Collects the API URLs a page uses, then lists them in an expander at the bottom."""

    def __init__(self):
        self.urls = []          #every URL this page has called so far

    #__call__ lets a Calls object be used like a function: calls(api_client.rules) runs api_client.rules().
    def __call__(self, fn, *args, **kwargs):
        """Call an api_client function; on an error show it and stop the page."""
        try:
            data, url = fn(*args, **kwargs)
        except api_client.APIError as error:
            self.urls.append(error.url)
            st.error(f"**Red flag:** {error.message}", icon="🚩")          #race-control style message
            self.show()
            st.stop()           #stop drawing this page here (the rest would need the missing data)
        self.urls += url if isinstance(url, list) else [url]     #all_results returns a list of URLs
        return data

    def show(self):
        """The "API calls used on this page" box (every page calls this last)."""
        with st.expander(f"API calls used on this page ({len(self.urls)})"):
            st.caption("Every number on this page comes from these requests to our API. "
                       "Paste one into a browser to see the raw JSON.")
            #A long list is shortened: the first 3 and last 2 URLs, with a count of the rest.
            shown = self.urls if len(self.urls) <= 6 else self.urls[:3] + [f"... {len(self.urls) - 5} more ..."] + self.urls[-2:]
            st.code("\n".join(shown), language=None, wrap_lines=True)


#Racing-inspired page decoration (our own design). Colours match .streamlit/config.toml.
RACE_RED, ASPHALT, CARBON_LINE, LIGHT = "#E8112D", "#0E0E11", "#2C2C35", "#F1F1F3"

#CSS (the web's styling language) for our decorations. It is an f-string, so {RACE_RED} etc. are filled in
#with the colours above, and a real CSS brace is written twice ({{ and }}).
STYLE = f"""
<style>
.chequer {{ height: 10px; border-radius: 2px; margin: 0 0 0.9rem 0;
  background: repeating-conic-gradient({LIGHT} 0 25%, {ASPHALT} 0 50%) 0 0 / 10px 10px; }}
.kicker {{ color: {RACE_RED}; font-weight: 700; letter-spacing: 0.18em; text-transform: uppercase;
  font-size: 0.8rem; border-left: 4px solid {RACE_RED}; padding-left: 0.6rem; margin-bottom: -0.4rem; }}
/* Champions wall: one small timing-board card per season. */
.wall {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 6px; margin: 0.4rem 0 0.6rem 0; }}
.wall .card {{ background: #1A1A20; border: 1px solid {CARBON_LINE}; border-left: 3px solid {RACE_RED};
  border-radius: 3px; padding: 6px 9px; line-height: 1.25; }}
.wall .year {{ color: {RACE_RED}; font-weight: 900; font-size: 0.85rem; letter-spacing: 0.05em; }}
.wall .name {{ color: {LIGHT}; font-weight: 700; font-size: 0.92rem; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }}
.wall .stats {{ color: #A9A9B3; font-size: 0.78rem; }}
/* Podium: the three most likely champions, P2 - P1 - P3 like a real podium. */
.podium {{ display: flex; align-items: flex-end; justify-content: center; gap: 10px; margin: 0.6rem 0 1rem 0; }}
.podium .step {{ width: 190px; text-align: center; }}
.podium .who {{ color: {LIGHT}; font-weight: 700; font-size: 0.95rem; margin-bottom: 4px; }}
.podium .pct {{ color: {LIGHT}; font-weight: 900; font-size: 1.4rem; }}
.podium .block {{ background: #1A1A20; border: 1px solid {CARBON_LINE}; border-top: 4px solid {RACE_RED};
  border-radius: 3px 3px 0 0; display: flex; align-items: flex-start; justify-content: center;
  padding-top: 6px; color: {RACE_RED}; font-weight: 900; font-size: 1.3rem; }}
.podium .p1 .block {{ height: 96px; }} .podium .p2 .block {{ height: 70px; }} .podium .p3 .block {{ height: 52px; }}
/* Starting lights: they come on one by one, then all go out together (decoration only). */
.lights {{ display: flex; align-items: center; gap: 0.7rem; margin: 0.2rem 0 1rem 0; }}
.lights .light {{ width: 26px; height: 26px; border-radius: 50%; border: 3px solid #26262E;
  background: #1F1F26;
  animation: light-on 0.08s linear forwards, light-out 0.15s linear 3.3s forwards; }}
.lights .light:nth-child(1) {{ animation-delay: 0.4s, 3.3s; }}
.lights .light:nth-child(2) {{ animation-delay: 0.9s, 3.3s; }}
.lights .light:nth-child(3) {{ animation-delay: 1.4s, 3.3s; }}
.lights .light:nth-child(4) {{ animation-delay: 1.9s, 3.3s; }}
.lights .light:nth-child(5) {{ animation-delay: 2.4s, 3.3s; }}
.lights .go {{ color: {RACE_RED}; font-weight: 900; letter-spacing: 0.2em; margin-left: 0.6rem;
  opacity: 0; animation: fade-in 0.3s ease-out 3.4s forwards; }}
@keyframes light-on {{ to {{ background: {RACE_RED}; box-shadow: 0 0 12px {RACE_RED}; }} }}
@keyframes light-out {{ to {{ background: #1F1F26; box-shadow: none; }} }}
@keyframes fade-in {{ to {{ opacity: 1; }} }}
/* People who turned on "reduce motion" in their system settings see the lights lit, without animation. */
@media (prefers-reduced-motion: reduce) {{
  .lights .light {{ animation: none; background: {RACE_RED}; box-shadow: 0 0 12px {RACE_RED}; }}
  .lights .go {{ animation: none; opacity: 0; }}
}}
</style>
"""


def style():
    """Load the page decoration styles (called once per run, from app.py)."""
    st.html(STYLE)


def header(title, intro, kicker=None):
    """Page title with a chequered strip and a short race-style label above it."""
    #st.html places our own HTML on the page; the CSS classes "chequer" and "kicker" are defined in STYLE.
    st.html('<div class="chequer"></div>' + (f'<div class="kicker">{kicker}</div>' if kicker else ""))
    st.title(title)
    st.markdown(intro)


def champions_wall(seasons):
    """Every world champion as a grid of small cards: year, name, wins and points.
    `seasons` = /data/summary's per_season rows; seasons without champion fields are skipped."""
    cards = []
    for row in seasons:
        if not row.get("champion_name"):
            continue
        wins = row.get("champion_wins") or 0
        #html.escape makes a name safe to put inside HTML (e.g. a "<" in a name is shown, not obeyed).
        cards.append(f'<div class="card" title="{html.escape(row["champion_name"])}, {row["season"]}">'
                     f'<div class="year">{row["season"]}</div>'
                     f'<div class="name">{html.escape(row["champion_name"])}</div>'
                     f'<div class="stats">{wins} win{"" if wins == 1 else "s"} · '
                     f'{row["champion_points"]:g} pts</div></div>')
    if cards:
        st.html('<div class="wall">' + "".join(cards) + "</div>")
    return len(cards)


def podium(top):
    """The three most likely champions on a podium. `top` = up to 3 (label, probability) pairs, most likely
    first; drawn in podium order P2, P1, P3. Labels and percentages are text, so nothing relies on colour."""
    steps = {1: "p1", 2: "p2", 3: "p3"}         #CSS class per place (sets the block's height)
    places = [(place, label, p) for place, (label, p) in enumerate(top[:3], start=1)]
    order = [x for place in (2, 1, 3) for x in places if x[0] == place]      #left to right: P2, P1, P3
    #aria-label: screen readers read out the podium in place order (P1, P2, P3).
    st.html('<div class="podium" role="img" aria-label="Podium: '
            + "; ".join(f"P{pl} {html.escape(lb)} {p:.1%}" for pl, lb, p in places) + '">'
            + "".join(f'<div class="step {steps[pl]}"><div class="who">{html.escape(lb)}</div>'
                      f'<div class="pct">{p:.1%}</div><div class="block">P{pl}</div></div>'
                      for pl, lb, p in order)
            + "</div>")


def starting_lights():
    """Five starting lights that come on one by one and then go out (decoration on the Overview page)."""
    st.html('<div class="lights" aria-hidden="true">' + '<span class="light"></span>' * 5
            + '<span class="go">LIGHTS OUT</span></div>')


def caption(text):
    """One line under every chart: what to look for."""
    st.caption(f"**What to look for:** {text}")


def chart(fig, height=420, title=None):
    """Show a Plotly chart with our palette. The title is written above the chart (not inside it),
    so it never collides with the legend."""
    if title:
        st.markdown(f"**{title}**")
    #Same look for every chart: our colours, a legend above the plot, the theme's font, dark grid lines.
    fig.update_layout(height=height, colorway=PALETTE, margin=dict(l=10, r=10, t=40, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                      font=dict(family="Titillium Web, Arial, sans-serif", size=13))
    fig.update_xaxes(gridcolor=CARBON_LINE, zerolinecolor=CARBON_LINE)
    fig.update_yaxes(gridcolor=CARBON_LINE, zerolinecolor=CARBON_LINE)
    st.plotly_chart(fig, width="stretch")       #full width of its column


def seasons(calls):
    """All seasons in the database, from /pipeline's "seasons" (e.g. "1950-2026")."""
    first, last = calls(api_client.pipeline)["seasons"].split("-")
    return list(range(int(first), int(last) + 1))


def season_select(options, default, key, label="Season"):
    """A season dropdown starting at `default` (or the latest season if default is not offered).
    `key` gives the widget a fixed name, so Streamlit keeps the choice when the page reruns."""
    return st.selectbox(label, options, index=options.index(default) if default in options else len(options) - 1,
                        key=key)


def name_with_mark(name, is_champion):
    """The real champion is marked by a label as well as a colour."""
    return name + (CHAMPION_MARK if is_champion else "")


def driver_colors(labels):
    """Colours for driver lines: the real champion (label ending in ★ real champion) is always orange."""
    #Everyone else takes the next palette colour; "* 3" repeats the list so it never runs out.
    others = iter([c for c in PALETTE if c != ORANGE] * 3)
    return {label: ORANGE if label.endswith(CHAMPION_MARK) else next(others) for label in labels}


def finish_line(fig, last_x, rows=12, cols=3):
    """Decoration only: a chequered strip just after the last race, like a finish line.
    It sits beside the data (never on top of it) and encodes nothing."""
    left, width = last_x + 0.35, 0.6                #in x units (rounds), right of the last points
    square = width / cols
    #A grid of rectangles; (row + col) even -> light, odd -> dark, which makes the chequer pattern.
    for row in range(rows):
        for col in range(cols):
            fig.add_shape(type="rect", xref="x", yref="paper", layer="below", line_width=0,
                          x0=left + col * square, x1=left + (col + 1) * square,
                          y0=row / rows, y1=(row + 1) / rows,
                          fillcolor=LIGHT if (row + col) % 2 == 0 else ASPHALT)
    fig.add_shape(type="rect", xref="x", yref="paper", layer="below", line=dict(color=LIGHT, width=1),
                  x0=left, x1=left + width, y0=0, y1=1)          #outline, so the dark squares show
    fig.add_annotation(x=left + width / 2, y=1.0, xref="x", yref="paper", yanchor="bottom",
                       text="🏁 Finish", showarrow=False, font=dict(size=12))
    fig.update_xaxes(range=[0.5, left + width + 0.2])        #widen the x axis so the strip fits


def gap_to_leader(points):
    """Timing-tower style gaps: 'Leader' for the first driver, then '+3 pts', '+12.5 pts', ...
    `points` must be in finishing order (leader first)."""
    points = list(points)
    gaps = [points[0] - p for p in points]          #points behind the leader
    return ["Leader" if i == 0 else f"+{g:g} pt" + ("" if g == 1 else "s") for i, g in enumerate(gaps)]


def with_alpha(hex_color, alpha):
    """'#0072B2', 0.15 -> 'rgba(0, 114, 178, 0.15)' (a see-through version of a palette colour)."""
    #"#0072B2" -> red "00", green "72", blue "B2", each read as a base-16 number.
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r}, {g}, {b}, {alpha})"


def percent_axis(fig, axis="y", title=None):
    """Show a 0-1 axis as 0%-100% (with a little room above 100%)."""
    update = dict(tickformat=".0%", range=[0, 1.05])
    if title:
        update["title"] = title
    #Pick the right method for the axis, then call it with the settings.
    (fig.update_yaxes if axis == "y" else fig.update_xaxes)(**update)
