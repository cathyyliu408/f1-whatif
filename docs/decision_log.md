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


### 2026-12-02 — Cache every raw API response to disk
- What we did: acquire.py saves each Jolpica page as data/raw/{season}/{endpoint}_{offset}.json and skips any page already saved.
- Alternative considered: download straight into memory / the database on every run.
- What it costs: disk space (a few tens of MB); a cached page is never refreshed automatically.
- Why it is acceptable: Jolpica allows only 500 requests per hour and has no uptime guarantee; with the cache a re-run costs zero requests and an interrupted run resumes where it stopped. We only download completed seasons, so cached pages do not go stale.

### 2026-12-02 — Rate limiting: 0.25 s between requests and at most 450 per rolling hour
- What we did: a limiter that keeps the time of every request in the last hour; it waits so requests are at least 0.25 s apart and never more than 450 in any 60 minutes. HTTP 429 and 5xx are retried with exponential backoff (1, 2, 4... s, honouring Retry-After), up to 6 attempts.
- Alternative considered: a fixed 7.2 s sleep between every request (exactly 500/hour), or no limiter and relying on 429 errors.
- What it costs: a full download can pause for up to an hour once it passes 450 requests.
- Why it is acceptable: it keeps us safely under Jolpica's published limits (4/s burst, 500/hour sustained) without making small runs slow, and the 50-request margin covers retries.

### 2026-12-02 — Download seasons 1950 to 2025 only
- What we did: LAST_SEASON = 2025, the latest completed season (2026 is still running in early December).
- Alternative considered: include the current season.
- What it costs: the 2026 season is not in the project.
- Why it is acceptable: a season in progress would be cached half-finished and its official standings are not final, so it cannot be validated.

### 2026-12-02 — What happened: HTTP 429 during the full download
- What we did: the full download (418 requests) received occasional HTTP 429 responses despite the 0.25 s spacing. Each succeeded on the first retry after waiting the server's Retry-After time (1–45 s); no page failed.
- Alternative considered: slowing down to 1 request per second.
- What it costs: a few extra minutes of waiting.
- Why it is acceptable: Jolpica's effective burst limit is stricter than the published 4/s; the backoff handled it and the cache means we never need the full download again.

### 2026-12-02 — Status categories (agreed by Cathy and Ashley)
- What we did: each of the 136 status texts maps to one of finished / mechanical / driver_error / collision / other in src/f1whatif/status_map.csv (reviewed by hand; 30 ambiguous rows carry a review note). Three group decisions:
  1. "Retired" → other: the cause is not stated.
  2. Punctures, tyre failures and debris → other: bad luck, but not the car breaking down.
  3. Team errors (Out of fuel, Wheel nut, Refuelling, Fuel rig) → mechanical: not the driver's fault.
- Alternative considered: "Retired" → mechanical; punctures → mechanical.
- What it costs: from 2023 Jolpica labels almost every DNF just "Retired" (2023: 40 of 50, 2024: 43 of 47, 2025: 46 of 55), so those seasons have almost no mechanical DNFs and the luck simulator cannot measure luck for them. Collisions never record who was at fault.
- Why it is acceptable: calling "Retired" mechanical would re-roll crashes as if they were breakdowns, which is worse than admitting we do not know. We state the 2023–2025 limitation on the dashboard, and collisions are an optional Monte Carlo setting.

### 2026-12-02 — Detecting half-points and double-points races
- What we did: for each race, divide each scorer's official points by that era's table value. Flag the race (0.5 or 2.0) only when the winner's ratio AND the median ratio of all scorers round to the same factor.
- Alternative considered: winner's points ÷ table winner points only (the original plan).
- What it costs: races where the two disagree are left at 1 and listed for a human (8 races: 1950s shared drives such as the Indianapolis 500, and Brazil 1983 where 2nd place was disqualified and not reassigned).
- Why it is acceptable: the winner-only rule falsely flagged the 1953 and 1955 Indianapolis 500s (shared drives split points among finishers). The combined rule finds exactly the 7 known cases, checked by hand: Spain 1975, Austria 1975, Monaco 1984, Australia 1991, Malaysia 2009 (all 0.5), Abu Dhabi 2014 (2.0), Belgium 2021 (0.5). All unclear races are before 1991, which is labelled approximate anyway.

### 2026-12-02 — Small additions to the planned schema
- What we did: added results.car_number (in the 1950s one driver could drive two cars in the same race, so driver + race is not unique) and a meta table holding data_version, a fingerprint of the raw files + status map that the Monte Carlo cache will use to detect stale results. Six raw rows have the car number written as the text "None"; we store NULL.
- Alternative considered: drop duplicate driver rows; no data version.
- What it costs: one extra column and a tiny table.
- Why it is acceptable: dropping rows would lose real results; without a version, cached simulations could silently use old data.

### 2026-12-02 — Check: summed points equal official standings (1991–2025)
- What we did: summed each driver's official race + sprint points per season and compared them with official_standings.
- Result: zero mismatches for every season from 1991 to 2025. This confirms the download and flattening are complete before we write our own scoring in Phase 3.

### 2026-12-03 — One scoring function for everything
- What we did: scoring.score_season(results, rules, sprints, quirks) computes every standings table in the project; rules.py holds every points system as a Rules object (points table, sprint table, fastest-lap bonus, best-N).
- Alternative considered: separate scoring code inside each analysis.
- What it costs: nothing extra; the function must handle every era's extras.
- Why it is acceptable: the scoring is written and validated once, so if the official-standings test passes, all three analyses score correctly. score_season works on whole columns (NumPy) so the Monte Carlo can call it thousands of times.

### 2026-12-03 — Validation result: official standings reproduced 1991–2025
- What we did: tests/test_validation.py scores every season from 1991 to 2025 with the real rules and compares with Jolpica's official final standings: every driver's points, and the order of every ranked driver.
- Result: all 35 seasons match exactly, after one fix (below).
- What it does not guarantee: that a re-scored season is realistic, since teams would have raced differently under other rules.

### 2026-12-03 — Final tie-break: earliest best result
- What we did: ties are broken by countback (most wins, then most 2nds, ...); if still tied, the driver who achieved their best result earlier in the season ranks higher.
- Why: the first validation run failed for 1991 (Suzuki vs Bailey, one 6th place each) and 1994 (Wendlinger vs de Cesaris, a 4th and a 6th each). In both, the official table ranks the driver whose best result came first. This only affects drivers far down the table.
- Alternative considered: alphabetical, or leaving those two seasons as known mismatches.
- What it costs: an extra rule we inferred from the data rather than from the FIA rulebook text.

### 2026-12-03 — Drivers without an official position; Schumacher 1997
- What we did: Jolpica gives no position to most 0-point drivers and to Michael Schumacher in 1997 (disqualified from the championship, points kept: 78). The validation checks these drivers on points only.
- What it costs: in our re-scoring, 1997 Schumacher is scored like everyone else, so under another points system he could appear as "champion" even though he was excluded.
- Why it is acceptable: the race results themselves stand; we will mark 1997 with a note in the re-scoring analysis and dashboard.

### 2026-12-03 — Presets keep the real sprint points
- What we did: applying a historical preset (e.g. 1991–2002) to a 2021+ season changes only the Grand Prix table; sprints keep that season's real sprint points.
- Alternative considered: no sprint points under presets from eras without sprints.
- What it costs: a "1991–2002 rules" re-scoring of 2023 is a hybrid.
- Why it is acceptable: it isolates the question we ask (does the race points table change the champion?). Custom rules can set sprint points to zero.

### 2026-12-03 — Pre-1991 scoring is approximate
- What we did: official_rules() before 1991 uses the era's race table and the 1950s fastest-lap point, but not dropped scores (best-N rules changed nearly every year) or shared drives.
- What it costs: pre-1991 standings and some champions differ from the official ones; fastest-lap data only exists from 2004, so the 1950s bonus cannot be applied to 1950s seasons.
- Why it is acceptable: this was a scope decision from the start; those seasons are labelled approximate everywhere.
- Measured: with all results counted, our pre-1991 champion matches the official one in 38 of 41 seasons. The 3 differences are dropped-score seasons: 1950 (Fagioli instead of Farina; fastest-lap points also missing), 1964 (Graham Hill instead of Surtees) and 1988 (Prost instead of Senna). Hill and Prost scored more points in total but lost the title because only their best results counted.

### 2026-12-03 — API: one database connection per request; typed parameters
- What we did: FastAPI opens a fresh SQLite connection for each request and closes it afterwards. Every query parameter has a type and limits (e.g. limit 1–1000), so FastAPI rejects bad input with HTTP 422 naming the field, before our code runs. Unknown seasons/drivers return 404; out-of-scope requests (e.g. /validate for 1988) return 400 with a plain-English message.
- Alternative considered: one shared connection for the whole app; checking parameters by hand.
- What it costs: opening a connection per request is slightly slower (well under a millisecond for a local file).
- Why it is acceptable: SQLite connections cannot be shared safely between threads, and FastAPI may serve requests in parallel. Typed parameters also generate the /docs page automatically.

### 2026-12-03 — Pagination on /data/results
- What we did: limit (default 100, max 1000) and offset, plus total and next_offset in every response.
- Alternative considered: return every matching row at once.
- What it costs: a client wanting all 25,873 rows needs 26 requests at the maximum page size.
- Why it is acceptable: it keeps every response small and fast however large the table grows; this is one of our concrete scalability fixes, along with the indexes on results(season) and results(driver_id).

### 2026-12-03 — Analysis routes are added with their analyses
- What we did: Phase 4 built the data and validation routes; each /analysis/... route is added in the Phase 5 step that writes that analysis.
- Why: the route and the analysis it serves are reviewed together in one pull request.

### 2026-12-03 — Analysis 1: how we compare re-scored and official standings
- What we did: for each season, the new champion is compared with the official one (champion_changed), and the order of the official top 10 is compared using Kendall's tau (1 = same order, 0 = unrelated). flips() repeats this for every season under one points system.
- Alternative considered: Spearman's rank correlation; comparing the whole table instead of the top 10.
- What it costs: tau only looks at the official top 10, so changes further down are ignored.
- Why it is acceptable: the title and the top places are what the question is about; positions far down are often ties between 0-point drivers, which would add noise. Kendall's tau is easy to explain: the share of pairs of drivers that stay in the same order, minus the share that swap.

### 2026-12-03 — Analysis 1: Schumacher 1997 is left out of every re-scored table
- What we did: drivers excluded from a championship (official points but no official position: only Michael Schumacher in 1997) are removed from the re-scored standings, and the response carries a note.
- Alternative considered: keep him in, so he could "win" 1997 under another system.
- What it costs: none of his 1997 results count toward a re-scored title.
- Why it is acceptable: he was disqualified from the 1997 championship as a penalty; no points system would have made him champion.

### 2026-12-03 — Analysis 1: results found
- Built-in check: re-scoring 1991–2025 with the real rules never changes the champion (tau > 0.99 everywhere).
- Titles that change hands from 1991 on: 2008 Hamilton → Massa under 1991–2002 and 1950s/1961–1990 rules (Massa had more wins); 1994 Schumacher → Hill under most other systems; 1999 Häkkinen → Irvine under the 2003–2009 and 2010 tables; 2016 Rosberg → Hamilton and 2025 Norris → Verstappen under 1991–2002 rules.
- Reflection: the flips are not random; each one follows from *how* a driver collected points.
  - 1999 surprised us most: Irvine won fewer races (4 vs 5) but beats Häkkinen by 21 points under the 2010 table (237 vs 216). Häkkinen retired 5 times, Irvine once, and Irvine had five 4th–6th places. The 2010 table pays 12/10/8 for those places (1991–2002 paid 3/2/1), so it rewards consistency more than wins.
  - 2008 goes the other way: Massa had more wins (6 vs 5), so tables that pay mostly for winning (1950s, 1961–1990, 1991–2002) make him champion.
  - 2016 and 2025 under the 1991–2002 table are exact ties on points (136–136 and 165–165), decided by countback: Hamilton and Verstappen had one more win each. A title decided only by the tie-break rule shows how close those seasons were.
  - 1994 was the least surprising: Schumacher started only 14 of 16 races and was disqualified twice, yet still won by 1 point, so almost any other table gives the title to Hill (252 vs 236 under the 2010 table).

### 2026-12-03 — Analysis 1: cumulative-points chart ignores dropped scores
- What we did: the race-by-race chart adds up points as they were won; a custom best_n rule only affects final totals.
- Why it is acceptable: no preset uses best_n; for a custom best_n the final standings are still correct, and the chart shows the season as it unfolded.

### 2026-12-03 — Analysis 2: how we make "nearby" points tables
- What we did: each position's points are multiplied by (1 + e), e ~ Uniform(−delta, +delta), independently per position; then the table is sorted high to low. K = 1000 tables, seed 42, delta 0.2 by default (slider 0–0.5).
- Alternative considered: adding the same amount to every position; changing only the winner's points; not re-sorting.
- What it costs: Uniform noise is a modelling choice (every change up to ±delta equally likely); only the race table is changed, while sprint points and the fastest-lap bonus stay fixed.
- Why it is acceptable: relative (percentage) changes keep the table's shape for any era (8 points or 25 for a win); re-sorting keeps every table a sensible points system (a win is never worth less than 2nd). Changing only the race table isolates the question "does the race points table decide the title?"

### 2026-12-03 — Analysis 2: the reference champion
- What we did: robustness = share of tables in which the champion under the UNCHANGED table still wins. With the default rules=official, that is the real champion.
- Why: it makes delta = 0 give exactly 100% for any starting table (our built-in check), and lets a user ask "how robust would this title have been under the 2010 table?" too.

### 2026-12-03 — Analysis 2: fast scoring with one matrix multiplication
- What we did: for each season we count how many times each driver finished in each position (weighted by the half/double-points multiplier). Points for all K tables = finishes matrix × tables matrix (NumPy). Exact ties are broken by countback order.
- Alternative considered: calling score_season() K times per season.
- What it costs: a second scoring path that could disagree with score_season().
- Why it is acceptable: a test checks that both give the same champion for every season, and it is about 300 times faster (measured for 2008: 3.8 s with score_season, 13 ms with the matrix): all 76 seasons with 1000 tables each take under 1 second, so the dashboard slider responds instantly. This is one of our concrete scalability fixes (vectorize with NumPy).

### 2026-12-03 — Analysis 2: results found (delta = 0.2, K = 1000, seed 42)
- 25 of the 35 titles from 1991 on are fully robust (100%).
- Most fragile: 2007 Räikkönen 56% (Hamilton 30%, Alonso 14%), 2003 Schumacher 57%, 2012 Vettel 59%, 2025 Norris 62%, 1994 Schumacher 65%, 2008 Hamilton 72%.
- 2008 curve: 99% at ±5%, 87% at ±10%, 72% at ±20%, 54% at ±50%: even small changes to the table put Hamilton's title at risk.
- Reflection: robustness measures how much a title depended on the exact points table, not whether it was deserved. A title can be fragile because two drivers were genuinely close.
  - What surprised us is that the winning margin alone doesn't predict robustness. 2008 and 2007 were both won by 1 point, but 2008 is 72% robust and 2007 56%. 2010 (4 points) is 96% robust, while 2012 (3 points) is only 59%. 2016 (5 points) is 83%, below 1999 (2 points) at 92.5%. What matters is whether the rival scored in a different way, through more wins or more minor places, so that reweighting the places helps them.
  - The fragile titles (2007, 2003, 2012, 2025, 1994, 2008) are the famous last-race deciders, which reassured us that the method measures something real.
  - Our view: a title at 100% (25 of 35 since 1991) was won clearly enough that the choice of points table didn't matter. A title near 55–65% was decided by the rules as much as by the racing, which doesn't make it undeserved, because everyone raced under the same known rules.

### 2026-12-03 — Analysis 3: what a re-rolled result is drawn from
- What we did: a result lost to bad luck gets a finishing position drawn at random from the positions the same driver actually finished in that season (bootstrap). Drivers with fewer than 3 finishes also use their teammate's finishes. Option `method=median`: always their middle finish.
- Alternative considered: their grid position; a distribution fitted to all drivers; the position they were running in when they retired (not in our data).
- What it costs: it assumes the lost race would have gone like a typical race for that driver that season, ignoring the circuit and how the race was going. Three finishes is a judgment call for "enough".
- Why it is acceptable: it uses real form from the same season and the same car, needs no invented distribution, and the teammate fallback covers drivers who retired almost every race.

### 2026-12-03 — Analysis 3: insert and shift
- What we did: the re-rolled driver is put in at the drawn place and everyone at or below moves down one. With several re-rolled drivers in one race, they are put in one at a time in random order. The real fastest-lap holder keeps the bonus if their new place still qualifies.
- Alternative considered: giving the driver the points for that place without moving anyone (two drivers would score for the same place).
- What it costs: a rival who really finished ahead keeps that place only if the draw is lower; the rest of the field is assumed to keep its order.
- Why it is acceptable: every race result stays a valid order (one driver per place), so the normal scoring code applies unchanged. A test with a 4-race made-up season checks the result by hand.

### 2026-12-03 — Analysis 3: only unclassified results are re-rolled
- What we did: a result is re-rolled only if the driver was NOT classified and the status category is in `luck` (default: mechanical).
- What it costs: 181 results from 1991 on are classified but mechanical (the driver retired near the end and still counted as finishing), e.g. Massa's engine failure 3 laps from the end in Hungary 2008, classified 17th. These keep their real place.
- Why it is acceptable: a classified result already earned its real points; deciding how much better it "should" have been would need lap data we don't have.
- Data limit: 2023–2025 record almost every retirement as just "Retired" (category other), so with the default settings 2023 has 1 re-rolled result and 2024–2025 have none. Their luck index of 1.0 says nothing about luck. We report `rerolled_results` with every answer so this is visible.

### 2026-12-03 — Analysis 3: speed and the cache
- What we did: all N simulations are run at once with NumPy arrays of shape (N, drivers in the race), one race at a time; ties for the title are broken by countback only in the few simulations that need it. The default results (official rules, mechanical, bootstrap, N = 10,000, seed 42) for 1991–2025 are saved in the mc_cache table by `make precompute` (also part of `make data`), keyed by the parameters and the data_version.
- Alternative considered: a Python loop over simulations (score_season() 10,000 times: minutes per season); caching every new request into the database (the plan said: run custom settings live with N = 2,000 and cache them).
- What it costs: the committed database grows by about 0.4 MB; a cached result is only used if data_version still matches (after `make data` the cache is rebuilt).
- Why it is acceptable: one season at N = 10,000 takes about 0.1 s live, so custom settings need neither a smaller N nor a cache. The API never writes to the database, so running it never changes the committed f1.sqlite. Precomputing all 35 seasons takes about 6 s.

### 2026-12-03 — Analysis 3: checks
- `luck=none` (nothing re-rolled) gives the real champion 100% in every season, and every simulation then equals score_season() exactly for every preset.
- Five seeds give overlapping 95% intervals (2008).
- From N = 5,000 to N = 10,000 no estimate moves by 1 percentage point or more, in any season.
- Known case: Hamilton's 2016 Malaysia engine failure is re-rolled and gives him about 17 points back.

### 2026-12-03 — Analysis 3: results found (default settings, N = 10,000, seed 42)
- Luckiest titles (real champion's probability): 2016 Rosberg 4% (Hamilton 96%), 2003 Schumacher 9% (Räikkönen 49%, Montoya 42%), 2008 Hamilton 18% (Massa 82%), 2009 Button 30% (Vettel 70%), 1991 Senna 40% (Mansell 60%), 1993 Prost 64%, 1994 Schumacher 71%, 1999 Häkkinen 76%.
- 23 of the 35 titles stay at 99% or more (17 at exactly 100%, including 2023–2025, see the data limit above).
- 2008 is fragile in both analyses: 72% robust to the points table, 18% luck index.
- Reflection: we believe the results where one or two specific failures decided a close title. We are more cautious where the whole field's re-rolls drive the answer.
  - Believable: 2016 (Hamilton's Malaysia engine failure, re-rolled, gives him about 17 points and the title in 96% of simulations), 2008 (Massa's Australia engine failure in a 1-point season) and 2009 (Vettel re-rolls a suspension failure and an engine failure; his mean rises from 84 to 93, Button's actual total is 95).
  - Not fully believable, 2003: Schumacher had no mechanical retirement to re-roll, yet his average falls from 93 to 83 points, because 79 re-rolled results across the field are put in ahead of him in some races and push him down. Räikkönen's average also falls (91 to 87), but less. So the 9% says "in a season with fewer breakdowns for everyone, Schumacher's 2-point margin disappears", not that he was lucky in the usual sense. 1991 is similar: Senna's average falls from 96 to 85 while Mansell's three re-rolled failures lift him from 72 to 87.
  - What surprised us: the insert-and-shift rule makes re-rolls cost the leaders points, not only gain points for the driver who broke down. A frontrunner with few breakdowns of their own can still lose a lot. That is a real effect (fewer breakdowns ahead means fewer places gained), but it makes the luck index for seasons with many breakdowns (1990s–early 2000s) partly a measure of how unreliable the whole field was.
  - Data limit we would fix with more time: 2023–2025 label retirements only "Retired", so their 100% means nothing.

### 2026-12-03 — Dashboard: FastAPI + Streamlit instead of Flask
- What we did: kept FastAPI for the API and built the dashboard in Streamlit (Plotly charts). The instructor said Flask is optional.
- Alternative considered: one Flask app serving HTML pages and JSON (as shown in class).
- What it costs: two processes to start (`make api`, `make dashboard`) and two things to host; less control over page layout than hand-written HTML.
- Why it is acceptable: FastAPI checks every parameter from type hints (422 with the field name) and writes interactive docs at /docs for free; Streamlit gives sliders, forms and interactive charts in a few lines of Python, so our time went into the analyses. Keeping them separate also proves the dashboard only uses the API.

### 2026-12-03 — Dashboard: every number comes through the API
- What we did: the dashboard gets data only from `dashboard/api_client.py` (HTTP requests to API_URL, default http://localhost:8000). Each page lists the exact URLs it called in an expander. A test fails if any dashboard file imports our analysis code, the API code or sqlite3.
- Alternative considered: importing the analysis functions directly (faster, no server needed).
- What it costs: the API must be running; each page makes 1–27 requests.
- Why it is acceptable: it is the project requirement, it means anyone can check our numbers with the same URLs, and a hosted dashboard can point at a hosted API by changing API_URL. Answers are cached for an hour (st.cache_data), so moving between pages doesn't repeat requests; the Overview's 26 pages of results load in under a second locally.

### 2026-12-03 — Dashboard: page files live in dashboard/views/, not dashboard/pages/
- What we did: the menu (with sections) is built with st.navigation in app.py; the page files are in views/.
- Why: Streamlit treats a folder named pages/ as an automatic page list. With both, opening a page's link directly skipped app.py (no sidebar sections, no API status). We found this while clicking through the pages.

### 2026-12-03 — Dashboard: charts and accessibility
- What we did: Okabe-Ito colour-blind-safe palette; the real champion is always orange AND marked "★ real champion" in the legend or label; every axis has a title with units; every chart has a one-line "What to look for" caption; chart titles are written above the charts.
- Choices of chart: line chart of cumulative points (shows when a title was decided, which a final-standings bar hides); heatmap for the flip grid (season × points system at a glance); bars with 95% error bars for title chances; overlaid histograms for the top two's final points; convergence line on a log scale.
- Testing: tests/test_dashboard.py runs every page with Streamlit's AppTest against our real API in-process (FastAPI's TestClient instead of HTTP), and checks the API-down message, the 422 message for a bad custom table, and that each page lists its API calls.
- Reflection: we haven't tested the dashboard with outside users yet. These are the changes from our own walkthrough, to check with a classmate before the defense.
  - Luck simulator histogram: the two overlaid distributions mix into a brown area where they overlap, which makes it hard to see whose bars are whose. We would draw them as outlines (step lines) or side by side, using the same orange and blue.
  - Flip grid and the robustness "who wins" table: hover text and table rows show driver IDs (`hamilton`, `massa`) instead of full names, because those API routes return only IDs. We would add names to the API responses.
  - Overview "How did races end?" stacked area: the thin bands (collision, driver error) are hard to compare over time. Small multiples (one line per category) would be easier to read.

### 2026-12-03 — Hosting: API on Render, dashboard on Streamlit Community Cloud
- What we did: the API runs as a free Render web service described in `render.yaml` (start command `uvicorn api.main:app --host 0.0.0.0 --port $PORT`, health check /health). The dashboard runs on Streamlit Community Cloud from `dashboard/app.py`, with its own small `dashboard/requirements.txt` (streamlit, plotly, pandas, requests) and `API_URL` in its secrets. The database ships inside the repo, so the API starts without downloading anything.
- Alternative considered: one host for both (e.g. two Render services, or a single server); a paid always-on plan.
- What it costs: free services sleep (Render after 15 minutes idle; about a minute to wake), and Render's free plan has 0.1 CPU, so the first visit to the "every season" analyses is slow (the flip grid can take 20–30 s). A private repo would make the dashboard private (viewers must sign in).
- Why it is acceptable: both are free and redeploy on every push to main, and the split matches our design: the hosted dashboard really does reach the data only through the hosted API's public URL. The dashboard caches answers for an hour, and the default Monte Carlo results come precomputed.
- How we checked before deploying: a fresh copy of the repo with two separate clean environments, one with only requirements.txt running Render's exact start command, one with only dashboard/requirements.txt (no fastapi or scipy installed) reading API_URL from a secrets file. The luck simulator page loaded with live data through that address, and stopping the API gave the "can't reach the API" message on the next page.
- Deployed 2026-12-03: API at https://f1-whatif-api.onrender.com, dashboard at https://f1-whatif-bis634.streamlit.app (sidebar confirms "API connected" to the Render URL). On the free API, /validate took 6.5 s against 0.3 s locally (about 20 times slower), as expected for 0.1 CPU.
- While the repo is private, the dashboard is private too (viewers must be invited by email and sign in); we will make the repo public or invite the graders, depending on what the instructor allows.

### 2026-12-03 — Speed: save the slow "every season" answers in advance
- What we did: `make precompute` now also saves the answers of the three routes that re-score every season (`/validate`, `/analysis/flips` for every points system with and without half-points races, `/analysis/robustness` for every slider position) in the mc_cache table, keyed by the parameters and data_version (`src/f1whatif/saved.py`). Any other setting is computed once and kept in the API's memory (at most 200 answers). The dashboard rounds the slider value to 2 decimals so it asks for exactly the saved setting.
- Why: on the free hosted API (0.1 CPU), /validate took 6.5 s and each flips call several seconds; the re-scoring page needs five flips calls, so its first visit could take about a minute.
- Alternative considered: computing these when the API starts (it would make every wake-up slower, and the free API wakes up often); a bigger paid server.
- What it costs: the committed database grows by about 0.3 MB (24 saved answers), and after changing the data we must run `make precompute` (part of `make data`; a test fails if a saved answer is missing).
- How we checked: the 19 slow API answers (all 12 flips settings, validation, robustness at several settings) were saved from the old code and compared byte for byte with the new code, both computed and saved: identical. Locally a flips call went from about 550 ms to 2 ms.

### 2026-12-03 — Dashboard: racing-inspired look
- What we did: a dark "asphalt and carbon" theme with a racing-red accent (`.streamlit/config.toml`), the Titillium Web font (free, Google Fonts), our own chequered-flag logo (`dashboard/assets/logo.svg`), a chequered strip and a short race-style label above every page title (e.g. "Analysis 2 · sensitivity"), and five red starting lights on the Overview page. Three colours that only worked on a white background were changed (pipeline diagram, flip-grid "no change" cells, 95% interval whiskers).
- What we kept: every chart still uses the colour-blind-safe Okabe-Ito palette, and the real champion is still orange plus "★ real champion". The red accent is only used for buttons, sliders and decoration, never to encode data. Page titles stay plain so the purpose of each page is clear.
- Alternative considered: Formula 1's own logo, font and exact brand red. Rejected: they are trademarks, our About page says we are not affiliated, and the project should not look official.
- What it costs: dark themes reduce contrast for some readers, so the text colour (#F1F1F3 on #0E0E11) is kept near-white; the fonts load from Google Fonts (the site falls back to a standard font if that fails).

### 2026-12-03 — Outside code review (Codex): what it found and what we changed
We gave a second AI tool (OpenAI Codex) a written brief of the project and asked it to review the code only, without changing anything. It reproduced our headline numbers (35/35 validation, the flips, robustness and luck indexes) and reported the issues below. We checked each one ourselves before fixing it.

1. **Disqualified drivers counted as finishers (cleaning).** Jolpica lists a few disqualified drivers with a numeric position: Russell, Belgium 2024 (20th); Hamilton and Leclerc, USA 2023 (19th, 20th). We counted any numeric position as a finish, so a custom table with 19 or 20 scoring places gave them points, and their luck-simulator pools and countback included those places. We also found Lauda, USA 1972 (19th, status "Not classified"). **Fix:** a numeric position is not a finish when the status is Disqualified, Excluded or Not classified (4 rows; `position_text` still keeps the provider's value, and the cleaning log reports the count). The database was rebuilt from the raw cache (no new download) and the saved answers recomputed. **Effect:** none on anything we report: validation still 35/35, all 24 saved flips/robustness/validation answers are byte-for-byte identical, and no luck index changed, because these places never score under any real points table. Regression tests: Belgium 2024 in the database, and a 20-place table through the API.
2. **Rounding before ranking (scoring).** `score_season()` rounded totals to 3 decimals before sorting, so a custom table with tiny values (the 2010 table × 0.0000001) made Rosberg's and Hamilton's 2016 totals equal and countback picked Hamilton. **Fix:** rank on the exact totals (compared relative to the largest total, so float noise in the 15th digit doesn't matter), round only for display. Test: multiplying the table by 0.0000001 or 10,000,000 never changes the order.
3. **Negative seeds crashed (500).** NumPy rejects negative seeds. **Fix:** `seed` must be ≥ 0 on the three routes, so a bad value gets the documented 422.
4. **The luck page mixed the user's settings with the defaults.** The convergence chart always used the default model, and the column "real points" showed points under the selected rules (83/80 for Massa/Hamilton under the 1991–2002 table, not the real 97/98). **Fix:** `/analysis/montecarlo/convergence` now takes the same `rules`, `luck` and `method` as `/analysis/montecarlo` (same seed, so its last point equals the shown title chance), and the dashboard labels that baseline "points, no re-rolls" with a caption explaining it.
5. **Confidence interval (statistics).** The normal approximation p ± 1.96·√(p(1−p)/n) collapses to [0, 0] or [1, 1] when a driver wins none or all simulations, as if there were no uncertainty. **Fix:** the Wilson score interval (0 of 10,000 wins gives [0, 0.0004]). Probabilities and luck indexes are unchanged; the intervals near 0 and 1 widen slightly. It still measures only simulation noise, not whether the model is right.
6. **Scalability of the Overview page.** It downloaded every result (26 requests of 1,000 rows; 52 at 2N, 259 at 10N). **Fix:** new `GET /data/summary` returns per-season counts computed in SQL: the Overview now makes 2 requests whatever the data size.
7. **Dev Container started only the dashboard.** In GitHub Codespaces every page would say "Can't reach the API". **Fix:** `.devcontainer/devcontainer.json` now starts the API (port 8000) and the dashboard (port 8501).
- Also changed, found while fixing item 1: `data_version` now includes a cleaning-rules version number (`CLEANING_VERSION` in clean.py), so changing a cleaning rule invalidates saved answers even when the raw files are the same.
- Not changed here: the design document, screenshots and author contribution statement (Codex marked them missing; they are Phase 7), and the scalability write-up for the design document.
- TODO(us): what this review taught us (e.g. that 35/35 validation could not catch item 1, because those places never score under real rules).

### 2026-12-03 — Dashboard: chequered finish on the title-race chart
- What we did: a chequered strip (and a "🏁 Finish" label) just after the last race on the re-scoring page's cumulative-points chart (`ui.finish_line`).
- Why it is acceptable: it is decoration only. It encodes no data and sits to the right of the last points, so it never hides a line; it also points the eye to where the title is decided (the gap at the finish). We decided against a racing-car mouse cursor (it makes it unclear where you are pointing on a chart) and against restyling the charts themselves, which keep the colour-blind-safe palette.

### 2026-12-03 — Second outside review: two follow-up bugs
We asked the same reviewer (Codex) to check the fixes above. It confirmed them (172 tests, 35/35 validation, the summary route, 422 for negative seeds, convergence following the settings) and found two cases the first fixes missed.

1. **The luck simulator re-rolled penalties.** Disqualifications have the status category `other`, so ticking "other" re-rolled them as if they were bad luck (e.g. Russell, Belgium 2024). The first fix only stopped them counting as *finishes*. **Fix:** results with status Disqualified, Excluded or Underweight (a car disqualified for failing the weight check) are never re-rolled, whatever `luck` says: 61 results from 1991 on (`PENALTIES` in montecarlo.py). With "other" ticked, 318 results can now be re-rolled instead of 379. **Effect:** none on the default results (they only re-roll mechanical failures): all 35 saved seasons still equal a fresh run.
2. **Rounding could still create a false tie.** Our first fix compared totals to 9 significant digits. With the 1991-2002 table plus 0.000000001 × the 2010 table, Rosberg and Hamilton (2016) both have 136 points plus 0.000000385 vs 0.000000380, which 9 digits cannot tell apart, so countback picked Hamilton. **Fix:** ranking now uses exact fractions: each race's points are taken as written (0.1 is exactly 1/10) and added exactly, so a tie means the totals are truly equal and no tolerance is needed. Displayed points are unchanged. Cost: re-scoring all 76 seasons takes 0.67 s instead of 0.55 s. **Effect:** none on real points tables (whole and half points are exact either way): every saved answer still equals a fresh computation.
- What we learned: a fix needs a test for the general rule, not only the example that was reported. Both new tests check the rule (no penalty is ever re-rolled; tiny differences on top of a tie still decide), The robustness analysis and the luck simulator rank with their own fast NumPy code and accept only the preset tables, not custom ones. The luck simulator therefore only ever adds whole and half points, which are exact. Robustness adds random non-round values, where two drivers with different results practically never tie exactly. A test checks that both pick the same champion as score_season() for every season.

### 2026-12-03 — Scalability: measured at N, 2N and 10N
- What we did: `make benchmark` (`scripts/benchmark_scaling.py`) copies the database, adds 1 or 9 renumbered copies of every season (2N = 51,746 results, 10N = 258,730), and times every main API route as the dashboard calls it, with saved answers switched off (worst case), plus peak memory, database size and download time. It never changes `data/f1.sqlite` (a test checks this). Full results: `docs/scalability_benchmark.md`.
- Results (laptop; the free hosted API is about 20× slower):
  - Linear (10× data ≈ 10× time): all-season flips 0.72 → 7.0 s, all-season robustness 1.0 → 11.0 s, summary counts 0.02 → 0.20 s, database 2.9 → 29 MB, download time at our safe rate 0.9 → 8.6 h.
  - Constant: one page of results, re-scoring one season, Monte Carlo for one season (0.1 s), and any saved answer (0.003 s at every size). This is why saving answers in advance is our main fix for the hosted site.
  - Faster than linear: fetching every result page by page (the old Overview), 0.55 → 22.4 s (41× for 10× the data), because every page re-sorts the whole table and OFFSET skips all earlier rows. The dashboard no longer does this (`/data/summary`). Next fix for API users: keyset pagination.
  - Validation seemed faster than linear (21×) only because the copies count as post-1991 seasons (719 validated instead of 35); per season it stays at about 9 ms.
  - Monte Carlo memory grows with the number of simulations (about 1.7 MB per 1,000; 170 MB at 100,000), which is why the API caps n at 20,000 on a 512 MB server. Next fix: run simulations in batches.
- What it costs: the copies are scored with modern rules, so the benchmark measures time and memory, not answers; one run per cell (a few percent of noise).

### 2026-12-03 — Dashboard: race-car cursor, tab icon, starting-lights animation, timing-tower standings
- What we did: our own race-car cursor (`dashboard/assets/car-cursor.svg`); a race-car tab icon; the Overview's five starting lights now come on one by one and go out ("LIGHTS OUT"); and the re-scoring standings read like a TV timing tower (P1, P2, …, and a "gap to leader" column such as "+3 pts").
- How it stays readable: the car shows only on plain page areas. Buttons and links keep the hand pointer, text boxes the I-beam, and the Plotly charts their crosshair, so the cursor never makes it unclear where you are pointing on a chart. The car's nose is the click point. The animation is decoration only and stays still for anyone who turned on "reduce motion" in their system settings. The timing tower is still a sortable table (positions are numbers shown as "P1"), and the gap column adds information: how close each title was.
- Alternatives we rejected: team colours (they would clash with the colour-blind-safe palette), real circuit maps, logos or the official F1 font (trademarks; the site says it is not affiliated), and restyling the charts themselves.

### 2026-12-03 — Dashboard: race-car cursor removed
- What we did: removed the race-car mouse cursor added earlier today (`car-cursor.svg` and its CSS). The tab icon, starting lights and timing-tower standings stay.
- Why: after trying it on the live site we preferred the normal pointer. A custom cursor adds little information, and the familiar pointer is clearer for every visitor.

### 2026-12-03 — Dashboard: three readability fixes
These were known issues we had written down in our reflection on the dashboard.
- **Luck simulator histogram.** The two drivers were drawn as solid, see-through bars, and where they overlapped the colours mixed into an unreadable brown. Now each driver is a step outline (thick line along the top of its bars) with a light fill, so both shapes stay visible; e.g. Massa's two-humped 2008 distribution is now clear behind Hamilton's.
- **Driver names instead of IDs.** The flip-grid hover and the robustness "who wins" table showed IDs such as `hamilton → massa`. The API now returns names too (`champion_official_name` and `champion_new_name` in `/analysis/flips`, `driver_names` in `/analysis/robustness`), so the dashboard shows "Lewis Hamilton → Felipe Massa". The saved answers were re-saved: all 59 have identical numbers, only the names were added.
- **Robustness "who wins" table.** Its percentage bars were cut off in the narrow column, so it now shows plain percentages (72.3%, 27.7%) in a wider column.
- Also corrected a caption that still said "black whiskers" (they have been light grey since the dark theme).

### 2026-12-03 — Deploy order bug: the dashboard cached old API answers
- What happened: after the readability fixes were merged, the live Re-scoring and Title robustness pages crashed with a KeyError. The dashboard (Streamlit Cloud) redeployed before the API (Render) did, fetched answers from the old API without the new driver-name fields, and cached them for an hour; the new page code then looked for fields that were not there. Reported by the outside reviewer; we reproduced it on the live site.
- Fix: (1) both pages fall back to driver IDs when a name field is missing, so an older answer can never crash them; (2) the affected cached functions in `api_client.py` carry a "response vN" comment. Streamlit's cache key includes each cached function's source code (checked in its source: `inspect.getsource`), so changing that comment retires the old cached answers on the next deploy. A test runs both pages against answers with the names removed: it fails on the old code and passes now.
- Lesson: the dashboard and the API deploy separately, so for a few minutes after a merge the new dashboard can talk to the old API. Changes to API answers should only add fields, and the dashboard should treat new fields as optional.

### 2026-12-03 — Dashboard: champions wall, podium, race-control messages
- **Champions wall (Overview):** every world champion 1950–2025 as small timing-board cards (year, name, wins, official points), with a caption: 35 different champions, most titles Lewis Hamilton and Michael Schumacher (7 each). The data comes from `/data/summary`, which now also returns each season's official champion, so the Overview still makes one request. The new fields are optional and the page skips seasons without them (the lesson from the deploy-order bug).
- **Podium (Luck simulator):** the three most likely champions on a P2–P1–P3 podium above the probability chart (2008: Massa 81.6%, Hamilton 18.4%, Räikkönen 0.0%). Names and percentages are text, with a screen-reader label; the bar chart with 95% intervals stays the main chart.
- **Race-control messages:** errors are a red flag (🚩), cautions a yellow flag (🟡: approximate pre-1991 seasons, too few re-rolled results), all-clear a green flag (🟢: API connected, all seasons validated), and Schumacher's 1997 exclusion a black flag (🏴, which in F1 means disqualification). The wording and the information are otherwise unchanged.
- Why acceptable: each adds information or keeps it the same; nothing encodes data by colour alone.

### 2026-12-03 — Deploy order, second time: the dashboard now heals itself
- What happened: after the champions wall was merged, the new dashboard again started about 45 seconds before the new API, received a summary without the champion fields and cached it for an hour. Thanks to the fallback from the previous fix the page did not crash, but the champions wall stayed hidden.
- Fix: `api_client.forget_if_incomplete()`. When a page notices that an answer lacks fields it expects (champions in `/data/summary`, names in flips and robustness), it drops that function's cached answers, so the next page load asks the API again; the Overview tells the visitor to reload. A test feeds the Overview an old-style summary and checks that it does not crash and that the next load fetches a fresh answer.
- Lesson: falling back safely (previous fix) stops crashes; refusing to keep an incomplete answer stops it from lasting. Both are needed because the dashboard and the API deploy separately.

### 2026-12-08 — Added the 2026 season
- What we did: waited until the season was over and the results had settled, then set `LAST_SEASON = 2026` and downloaded only the new season (9 requests; every older page came from the cache). Cleaned, re-saved the precomputed answers, and updated the tests and text that said 76 seasons or 1950–2025.
- Why we waited: the downloader keeps every page forever, so an unfinished or not-yet-corrected season would be frozen. It mattered: on race day (Dec 6) Jolpica listed Russell with 292 points; by Dec 8 a correction made it 294.
- Checks: no new status texts (every 2026 retirement reason was already in `status_map.csv`); no 2026 race paid half or double points; our scoring reproduces the official 2026 standings exactly (champion Andrea Kimi Antonelli, 442 points, 10 wins), so validation is now **36/36 seasons (1991–2026)**. No title flips changed, and 26 of 36 titles from 1991 are fully robust.
- Data limit: 2026 also records almost every retirement as just "Retired" (79 results), so with the default settings the luck simulator re-rolls nothing in 2026 and its 100% luck index says little, as for 2023–2025.
- Now: 77 seasons, 1,172 races, 26,379 results, 820 drivers, 36 different champions. The scalability benchmark was measured on the 76-season data; 2026 adds about 2%, which changes none of its conclusions, so we did not re-run it.

### 2026-12-08 — Final check of the live site, cleanup, and code comments
- Live check: every API route (66 requests, including bad inputs, which return the documented 400/404/405/422 errors) and every dashboard page load without errors. The heaviest non-default settings (robustness at k = 10,000 for every season, or Monte Carlo at n = 20,000 with every bad-luck category) take about 1 s on a laptop and about 15–20 s on the free host, within the dashboard's 2-minute limit.
- Removed what nothing used: a chart helper (`ui.empty_figure`), a constant (`LUCK_CATEGORIES`), two unused imports, two empty placeholder files (`data/.gitkeep`, `tests/fixtures/.gitkeep`), and about 200 lines of generic `.gitignore` entries for tools we don't use.
- Fixed two leftovers from adding 2026: the Data explorer opened on 2025 (it now opens on the latest season), and the loading message said 26 pages of results (now 27).
- Comments: added explanations to every main part of the code (what each step does and why), and wrote all comments as `#comment` (no space after `#`) for one consistent style. Code behaviour is unchanged, and all 188 tests pass.
- Follow-up the same day: the sidebar's "API connected" link opens the API's home address, which answered `{"detail": "Not Found"}` because no route lived there. Harmless, but it looked broken. The home address now redirects to the interactive docs (`/docs`); it is hidden from the route list, so `/docs` still shows the same 13 routes. One new test (189 in total).
