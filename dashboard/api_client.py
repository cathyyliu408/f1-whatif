"""The dashboard's only way to get data: HTTP requests to our FastAPI app.

The dashboard never imports the analysis code (src/) or opens the database.
Every function here calls one API route and returns (data, url), so each page
can show the exact URL it used.

Where the API lives (first one found):
  1. the API_URL environment variable, e.g. `API_URL=https://... make dashboard`
  2. API_URL in Streamlit secrets (how the hosted dashboard on Streamlit Community Cloud is set up)
  3. http://localhost:8000 (`make api` on your own computer)

Answers are cached for an hour (st.cache_data), so moving between pages or
changing a widget back does not repeat the same request. Errors are not cached.

Stale answers after an API change: Streamlit's cache key includes the code of the cached function.
When an API route's answer gains new fields, bump the "response vN" comment in that function below:
its old cached answers are then no longer used. (Why: on 2026-12-03 the dashboard redeployed before
the API did, cached answers without the new driver-name fields for an hour, and two pages crashed.)
The pages also fall back to driver IDs if a name field is missing, and call forget_if_incomplete():
if a cached answer lacks fields this dashboard expects (the new dashboard can start a minute before the
new API during a deploy), that function's cached answers are dropped, so the next page load asks again
instead of showing the incomplete answer for up to an hour.
"""

import os
from urllib.parse import urlencode

import requests
import streamlit as st

LOCAL_API = "http://localhost:8000"     #where `make api` runs the API on your own computer


def find_api_url():
    """Where the API is: the API_URL environment variable, else Streamlit secrets, else localhost."""
    url = os.environ.get("API_URL")
    if not url:
        try:
            url = st.secrets.get("API_URL")
        except Exception:          #no secrets file at all (normal on your own computer)
            url = None
    return (url or LOCAL_API).rstrip("/")     #no trailing "/", so url + "/health" never has "//"


API_URL = find_api_url()
TIMEOUT = 120          #seconds; enough for the free hosted API to wake up (about a minute)
CACHE_SECONDS = 3600   #keep each answer for one hour

_http = requests.Session()   #tests swap this for FastAPI's TestClient (no network needed)


class APIError(Exception):
    """The API could not be reached, or answered with an error (4xx/5xx)."""

    def __init__(self, message, url, status=None):
        super().__init__(message)
        self.message, self.url, self.status = message, url, status


def url_for(path, params=None):
    """Full URL for a route. None values are left out; lists become repeated parameters
    (luck=mechanical&luck=collision); True/False become true/false."""
    clean = []                      #(name, value) pairs for the query string
    for key, value in (params or {}).items():
        values = value if isinstance(value, (list, tuple)) else [value]
        for v in values:
            if v is None:
                continue
            clean.append((key, str(v).lower() if isinstance(v, bool) else v))
    query = urlencode(clean)        #e.g. "season=2008&rules=p2010" (special characters escaped)
    return f"{API_URL}{path}" + (f"?{query}" if query else "")


def _send(method, url, body=None):
    """Make one GET or POST request and return the JSON answer, or raise APIError with a clear message."""
    try:
        if method == "GET":
            response = _http.get(url, timeout=TIMEOUT)
        else:
            response = _http.post(url, json=body, timeout=TIMEOUT)
    except requests.RequestException:
        #No answer at all (API not running, or the network failed): suggest how to fix it.
        hint = ("Start it in another terminal with `make api`, or set API_URL to where it runs."
                if API_URL == LOCAL_API else "The hosted API may be down; try again in a minute.")
        raise APIError(f"Can't reach the API at {API_URL}. {hint}", url)
    if response.status_code >= 400:
        #The API answered with an error: show its "detail" message (our APIs always send one).
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        if isinstance(detail, list):        #FastAPI's 422: a list of problems, one per field
            detail = "; ".join(f"{'.'.join(map(str, d.get('loc', [])[1:]))}: {d.get('msg')}" for d in detail)
        raise APIError(f"The API answered {response.status_code}: {detail}", url, response.status_code)
    return response.json()


def forget_if_incomplete(cached_function, complete):
    """Drop `cached_function`'s cached answers when the answer we got is missing expected fields."""
    if not complete:
        cached_function.clear()
    return complete


def get(path, params=None):
    """GET a route; returns (data, url) so the page can show which URL it called."""
    url = url_for(path, params)
    return _send("GET", url), url


def post(path, body):
    """POST a JSON body to a route; returns (data, url)."""
    url = url_for(path)
    return _send("POST", url, body), url


#---------------------------------------------------------------------------
#One function per route (cached)
#@st.cache_data remembers each answer by the function's arguments: calling again with the same
#arguments within CACHE_SECONDS returns the saved answer without a new request.
#show_spinner=False: the pages show their own "loading" messages.
#---------------------------------------------------------------------------
def health():
    """Not cached: the sidebar should notice when the API stops."""
    return get("/health")


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def schema():
    #Every table and column with its meaning (Data explorer page).
    return get("/schema")


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def pipeline():
    #Row counts per table and the cleaning log (Pipeline page).
    return get("/pipeline")


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def results(season=None, driver=None, limit=1000, offset=0):
    #One page of cleaned results (at most `limit` rows, starting at row `offset`).
    return get("/data/results", {"season": season, "driver": driver, "limit": limit, "offset": offset})


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="Loading race results...")
def all_results(season=None, driver=None):
    """Every matching row, following next_offset page by page. Returns (rows, urls)."""
    rows, urls, offset = [], [], 0
    #Keep asking for the next page until the API says there is none (next_offset = None).
    while offset is not None:
        page, url = results(season, driver, 1000, offset)
        rows += page["rows"]
        urls.append(url)
        offset = page["next_offset"]
    return rows, urls


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def summary():
    #response v3: per_season rows include champion_id / champion_name / champion_points / champion_wins
    return get("/data/summary")


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def statuses():
    #Each finishing-status text and its category.
    return get("/statuses")


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def rules(season=None):
    #The points-system presets (and the season's real rules when a season is given).
    return get("/rules", {"season": season})


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def validate(season=None):
    #Our standings compared with the official ones (one season, or all from 1991).
    return get("/validate", {"season": season})


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def rescore(season, rules="official", quirks=True):
    #One season re-scored under a preset points system.
    return get("/analysis/rescore", {"season": season, "rules": rules, "quirks": quirks})


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def rescore_custom(season, points, fastest_lap_bonus=0, fastest_lap_top=10, quirks=True):
    """The user's own points table: sent as a JSON body with POST (too much for a URL)."""
    body = {"season": season, "quirks": quirks,
            "rules": {"points": list(points), "fastest_lap_bonus": fastest_lap_bonus,
                      "fastest_lap_top": fastest_lap_top}}
    return post("/analysis/rescore", body)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def flips(rules="p2010", quirks=True):
    #response v2: rows include champion_official_name / champion_new_name
    return get("/analysis/flips", {"rules": rules, "quirks": quirks})


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def robustness(season=None, delta=0.2, k=1000, seed=42, curve=False, rules="official"):
    #response v2: each season includes driver_names
    return get("/analysis/robustness", {"season": season, "delta": delta, "k": k, "seed": seed,
                                        "curve": curve or None, "rules": rules})


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def montecarlo(season, rules="official", luck=("mechanical",), method="bootstrap", n=10000, seed=42):
    #luck is a tuple (not a list) because cached functions need arguments that can be hashed.
    #No box ticked = an empty tuple, sent as luck=none (nothing is re-rolled).
    return get("/analysis/montecarlo", {"season": season, "rules": rules, "luck": list(luck) or ["none"],
                                        "method": method, "n": n, "seed": seed})


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def convergence(season, seed=42, rules="official", luck=("mechanical",), method="bootstrap"):
    #How the title chances settle as the number of simulations grows (100 ... 10,000).
    return get("/analysis/montecarlo/convergence", {"season": season, "seed": seed, "rules": rules,
                                                    "luck": list(luck) or ["none"], "method": method})
