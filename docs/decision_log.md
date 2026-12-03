# Decision log

Every non-obvious choice we make goes here. These entries become the cleaning
and analysis sections of the design document.

Template:

### YYYY-MM-DD — <decision>
- What we did:
- Alternative considered:
- What it costs (information lost, bias, assumptions):
- Why it is acceptable:

---


### 2026-12-03 — Cache every raw API response to disk
- What we did: acquire.py saves each Jolpica page as data/raw/{season}/{endpoint}_{offset}.json and skips any page already saved.
- Alternative considered: download straight into memory / the database on every run.
- What it costs: disk space (a few tens of MB); a cached page is never refreshed automatically.
- Why it is acceptable: Jolpica allows only 500 requests per hour and has no uptime guarantee; with the cache a re-run costs zero requests and an interrupted run resumes where it stopped. We only download completed seasons, so cached pages do not go stale.

### 2026-12-03 — Rate limiting: 0.25 s between requests and at most 450 per rolling hour
- What we did: a limiter that keeps the time of every request in the last hour; it waits so requests are at least 0.25 s apart and never more than 450 in any 60 minutes. HTTP 429 and 5xx are retried with exponential backoff (1, 2, 4... s, honouring Retry-After), up to 6 attempts.
- Alternative considered: a fixed 7.2 s sleep between every request (exactly 500/hour), or no limiter and relying on 429 errors.
- What it costs: a full download can pause for up to an hour once it passes 450 requests.
- Why it is acceptable: it keeps us safely under Jolpica's published limits (4/s burst, 500/hour sustained) without making small runs slow, and the 50-request margin covers retries.

### 2026-12-03 — Download seasons 1950 to 2025 only
- What we did: LAST_SEASON = 2025, the latest completed season (2026 is still running in early December).
- Alternative considered: include the current season.
- What it costs: the 2026 season is not in the project.
- Why it is acceptable: a season in progress would be cached half-finished and its official standings are not final, so it cannot be validated.
