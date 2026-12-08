"""Phase 1: download raw Formula 1 data from the Jolpica-F1 API.

What it downloads
-----------------
For every season from FIRST_SEASON to LAST_SEASON:
  - results.json          race results (one row per driver per race)
  - driverStandings.json  official final standings (used only for validation)
  - sprint.json           sprint results (2021 onward only)
Plus, once: status.json   every status code ("Finished", "Engine", "+1 Lap", ...)

How it behaves
--------------
- Every response is saved to data/raw/ and never downloaded again (the cache).
  Running it twice costs zero requests the second time; if it is interrupted,
  just run it again and it carries on where it stopped.
- It respects Jolpica's rate limits: at least 0.25 s between requests (4 per
  second burst) and at most SAFE_PER_HOUR requests in any rolling hour
  (the sustained limit is 500 per hour).
- On HTTP 429 (too many requests) or 5xx (server error) it waits and retries,
  doubling the wait each time (exponential backoff).

Run it with:
    python -m f1whatif.acquire                    # every season
    python -m f1whatif.acquire --start 2023 --end 2023   # one season, for testing
"""

import argparse
import json
import os
import time
from collections import deque
from pathlib import Path

import requests

#---------------------------------------------------------------------------
#Settings
#---------------------------------------------------------------------------
BASE_URL = "https://api.jolpi.ca/ergast/f1"
RAW_DIR = Path(os.environ.get("RAW_DIR", "data/raw"))

FIRST_SEASON = 1950
LAST_SEASON = 2026          #latest COMPLETED season; a season still running would cache stale results
FIRST_SPRINT_SEASON = 2021  #sprint races only exist from 2021

PAGE_LIMIT = 100            #Jolpica's maximum rows per request
MIN_DELAY = 0.25            #seconds between requests -> at most 4 per second
SAFE_PER_HOUR = 450         #stay under the 500/hour limit with some margin
MAX_RETRIES = 6             #give up after this many failed attempts at one page
TIMEOUT = 30                #seconds to wait for a response before giving up

#The time of every request made in the last hour, oldest first.
#Used by wait_for_rate_limit() to enforce the per-hour limit.
_recent_requests = deque()
_request_count = 0  #total requests made by this run, for the progress message


#---------------------------------------------------------------------------
#Rate limiting and HTTP
#---------------------------------------------------------------------------
def wait_for_rate_limit():
    """Sleep just long enough to respect both rate limits, then record this request."""
    now = time.monotonic()

    #Forget requests older than one hour; they no longer count toward the limit.
    while _recent_requests and now - _recent_requests[0] >= 3600:
        _recent_requests.popleft()

    #Hourly limit: if the hour is "full", wait until the oldest request is an hour old.
    if len(_recent_requests) >= SAFE_PER_HOUR:
        wait = 3600 - (now - _recent_requests[0])
        print(f"  hourly limit reached, pausing {wait / 60:.1f} min ...")
        time.sleep(wait)

    #Burst limit: keep at least MIN_DELAY between consecutive requests.
    if _recent_requests:
        since_last = time.monotonic() - _recent_requests[-1]
        if since_last < MIN_DELAY:
            time.sleep(MIN_DELAY - since_last)

    _recent_requests.append(time.monotonic())
    global _request_count
    _request_count += 1


def get_json(url, params, session):
    """GET one URL and return the parsed JSON, retrying on 429 and 5xx errors."""
    wait = 1.0
    for attempt in range(1, MAX_RETRIES + 1):
        wait_for_rate_limit()
        try:
            response = session.get(url, params=params, timeout=TIMEOUT)
        except requests.RequestException as error:
            #Network problem (no internet, timeout...): treat like a server error.
            problem = f"network error: {error}"
        else:
            if response.status_code == 200:
                return response.json()
            if response.status_code != 429 and response.status_code < 500:
                #4xx other than 429 means our request is wrong; retrying will not help.
                response.raise_for_status()
            problem = f"HTTP {response.status_code}"
            #If the server says how long to wait (Retry-After header), wait at least that long.
            retry_after = response.headers.get("Retry-After", "")
            if retry_after.isdigit():
                wait = max(wait, float(retry_after))

        print(f"  {problem} on attempt {attempt}/{MAX_RETRIES}; retrying in {wait:.0f} s")
        time.sleep(wait)
        wait *= 2  #exponential backoff: 1, 2, 4, 8, ... seconds

    raise RuntimeError(f"Giving up on {url} {params} after {MAX_RETRIES} attempts")


#---------------------------------------------------------------------------
#Paging and caching
#---------------------------------------------------------------------------
def fetch_page(url, offset, cache_path, session):
    """Return one page of results, from the cache if we already have it."""
    if cache_path.exists():
        return json.loads(cache_path.read_text())

    data = get_json(url, {"limit": PAGE_LIMIT, "offset": offset}, session)

    #Write to a temporary file first, then rename. If the program is killed
    #mid-write, we never leave a half-written file that looks like a valid cache.
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(data))
    tmp_path.replace(cache_path)
    return data


def fetch_all_pages(path, cache_dir, name, session):
    """Download every page of one endpoint, e.g. path='2023/results'.

    Jolpica returns at most 100 rows per request, so we ask for offset 0, 100,
    200, ... until we have reached MRData.total rows. Each page is cached as
    {cache_dir}/{name}_{offset}.json. Returns the number of pages.
    """
    url = f"{BASE_URL}/{path}.json"
    offset = 0
    pages = 0
    while True:
        #One page per loop; the file name includes the offset so every page has its own cache file.
        data = fetch_page(url, offset, cache_dir / f"{name}_{offset}.json", session)
        pages += 1
        #"total" = how many rows the endpoint has in all, so we know when to stop asking.
        total = int(data["MRData"]["total"])
        offset += PAGE_LIMIT
        if offset >= total:
            return pages


def download_season(season, session):
    """Download results, standings and (2021+) sprints for one season."""
    season_dir = RAW_DIR / str(season)            #e.g. data/raw/2008/
    endpoints = ["results", "driverStandings"]
    if season >= FIRST_SPRINT_SEASON:
        endpoints.append("sprint")
    for endpoint in endpoints:
        pages = fetch_all_pages(f"{season}/{endpoint}", season_dir, endpoint, session)
        print(f"  {season} {endpoint}: {pages} page(s)")


def download_statuses(session):
    """Download the list of every status code (not per season)."""
    pages = fetch_all_pages("status", RAW_DIR, "status", session)
    print(f"  status: {pages} page(s)")


#---------------------------------------------------------------------------
#Command line entry point
#---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(description="Download raw F1 data from Jolpica-F1.")
    parser.add_argument("--start", type=int, default=FIRST_SEASON, help="first season (default 1950)")
    parser.add_argument("--end", type=int, default=LAST_SEASON, help="last season (default 2026)")
    args = parser.parse_args(argv)

    #One shared Session re-uses the same connection for every request (faster, kinder to the server).
    print(f"Downloading seasons {args.start}-{args.end} into {RAW_DIR}/ (cached pages are skipped)")
    with requests.Session() as session:
        download_statuses(session)
        for season in range(args.start, args.end + 1):
            download_season(season, session)
    print(f"Done. Requests made this run: {_request_count}")


if __name__ == "__main__":
    main()
