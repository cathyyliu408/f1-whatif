# F1 What-If Simulator — Design Document

BIS 634 Final Project · Cathy Liu and Ashley Huang

- **Repository:** https://github.com/cathyyliu408/f1-whatif
- **Live dashboard:** https://f1-whatif-bis634.streamlit.app
- **API** (interactive documentation at `/docs`): https://f1-whatif-api.onrender.com
- **Full API reference:** [`docs/api.md`](https://github.com/cathyyliu408/f1-whatif/blob/main/docs/api.md)

## Contents
1. [Dataset and why it is interesting](#1-dataset-and-why-it-is-interesting)
2. [Data acquisition](#2-data-acquisition)
3. [Permissions and ethics](#3-permissions-and-ethics)
4. [Data provider quality](#4-data-provider-quality)
5. [Storage format and why](#5-storage-format-and-why)
6. [Cleaning decisions and tradeoffs](#6-cleaning-decisions-and-tradeoffs)
7. [Analyses](#7-analyses)
8. [API design and how the dashboard uses it](#8-api-design-and-how-the-dashboard-uses-it)
9. [Dashboard design](#9-dashboard-design)
10. [Scalability](#10-scalability)
11. [Limitations and failure modes](#11-limitations-and-failure-modes)
12. [Screenshots](#12-screenshots)
13. [Use of tools](#13-use-of-tools)
14. [Author contribution statement](#14-author-contribution-statement)
15. [References](#15-references)

---

## 1. Dataset and why it is interesting

For this project, we used historical Formula 1 (F1) race data from 1950 to 2026, obtained through the Jolpica-F1 API [1]. The dataset contains 26,379 individual driver results across 1,172 races and 77 seasons. It includes information on drivers, constructors, starting positions, finishing positions, points awarded, and race completion statuses. The dataset is not trivial to work with: the scoring rules changed many times over 77 seasons, the reasons races ended are recorded as 136 different free-text statuses, and early seasons include shared cars and races that paid half points, all of which required cleaning decisions (Section 6).

We selected this dataset because of the changes in championship scoring systems throughout F1 history and the potential influence of mechanical failures on championship outcomes. For example, Lewis Hamilton won the 2008 Drivers' Championship by a single point over Felipe Massa. Given this narrow margin, we were interested in determining whether applying a different scoring system or accounting for mechanical failures could have changed the outcome. The availability of historical race results and official championship standings also allowed us to evaluate the accuracy of our scoring algorithm before conducting our hypothetical analyses.

### 1.1 Descriptive Summary

Before the analyses, the Overview page of our dashboard summarizes the dataset. The calendar grew from 7 races in 1950 to 24 in 2025 (23 in 2026), so a single race now carries less weight in a championship. The number of drivers per season ranged from 108 in 1953, when many one-off entries took part, to about 20 to 25 in recent seasons. Thirty-six different drivers won the championship between 1950 and 2026, with Michael Schumacher and Lewis Hamilton winning the most titles (seven each).

Of the 26,379 race results, 15,988 (60.6%) were finishes, 6,547 (24.8%) mechanical failures, 1,841 (7.0%) driver errors, 1,123 (4.3%) other outcomes, and 880 (3.3%) collisions. Reliability changed dramatically over time:

| Decade | Mechanical failures | Finishes |
|---|---:|---:|
| 1950s | 37.6% | 50.3% |
| 1960s | 37.8% | 47.0% |
| 1970s | 31.8% | 51.2% |
| 1980s | 38.9% | 43.8% |
| 1990s | 30.4% | 50.2% |
| 2000s | 18.7% | 67.9% |
| 2010s | 10.3% | 80.4% |
| 2020s | 2.9% | 85.0% |

This trend matters for our Monte Carlo analysis (Section 7.3): in earlier decades, mechanical failures affected roughly a third of all results, so luck had much more opportunity to decide a championship than it does today.

### 1.2 Pipeline Overview

The project is a six-stage pipeline. Each stage is a separate part of the code, and each stage only passes its output to the next one.

| Stage | What happens | Code | Output |
|---|---|---|---|
| 1. Acquire | Download race results, sprint results, and final standings for every season from the Jolpica-F1 API (Section 2) | `src/f1whatif/acquire.py` | 395 raw JSON files in `data/raw/` (about 16 MB; kept locally and not committed) |
| 2. Clean | Flatten the JSON into tables, convert types, check for duplicates, mark classified results, group statuses, and flag half/double-point races (Section 6) | `src/f1whatif/clean.py`, `src/f1whatif/status_map.csv` | Cleaned tables and the cleaning log |
| 3. Store | Write everything to one SQLite database with indexes (Section 5) | `src/f1whatif/db.py` | `data/f1.sqlite` (10 tables, 3.7 MB; committed) |
| 4. Analyze | Score seasons, validate against official standings, and run the three analyses; save the answers the dashboard uses by default (Section 7) | `src/f1whatif/scoring.py`, `rules.py`, `validation.py`, `analyses/`, `saved.py` | Results computed on request, plus 60 saved answers in the `mc_cache` table |
| 5. API | Serve the data and every analysis as JSON (Section 8) | `api/main.py` (FastAPI) | 14 documented routes |
| 6. Dashboard | Show the data and analyses with interactive controls, using only the API (Section 9) | `dashboard/` (Streamlit) | 9 pages |

The `tests/` folder holds 190 automated tests covering every stage, and `scripts/benchmark_scaling.py` produces the scalability measurements in Section 10. Running `make data` performs stages 1, 2, 3, and the saving step of stage 4 in order.

## 2. Data acquisition

We acquired our data through the Jolpica-F1 API using Python. We retrieved historical Grand Prix results, sprint race results, and official driver championship standings. The API returned data in JSON format, which we subsequently processed and converted into relational tables.

Since the API limits the number of records returned per request, we implemented pagination to retrieve the complete dataset. We also introduced delays between requests to remain within the provider's rate limits. When requests failed due to rate limits or temporary server errors, our acquisition script automatically retried them using exponential backoff, progressively increasing the waiting time between attempts.

We cached the raw JSON responses locally to avoid repeatedly downloading previously acquired data. This allowed us to resume interrupted downloads and repeat the cleaning process without making additional API requests. However, caching introduces the possibility of retaining outdated records when the provider makes historical corrections. Consequently, previously downloaded data may need to be refreshed when updating the database.

### 2.1 Reproducing the Acquisition

For each season, we downloaded three Jolpica-F1 endpoints: race results, sprint results (from 2021), and the final driver standings. Each request returns at most 100 rows, so our script requests successive pages until a season is complete (395 pages for 1950 to 2026). To stay within the provider's limit of 500 requests per hour, the script waits at least 0.25 seconds between requests and makes no more than 450 requests in any rolling hour. If the provider responds with a rate-limit error (HTTP 429) or a server error, the script waits and retries, doubling the wait each time and respecting the provider's Retry-After header. Every response is saved as a JSON file, and files that already exist are never downloaded again.

The full pipeline can be reproduced from the repository with these commands:

```bash
pip install -r requirements.txt
make data        # download, clean, and build data/f1.sqlite (about 1 hour the first time)
make api         # start the API at http://localhost:8000
make dashboard   # start the dashboard at http://localhost:8501
make test        # run the 190 automated tests
```

Because the finished database is committed to the repository, the API and dashboard can also be run without downloading anything.

## 3. Permissions and ethics

The Jolpica-F1 dataset is available under the Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International license (CC BY-NC-SA 4.0) [1, 2]. This license permits the use, modification, and redistribution of the data for noncommercial purposes, provided that appropriate attribution is given, modifications are indicated, and adapted materials are distributed under the same license. Our use meets these conditions, so we have permission to use the data and to share our results with the instructor and the class: the project is noncommercial, and our repository's README attributes Jolpica-F1, lists the changes we made to the data, and shares our database under the same license.

Our project uses publicly available motorsport information for educational and noncommercial purposes. Although the dataset contains driver names and historical performance records, it does not contain protected health information (PHI) or other restricted personal information. We attributed Jolpica-F1 as our data source and identified our website as an independent project with no official affiliation with Formula 1.

We also considered the implications of presenting hypothetical championship outcomes. Since our simulations rely on assumptions about how drivers would have performed under different circumstances, we distinguished simulated results from official historical outcomes to avoid misrepresenting driver performance or suggesting that an alternative championship outcome was certain.

## 4. Data provider quality

Jolpica-F1 is the community-maintained successor to the Ergast API, which many Formula 1 projects used before it was retired. It provides documented API endpoints and structured historical racing data. Each response also carries paging metadata (the total number of rows, the page size, and the offset), which our downloader uses to know when a season is complete. The availability of consistent identifiers for drivers, constructors, seasons, and races allowed us to connect records across multiple tables. The provider also clearly specifies its data licensing requirements and API usage restrictions, which helped us determine whether the dataset was appropriate for our project.

The dataset is updated as new race results become available and historical corrections are made. However, Jolpica-F1 is a volunteer-maintained service that does not guarantee continuous availability, advance notice of changes, or complete data accuracy [1].

One limitation we encountered was inconsistency in the level of detail provided for race completion statuses across seasons. Earlier records frequently identified specific mechanical failures, while more recent records often described drivers as having retired without specifying the underlying cause. For example, 46 of the 55 unclassified results in 2025 were recorded as "Retired." This distinction was particularly important for our Monte Carlo analysis because identifying mechanical failures depended on the information provided by the data source.

To improve reproducibility, we cached the original API responses locally and included the cleaned SQLite database, with a version fingerprint of the data it was built from, in our GitHub repository. The raw cache itself (about 16 MB) is not committed, because `make data` can rebuild it. This allows users to reproduce our analyses using the same dataset even if the provider subsequently modifies historical records or becomes temporarily unavailable. We also compared our calculated championship standings with the published standings obtained from Jolpica-F1. Although this provided a way to evaluate our scoring algorithm, both datasets originated from the same provider, limiting our ability to identify errors shared across the source data.

## 5. Storage format and why

We standardized the nested JSON responses by converting them into structured relational tables and storing them in a SQLite database. The database consists of ten tables containing seasons, race information, individual driver results, sprint results, race status classifications, scoring exceptions, official championship standings, cleaning records, precomputed analyses, and database metadata.

We selected SQLite because our dataset is relatively small and the application primarily retrieves existing historical records. Users can modify scoring parameters and run simulations without permanently changing the underlying race results. SQLite supports SQL queries, indexing, and joins while storing the entire database in a single file. This simplified deployment because we could include the database alongside our FastAPI application without maintaining a separate database server.

Although CSV files would have been sufficient to store the dataset, retrieving specific seasons and combining information across multiple files would have required additional processing. A database management system such as PostgreSQL would provide greater support for concurrent writes but would introduce additional hosting and maintenance requirements. Given the size of our dataset and the predominantly read-only nature of our application, SQLite provided the functionality required for our project with relatively little administrative overhead.

We also separated race-level information from individual driver results to reduce unnecessary duplication. For example, the race name, date, and circuit are stored in the `races` table, while individual driver performances are stored in the `results` table. These tables can be joined using the season and race round.

The main table, `results`, has one row per driver per race. Its columns are:

| Column | Type | Meaning |
|---|---|---|
| `season`, `round` | integer | Year and race number within the season |
| `driver_id`, `driver_name` | text | Jolpica driver identifier (for example, `hamilton`) and full name |
| `constructor_id` | text | Team identifier (for example, `ferrari`) |
| `car_number` | integer | Car number; needed because 1950s drivers could drive two cars in one race |
| `grid` | integer | Starting position |
| `position_text` | text | Official result as published: a number if classified, otherwise R (retired), D (disqualified), or W (withdrawn) |
| `finish_pos` | integer | Finishing position if classified, otherwise null |
| `classified` | integer | 1 if the driver was classified (and so scores points by position), otherwise 0 |
| `points_official` | real | Points awarded in the official championship |
| `laps` | integer | Laps completed |
| `status` | text | Original race status from the provider (for example, "Engine" or "+1 Lap") |
| `status_category` | text | Our grouping of the status: finished, mechanical, collision, driver_error, or other (Section 6.3) |
| `fastest_lap_rank` | integer | 1 if the driver set the race's fastest lap; null when not recorded |

The `/schema` route of our API returns the same description for every table and column.

## 6. Cleaning decisions and tradeoffs

### 6.1 Data Type Conversion and Missing Values

Several numerical variables in the original JSON responses were stored as text. We converted variables such as season, race round, starting position, finishing position, and points into appropriate numerical data types to support calculations and comparisons. We retained decimal values for championship points because some historical races awarded fractional points.

We also converted missing numerical values into null values. For example, six records contained car numbers represented by the string "None." Assigning these records a numerical value of zero would have introduced an artificial identifier. Preserving missing values allowed us to distinguish unavailable information from legitimate numerical values.

The table below summarizes the missing values that remain in the `results` table after cleaning. None of them were imputed, because each has a known cause and none is needed by our analyses in the rows where it is missing.

| Column | Missing values | Why they are missing |
|---|---:|---|
| `car_number` | 6 | Not recorded by the provider |
| `finish_pos` | 9,732 | By design: the driver was not classified, so there is no official finishing position |
| `fastest_lap_rank` | 17,164 | Fastest-lap data exist only from 2004 (16,748 earlier results), plus 416 results since 2004 in which the driver did not set a lap time |
| All other columns (points, status, laps, grid, constructor) | 0 | — |

### 6.2 Duplicate Records

Since we retrieved data through multiple paginated API requests, we checked for duplicate records that could have resulted from overlapping responses. We identified duplicates using a combination of season, round, driver ID, and car number.

Including the car number was necessary because drivers in earlier F1 seasons could compete in multiple cars during the same race. For example, Alberto Ascari appeared in two separate records during the 1950 Italian Grand Prix after competing in cars 16 and 48. Identifying duplicates using only the driver, season, and round would have incorrectly removed one of these legitimate observations.

Our duplicate check did not identify any duplicate records in the current dataset, and all 26,379 driver results were retained. We maintained this preprocessing step to prevent potential duplication during future data updates.

### 6.3 Standardization of Race Completion Statuses

The original dataset contained 136 unique race status descriptions. To simplify our analyses, we manually reviewed these descriptions and assigned them to five categories.

| Category | Status texts | Race results | Examples |
|---|---:|---:|---|
| Finished | 33 | 15,988 | Finished the race, or completed it one or more laps behind the winner ("+1 Lap") |
| Mechanical failure | 74 | 6,547 | Engine, gearbox, transmission, hydraulics |
| Collision | 2 | 880 | Collision, collision damage |
| Driver error | 3 | 1,841 | Accident, spun off |
| Other | 24 | 1,123 | Unspecified retirement ("Retired"), disqualification, withdrawal, puncture, illness |
| **Total** | **136** | **26,379** | |

Grouping these descriptions allowed us to analyze race outcomes consistently across seasons and provide users with the option to select which incidents should be included in the Monte Carlo simulation. However, this process reduced the specificity of individual race outcomes and introduced some subjectivity when assigning ambiguous descriptions to categories. To address this limitation, we retained the original status descriptions alongside their assigned categories.

We classified unspecified retirements as "other" because the available information was insufficient to determine whether they resulted from mechanical failures, collisions, or driver errors. Although this decision may underestimate the frequency of mechanical failures, particularly in recent seasons, automatically classifying these observations as mechanical failures could incorrectly attribute unrelated incidents to mechanical problems.

### 6.4 Classification of Driver Results

We distinguished between classified and unclassified race results because a driver can receive an official finishing position despite retiring before completing the race. This distinction was particularly important for determining which observations were eligible for replacement in the Monte Carlo simulation.

We retained officially classified finishing positions and restricted simulated replacements to eligible unclassified results. For example, Felipe Massa experienced an engine failure during the 2008 Hungarian Grand Prix but was officially classified in 17th place. Consequently, our simulation retained his original finishing position.

This decision allowed us to preserve existing classified results but may underestimate the impact of mechanical failures occurring near the end of a race. We also excluded disqualifications and other regulatory penalties from simulated replacements because these outcomes were outside our definition of bad luck.

We also found four results in which the provider lists a numeric finishing position for a driver who was disqualified or not classified: George Russell at the 2024 Belgian Grand Prix, Lewis Hamilton and Charles Leclerc at the 2023 United States Grand Prix (all disqualified after the race), and Niki Lauda at the 1972 United States Grand Prix (not classified). Treating these as finishes would have given them points under custom points tables that score down to 19th or 20th place and would have added them to the luck simulator's pool of finishes. We therefore treat a numeric position as a finish only when the status is not Disqualified, Excluded, or Not classified. These positions never score points under any real points system, so this change did not affect any official standing or any reported result.

### 6.5 Half-Point and Double-Point Races

Throughout F1 history, certain races awarded half or double the standard number of championship points. To identify these exceptions, we compared the points each driver received with the points normally awarded for their finishing position under the applicable historical scoring system.

We calculated the ratio of actual points to expected points and compared the winner's ratio with the median ratio among points-scoring drivers. Using both measures reduced the likelihood of incorrectly identifying an entire race as a scoring exception because of individual circumstances, such as fastest-lap bonuses or shared drives.

We identified six half-point races (the 1975 Spanish and Austrian, 1984 Monaco, 1991 Australian, 2009 Malaysian, and 2021 Belgian Grands Prix, all stopped early) and one double-point race (the 2014 Abu Dhabi Grand Prix). We stored these exceptions in the `race_flags` table using multipliers of 0.5 and 2.0, respectively. All other races received a default multiplier of 1.0. Eight races produced ambiguous results and were left at the default multiplier.

When applying alternative scoring systems, we multiplied the newly assigned points by the corresponding race multiplier. This allowed us to preserve historical scoring exceptions while changing the underlying points system. We also provided users with the option to disable these multipliers to examine how treating every race equally affected championship outcomes.

### 6.6 Historical Scoring Limitations

Before 1991, F1 championship scoring frequently involved rules that restricted the number of race results contributing to a driver's final championship total. Drivers could also share cars and divide the points awarded for a single finishing position. These historical differences complicated the application of a consistent scoring algorithm across all 77 seasons.

We retained earlier seasons to allow users to explore historical comparisons but labeled results before 1991 as approximate. We also restricted the Monte Carlo analysis to seasons beginning in 1991, when our scoring algorithm could reproduce the official championship standings exactly. This decision reduced the historical coverage of the simulation but limited the potential influence of inaccuracies in our reconstruction of earlier scoring systems.

### 6.7 Cleaning Documentation and Quality Control

We maintained a `cleaning_log` table that recorded the number of observations before and after each major preprocessing step. This allowed us to identify unintended data loss and verify that transformations produced the expected number of records. The log for the current database is:

| Step | Table | Rows before | Rows after | Note |
|---|---|---:|---:|---|
| Flatten and convert types | `results` | 26,379 | 26,379 | One row per driver per race; numbers converted from text |
| Flatten and convert types | `races` | 1,172 | 1,172 | One row per race |
| Drop duplicate rows | `results` | 26,379 | 26,379 | No duplicates found (Section 6.2) |
| Classified flag | `results` | 26,379 | 26,379 | 16,647 classified and 9,732 not, including the 4 numeric positions described in Section 6.4 |
| Status categories | `results` | 26,379 | 26,379 | Finished 15,988, mechanical 6,547, driver error 1,841, other 1,123, collision 880 |
| Half/double-point flags | `race_flags` | 1,172 | 7 | 7 races flagged; 8 unclear races left at normal points (Section 6.5) |
| Sprint results | `sprint_results` | 612 | 612 | 2021 onward |
| Official standings | `official_standings` | 3,131 | 3,131 | Used only for validation |
| Era tag | `seasons` | 77 | 77 | 41 seasons before 1991 marked approximate |

Because no step removes rows from `results`, every one of the 26,379 original results is still in the database; cleaning only adds columns and flags.

We also retained the original race status descriptions, documented our classification decisions, and stored metadata identifying the version of the underlying dataset. These measures provide a record of how the original data were transformed and allow the preprocessing decisions to be reviewed or revised without repeating the entire acquisition process.

### 6.8 Outliers

We did not remove any outliers. Values that look extreme, such as the 108 drivers who took part in 1953 or seasons with very few races, are real historical results rather than errors, and removing them would change the championships we are trying to reproduce. Instead of removing unusual data, we flag it: seasons before 1991 are marked approximate, the seven half-point and double-point races are stored with multipliers, and our validation against the official standings would reveal any value that produced an incorrect result.

## 7. Analyses

We implemented three analyses that go beyond descriptive summaries. Together they ask one question from three directions: to what extent was each Formula 1 championship decided by the scoring rules and by luck, rather than by the racing itself? The first analysis re-scores seasons under other historical points systems, the second measures how sensitive each title is to small changes in the points table, and the third uses Monte Carlo simulation to estimate how mechanical failures affected each title. All three produce charts, accept parameters controlled by the user, and are available both on their own dashboard page and through their own API route. The dashboard does not perform any calculations itself; it requests the results from the API and displays them.

| | 7.1 Re-scoring and flip finder | 7.2 Title robustness | 7.3 Monte Carlo luck simulator |
|---|---|---|---|
| **Question** | Would the champion change under another era's points system? | If the points table were slightly different, would the same driver still win? | If races lost to mechanical failures had gone normally, who would have won? |
| **Type** | Counterfactual re-scoring | Sensitivity analysis | Monte Carlo simulation |
| **User parameters** | Season; points system (5 historical presets or a custom table); half/double-point races on or off | Maximum change per position ±δ (0–50%); number of random tables K; random seed | Season; points system; which incident categories count as bad luck; replacement method; number of simulations N; random seed |
| **Charts** | Cumulative points by race; grid of changed titles across seasons | Robustness for every season; robustness curve as δ increases | Title probabilities with 95% intervals; points histogram; convergence plot |
| **API route** | `GET`/`POST /analysis/rescore`; `GET /analysis/flips` | `GET /analysis/robustness` | `GET /analysis/montecarlo`; `GET /analysis/montecarlo/convergence` |

#### Shared Scoring Function and Validation

All three analyses rely on a single scoring function, `score_season()`, which calculates championship standings for any season and any points system. Before conducting the hypothetical analyses, we verified this function against the official standings. Scoring every season from 1991 to 2026 with its actual rules, including sprint races, fastest-lap bonuses, and the seven half-point and double-point races described in Section 6.5, reproduced the official final standings exactly in all 36 seasons. This included 930 driver point totals and the order of every ranked driver, with no differences.

The first validation run failed for two drivers near the bottom of the 1991 and 1994 standings. Investigating these cases revealed an additional tie-breaking rule: when drivers remain tied after comparing wins, second places, and so on, the driver who achieved their best result earlier in the season ranks higher. After adding this rule, every season matched. For seasons before 1991, where we do not apply dropped scores, our champion matches the official champion in 38 of 41 seasons. The three differences (1950, 1964, and 1988) occurred in seasons where only a driver's best results counted toward the championship. Our project includes 190 automated tests, including each of the validation checks described in this section.

Because the scoring function is validated, a change in the champion in any of our analyses reflects the rule or result we deliberately changed rather than an error in our code. However, this validation does not show that any hypothetical season is realistic, because no real data exist for seasons that never happened. For this reason, we present our findings as what a given set of rules or a given amount of luck would have done to the actual race results.

### 7.1 Re-scoring and the flip finder

#### Our Question
Would a season's champion change if the same race results were scored using the points system from a different era?

#### Rationale
The F1 points system has changed many times. A win was worth 8 points in 1950, 9 points from 1961, 10 points from 1991, and 25 points from 2010, and the gaps between positions changed as well. Some systems mainly reward winning, while others reward consistent finishes in lower points-scoring positions. By keeping every actual race result and changing only the points system, we isolated the effect of the scoring rules. Users can choose from five historical systems (1950s, 1961–1990, 1991–2002, 2003–2009, and 2010 to present) or define a custom points table on the dashboard or through the API. The flip finder applies one points system to every season at once and identifies which champions change.

For each re-scored season, we report whether the champion changed and calculate Kendall's tau [3] between the official and re-scored order of the official top 10 drivers, where a value of 1 indicates an identical order. We chose Kendall's tau over Spearman's rank correlation because it has a simple interpretation: the proportion of driver pairs that remain in the same order minus the proportion that switch. We limited the comparison to the top 10 because positions further down often involve many drivers tied on zero points, which would add noise without providing information about the championship. As a result, changes outside the top 10 are not measured.

#### Results
When seasons are re-scored with their official rules, no champion from 1991 to 2026 changes, and Kendall's tau equals 1.0 in every season. Under at least one historical points system, however, 5 of these 36 championships would have been won by a different driver:

| Season | Official champion | New champion | Points systems | Explanation |
|---|---|---|---|---|
| 1994 | Michael Schumacher | Damon Hill | 4 of 5 (all except 1991–2002) | Schumacher started only 14 of 16 races and won by 1 point; Hill wins 252–236 under the 2010 system |
| 1999 | Mika Häkkinen | Eddie Irvine | 2003–2009 and 2010 | Irvine won fewer races (4 vs. 5) but finished in the lower points positions more often; 237–216 under the 2010 system |
| 2008 | Lewis Hamilton | Felipe Massa | 1950s, 1961–1990, 1991–2002 | Massa won more races (6 vs. 5); 83–80 under the 1991–2002 system (Kendall's tau = 0.911) |
| 2016 | Nico Rosberg | Lewis Hamilton | 1991–2002 | 136–136 tie decided by countback; Hamilton had one more win |
| 2025 | Lando Norris | Max Verstappen | 1991–2002 | 165–165 tie decided by countback; Verstappen had one more win |

Before 1991, the champion changes in two to five seasons, depending on the points system. Because our scoring of these seasons is approximate (Section 6.6), we treat those results with more caution.

#### Surprises
The changes in champions were not random; each followed from how the two drivers accumulated their points. Systems that heavily reward wins favored the driver with more victories, such as Massa in 2008. Flatter modern systems favored the more consistent driver, such as Irvine in 1999. Häkkinen retired from five races and Irvine from only one, and the 2010 system awards 12, 10, and 8 points for fourth through sixth place, compared with 3, 2, and 1 point under the 1991–2002 system. We did not expect the 1999 title to change under the modern system, since Häkkinen won more races. We were also surprised that two championships (2016 and 2025) ended in an exact tie under the 1991–2002 system, meaning the tie-breaking rule, rather than the points, would have determined the champion.

#### Validation
Our main check was that re-scoring any season with its own official rules must return the official champion and a Kendall's tau of 1.0; this held for all 36 seasons from 1991. We also excluded Michael Schumacher from every re-scored 1997 table, since he was disqualified from that championship as a penalty and should not be able to become champion under another system. The dashboard displays a note explaining this. For custom points tables, automated tests confirm that multiplying the table by a very small or very large constant never changes the order of the standings, and rankings are calculated using exact fractions so that rounding cannot create false ties. Finally, key results can be checked by hand from the race results: under the 1991–2002 table (10, 6, 4, 3, 2, and 1 points for the top six), Massa scores 83 points and Hamilton 80, matching our re-scoring.

#### Limitations
This analysis assumes the same races would have taken place under different rules, although drivers and teams might have taken different risks. Re-scoring therefore shows what different rules would have done with the actual results, not what would have happened in reality. Historical presets also retain each season's actual sprint points, and results before 1991 do not account for dropped scores or shared drives.

### 7.2 Title robustness

#### Our Question
How much did each championship depend on the exact points table? If the points awarded for each position were changed by a small random amount, how often would the same driver still win the championship?

#### Rationale and Method
The re-scoring analysis tests only five historical points systems, which differ substantially from one another. A title that never changes under those five systems may not be truly secure; we may simply not have tested the right alternative. The robustness analysis addresses this through a sensitivity analysis across many plausible nearby points tables. For each of K random tables, the points for each position are multiplied by (1 + e), where e is drawn from a uniform distribution between −δ and +δ, independently for each position. The table is then sorted from highest to lowest so that a higher position is never worth fewer points than a lower one. Robustness is the proportion of the K tables in which the champion under the unchanged table still wins.

We used percentage changes rather than fixed amounts so that the method works for any era, whether a win is worth 8 points or 25, and so that all seasons can be compared on the same scale. Re-sorting ensures that every random table remains a sensible points system. We changed only the race points table, leaving sprint points and fastest-lap bonuses fixed, to isolate the effect of the race points. The uniform distribution is the simplest assumption, treating every change up to ±δ as equally likely, but it is a modeling choice that we acknowledge as a limitation.

To keep the analysis fast enough for an interactive slider, we count how many times each driver finished in each position and calculate the points for all K tables with a single matrix multiplication in NumPy. This approach is approximately 300 times faster than calling `score_season()` K times, and an automated test confirms that both methods produce the same champion for every season.

#### Results
Using δ = ±20%, K = 1,000 random tables, and a random seed of 42, 26 of the 36 championships from 1991 to 2026 were 100% robust, meaning no nearby points table changed the champion. The least robust titles were:

| Season | Champion | Robustness | Winners of the remaining tables |
|---|---|---:|---|
| 2007 | Kimi Räikkönen | 56.4% | Hamilton 29.6%, Alonso 14.0% |
| 2003 | Michael Schumacher | 57.2% | Räikkönen 42.8% |
| 2012 | Sebastian Vettel | 59.0% | Alonso 41.0% |
| 2025 | Lando Norris | 62.0% | Verstappen 38.0% |
| 1994 | Michael Schumacher | 64.9% | Hill 35.1% |
| 2008 | Lewis Hamilton | 72.3% | Massa 27.7% |
| 2016 | Nico Rosberg | 83.2% | Hamilton 16.8% |
| 1999 | Mika Häkkinen | 92.5% | Irvine 7.5% |

The robustness curve shows how quickly a title becomes uncertain as δ increases. Hamilton's 2008 title is 100% robust at δ = 0, 99.2% at ±5%, 87.4% at ±10%, 72.3% at ±20%, and 53.8% at ±50%. A change of only 10% to the points table is enough to give Massa the title in roughly one of every eight tables.

#### Surprises
We expected the winning margin to predict robustness, but it did not. The 2007 and 2008 titles were both won by one point, yet 2007 is 56% robust and 2008 is 72% robust. The 2010 title, won by four points, is 95.6% robust, while the 2012 title, won by three points, is only 59% robust. Similarly, the 2016 title (five points) is less robust than the 1999 title (two points). What matters is whether the runner-up earned points in a different way, through more wins or more lower-position finishes, so that changing the value of each position benefits them. A narrow margin between drivers with similar results can be secure, while a larger margin between drivers with different results can be fragile. The least robust titles (2007, 2003, 2012, 2025, 1994, and 2008) are also well-known championships decided at the final race, which suggests that the measure captures something meaningful.

#### Validation
At δ = 0, every random table is identical to the real one, so robustness must equal exactly 100% in every season. This holds and is shown as the first point of every curve on the dashboard. Automated tests also confirm that the fast matrix method selects the same champion as `score_season()` for every season and that every random table awards a higher position at least as many points as a lower one. Using the same random seed always produces the same result, which makes the analysis reproducible. With K = 1,000, the sampling error is small (approximately ±3 percentage points at 95% confidence for a result near 72%), and users can increase K to 5,000 on the dashboard or 10,000 through the API to confirm this. Finally, the titles that change under a historical points system in Section 7.1 (1994, 1999, 2008, 2016, and 2025) are all among the least robust titles in this analysis, so the two analyses agree.

#### Limitations
Robustness measures how much a championship depended on the exact points table, not whether the champion deserved to win. Every driver competed under the same known rules, so a fragile title indicates that two drivers were close in a way the rules happened to settle. Uniform, independent changes are one reasonable choice among several, and a different distribution would produce somewhat different numbers.

### 7.3 Monte Carlo luck simulator

#### Our Question
How much did bad luck, primarily mechanical failures, determine each championship? If the races a driver lost to bad luck had gone like a typical race for that driver, who would have won the championship, and how often?

#### Rationale and Method
The first two analyses change the rules while keeping the results. This analysis does the opposite: it keeps the rules and replaces the results lost to bad luck. Because mechanical failures are random, the answer is not a single standings table but a probability, which is why we used Monte Carlo simulation.

A result is replaced only if the driver was not classified and the race status falls within the categories the user selects as bad luck (by default, mechanical failures), using the five status categories described in Section 6.3. As explained in Section 6.4, classified results keep their actual position (181 results since 1991), and disqualifications and other penalties (61 results since 1991) are never replaced. Each replaced result receives a finishing position drawn at random from the positions that driver actually achieved in finished races during the same season (bootstrap sampling [4]). This reflects the driver's real form in the same car without assuming a theoretical distribution. Drivers with fewer than three finishes also draw from their teammate's finishes, and an alternative median method always assigns the driver's middle finishing position.

The replaced driver is inserted at the drawn position, and every driver at or below that position moves down one place. This ensures that each position is occupied by exactly one driver, so the standard scoring function can be applied unchanged. The alternative, simply awarding the driver the points for the drawn position, would allow two drivers to score for the same place. For each driver, the simulation reports the probability of winning the championship with a 95% Wilson confidence interval [5], average points, points lost to bad luck, a points histogram, and a convergence plot. We define the luck index as the real champion's probability of winning, so a low luck index indicates that the title depended heavily on luck. Every result also reports how many race results were replaced. All simulations run simultaneously as NumPy arrays, so one season with N = 10,000 simulations takes about 0.1 seconds, and the results for the default settings are saved in advance so that the hosted website responds immediately.

#### Results
Using mechanical failures, bootstrap sampling, N = 10,000 simulations, and a random seed of 42, the championships with the lowest luck index were:

| Season | Real champion | Luck index | Most likely champion in the simulation |
|---|---|---:|---|
| 2016 | Nico Rosberg | 3.9% | Lewis Hamilton 96.1% |
| 2003 | Michael Schumacher | 8.6% | Kimi Räikkönen 48.5% (Montoya 41.8%) |
| 2008 | Lewis Hamilton | 18.4% | Felipe Massa 81.6% (95% CI: 80.8–82.4%) |
| 2009 | Jenson Button | 29.7% | Sebastian Vettel 70.3% |
| 1991 | Ayrton Senna | 40.3% | Nigel Mansell 59.7% |
| 1993 | Alain Prost | 64.0% | Prost |
| 1994 | Michael Schumacher | 71.2% | Schumacher |
| 1999 | Mika Häkkinen | 75.5% | Häkkinen |

Of the 36 championships from 1991, 24 have a luck index of at least 99%, and 18 are exactly 100%. In 2008, 30 results were replaced, one of which used a teammate's finishes. Massa's only replaced result was his engine failure in Australia (round 1), since his engine failure in Hungary occurred near the end of the race and he was still classified 17th. Hamilton had no replaced results, yet his average fell from 98 to 95.2 points because replaced drivers were inserted ahead of him in some races.

#### Surprises
Because of the insert-and-shift rule, replacements can cost the leading drivers points, not only return points to the driver whose car failed. The clearest example is 2003. Schumacher had no mechanical retirements to replace, yet his average fell from 93 to 83.4 points because 79 replaced results across the field placed other drivers ahead of him in some races. Similarly, in 1991, Senna's average fell from 96 to 84.6 points, while Mansell's three replaced failures raised his average from 72 to 86.8 points. In eras with many mechanical failures, such as the 1990s and early 2000s, the luck index therefore partly reflects how unreliable the entire field was. The most convincing results are those driven by one or two specific failures. In 2016, replacing Hamilton's engine failure in Malaysia returns approximately 17 points (average 380 to 396.6) and gives him the title in 96% of simulations. In 2009, Vettel's two replaced failures raise his average from 84 to 93 points.

We also found that from 2023 onward, the data source records almost every retirement simply as "Retired," without a cause (Section 4). Because we classify these as "other" (Section 6.3), the default settings replace only one result in 2023 and none in 2024 through 2026, so the 100% luck index for those seasons provides no information about luck. We display the number of replaced results with every answer so that users can see this limitation.

#### Validation
When no categories are selected as bad luck, the real champion wins 100% of simulations in every season, and every simulated season exactly matches the output of `score_season()` under every points system. The dashboard's convergence plot shows the estimate as N increases from 100 to 10,000. For 2008, Hamilton's probability moves from 11% at N = 100 to 18.1% at N = 1,000 and 18.4% at N = 10,000, and from N = 5,000 to N = 10,000 no estimate in any season changes by one percentage point or more. Random seeds 1 through 5 give Hamilton a probability between 17.6% and 18.9% in 2008, with overlapping 95% confidence intervals. An automated test also checks the insert-and-shift procedure against a four-race example season calculated by hand. Finally, replacing Hamilton's 2016 Malaysia engine failure, one of the most discussed moments of that title fight, reverses the championship as expected.

#### Limitations
The 95% confidence interval reflects only simulation noise, not whether the model is correct. The model assumes that a lost race would have gone like a typical race for that driver during the season, ignoring the circuit and the driver's position when the failure occurred, because our data do not include lap-by-lap positions. It also assumes that the rest of the field keeps its order, and the threshold of three finishes for sufficient data is a judgment call.

#### Comparing the Three Analyses
The three analyses largely agree, which increases our confidence in each of them. The 2008 championship is fragile in all three: it changes under three historical points systems, is only 72% robust to small changes in the points table, and has a luck index of 18%. The 1994 and 2016 championships also appear in all three analyses. In contrast, titles such as 2023 and 2024 (Verstappen) and 2026 (Antonelli) are 100% robust and never change under any historical points system, indicating that they were decided by the racing rather than the rules; their luck index is uninformative for the reason described above.

### 7.4 How Parameter Choices Change the Interpretation

Each analysis has settings the user controls. Some of them only change how precise the answer is, while others change the conclusion. The table below shows both kinds, mostly for the 2008 season.

| Setting | Values compared | Result | What it shows |
|---|---|---|---|
| Points system (7.1) | Official rules vs. the 1991–2002 system | Hamilton wins 98–97 vs. Massa wins 83–80 | The champion depends on the system chosen |
| Half/double-point races (7.1) | On vs. off, for 1984 | Lauda wins 72–71.5 vs. Prost wins 76–72 | Counting the half-point Monaco Grand Prix as a full race would have changed the 1984 champion (a season before 1991, so approximate) |
| Maximum change ±δ (7.2) | 5%, 20%, 50% | Robustness 99.2%, 72.3%, 53.8% | Robustness is not a single number; it must be read together with the size of change it refers to |
| Number of random tables K (7.2) | 200, 1,000, 5,000 | 70.0%, 72.3%, 72.2% | K changes precision only; the estimate settles by K = 1,000 |
| Random seed (7.2, K = 1,000) | 1, 2, 3 | 73.8%, 72.4%, 70.7% | Different seeds agree within about ±3 percentage points |
| What counts as bad luck (7.3) | Mechanical; plus collisions; plus driver errors; all four categories | Hamilton's title probability 18.4%, 53.8%, 26.0%, 25.9% (30, 58, 79, and 80 results replaced) | The definition of luck changes the answer: counting collisions as bad luck makes Hamilton the more likely champion again |
| Replacement method (7.3) | Bootstrap vs. median | Hamilton's title probability 18.4% vs. 0.0% | The median method gives each lost race the driver's middle finish, which removes almost all randomness; Massa then wins every simulation |
| Number of simulations N (7.3) | 1,000, 10,000, 20,000 | 17.1%, 18.4%, 18.5% | N changes precision only |

The precision settings (K, N, and the random seed) move a result by at most a few percentage points. The modeling settings (the points system, ±δ, the bad-luck categories, and the replacement method) can reverse a conclusion. For this reason, the API returns the settings with every answer, the dashboard shows the current settings next to its charts, and we report every result in this document together with its settings.

## 8. API design and how the dashboard uses it

### 8.1 Design Principles

For our project, we built a REST-style API with FastAPI. Every route is an HTTP GET request with query parameters, except for custom points tables, which are sent as a JSON body in a POST request because a list of points does not fit naturally into a URL. Every response is JSON. We gave each analysis its own route (for example, `/analysis/robustness`) rather than one general `/analysis` route with a selector, because each analysis takes different parameters and returns a different structure. Separate routes allow each one to have its own documented parameters, defaults, limits, and response model.

We chose FastAPI over Flask because it checks every parameter automatically from Python type hints. Each parameter has a type, a default, and limits (for example, the number of Monte Carlo simulations must be between 100 and 20,000), so invalid input is rejected with an error naming the problem field before our code runs. FastAPI also generates interactive documentation from the same code at `/docs`, where any route can be tried with a form, so the documentation cannot fall out of step with the code. We also wrote a full reference ([`docs/api.md`](https://github.com/cathyyliu408/f1-whatif/blob/main/docs/api.md)) with every route's parameters, response fields, example requests, example responses, and error behavior. The API is hosted on Render at https://f1-whatif-api.onrender.com, and opening the bare address redirects to the interactive documentation.

### 8.2 Endpoints

The API has 14 routes, grouped into data routes, a validation route, and analysis routes (plus the home address, which redirects to `/docs`). All parameters are optional unless marked as required.

| Route | Purpose | Main parameters (default) | Response |
|---|---|---|---|
| `GET /health` | Checks that the API is running | None | `{"status": "ok"}` |
| `GET /schema` | Documents every table and column | None | Each table's description, row count, and columns (name, type, meaning) |
| `GET /pipeline` | Shows how the data was built | None | Pipeline stages, data version, build time, row counts, cleaning log |
| `GET /data/results` | Cleaned race results (one row per driver per race) | `season`; `driver`; `limit` (100, max 1,000); `offset` (0) | Rows plus `total` and `next_offset` for paging |
| `GET /data/summary` | Counts per season for the Overview page | None | Seasons, races, results, drivers, and status categories per season |
| `GET /statuses` | The 136 status texts and their categories | None | Status text, category, count |
| `GET /rules` | The points-system presets | `season` | Each preset's points table and extras |
| `GET /validate` | Compares our standings with the official ones | `season` (1991 or later; all if omitted) | Per season: match, both champions, drivers compared, differences |
| `GET /analysis/rescore` | Analysis 1: re-score one season | `season` (required); `rules` (official); `quirks` (true) | New and official standings, `champion_changed`, Kendall's tau, cumulative points |
| `POST /analysis/rescore` | Analysis 1 with a custom points table | JSON body: `season`, `rules` (points, sprint points, fastest-lap bonus, best_n), `quirks` | Same as GET |
| `GET /analysis/flips` | Analysis 1 for every season at once | `rules` (p2010); `quirks` (true) | Per season: both champions, `champion_changed`, Kendall's tau |
| `GET /analysis/robustness` | Analysis 2: title robustness | `season` (all if omitted); `delta` (0.2, max 0.5); `k` (1,000, max 10,000); `seed` (42); `curve` (false); `rules` (official) | Per season: robustness, share of tables each driver wins; optional curve |
| `GET /analysis/montecarlo` | Analysis 3: luck simulator | `season` (required, 1991 or later); `luck` (mechanical; repeatable); `method` (bootstrap); `n` (10,000, 100–20,000); `seed` (42); `rules` (official) | Luck index, replaced-result counts, per-driver probability with 95% interval, mean points, histogram |
| `GET /analysis/montecarlo/convergence` | Checks whether N is large enough | Same as `/analysis/montecarlo` except `n` | Top drivers' probability after 100, 200, 500, …, 10,000 simulations |

The data routes meet the requirement for an endpoint that returns cleaned data with a documented schema: `/data/results` returns the cleaned results, and `/schema` describes every column. Each of the three analyses has at least one route, and each takes user-controlled parameters.

### 8.3 Example Request and Response

A request for the robustness of the 2008 title with the default settings:

```
GET https://f1-whatif-api.onrender.com/analysis/robustness?season=2008
```

returns:

```json
{"rules": "official", "quirks": true, "delta": 0.2, "k": 1000, "seed": 42,
 "seasons": [{"season": 2008, "approximate": false,
              "champion_reference": "hamilton", "champion_name": "Lewis Hamilton",
              "robustness": 0.723,
              "title_share": {"hamilton": 0.723, "massa": 0.277},
              "driver_names": {"massa": "Felipe Massa", "hamilton": "Lewis Hamilton"}}],
 "curve": null}
```

Every response repeats the parameters that produced it, so a saved response can always be traced back to its settings. A custom points table is sent as JSON. For example, the 1991–2002 table:

```
POST /analysis/rescore
{"season": 2008, "rules": {"points": [10, 6, 4, 3, 2, 1]}}
```

returns the full re-scored standings, with Massa first on 83 points and Hamilton second on 80.

### 8.4 Error Behavior

Every error returns JSON with a `detail` field explaining the problem in plain English, using four status codes:

| Code | When | Example |
|---|---|---|
| 422 | A parameter has the wrong type or is out of range, or a custom points table is invalid | `n=50` returns "Input should be greater than or equal to 100", naming the field `n`; points that increase return "points must not increase from one position to the next" |
| 404 | The season or driver does not exist in our data | `season=2099` returns "Season 2099 not found. Available: 1950-2026." |
| 400 | The request is valid but outside the project's scope | `/validate?season=1988` explains that validation covers 1991 onward because earlier scoring is approximate; `curve=true` without a season explains that a season is needed |
| 503 | The database has not been built | Tells the user to run `make data` |

We separated 400 from 422 deliberately. A 422 means the request itself is malformed, while a 400 means the request is well formed but asks for something our methods do not support, such as a Monte Carlo simulation for 1985. Automated tests check the 422, 404, and 400 cases.

### 8.5 Performance and Reliability

Three routes re-score every season in one request: `/validate`, `/analysis/flips`, and `/analysis/robustness` without a season. On our laptops these take under a second, but the free Render server has a small fraction of a CPU, where each took 6 to 15 seconds. We therefore save the answers for every setting the dashboard offers in the database in advance (60 saved answers, including the default Monte Carlo result for every season from 1991). A saved answer takes about 0.003 seconds to return, at any data size. A saved answer is only used if it was computed from the current version of the data, and tests confirm that it is identical to a freshly computed one. Any other setting is computed when first requested and then kept in memory until the API restarts. The API never writes to the database, so running it never changes the committed data.

Each request opens its own SQLite connection and closes it afterward. While testing, we found that simultaneous requests could fail, because FastAPI may open a connection on one worker thread and use it on another, which SQLite blocks by default. We fixed this by allowing the connection to be used across threads, which is safe because each request still has its own connection. An automated test sends overlapping requests to confirm the fix. Results are paginated (at most 1,000 rows per request), so no single response grows with the size of the dataset. All SQL queries pass user values as parameters rather than inserting them into the query text, which prevents SQL injection.

### 8.6 How the Dashboard Uses the API

The dashboard, built with Streamlit, does not compute anything itself. Every number and chart comes from the API through a single module, `api_client.py`, which sends HTTP requests to the API's address. That address is set by a setting, so the same dashboard code works with a local API during development and with the hosted API on Render in production. An automated test fails if any dashboard file imports our analysis code, our API code, or the database library, which guarantees that the dashboard cannot bypass the API.

| Dashboard page | API routes it calls |
|---|---|
| Overview | `/data/summary`, `/statuses` |
| Pipeline | `/pipeline`, `/schema` |
| Data explorer | `/data/results` (all pages for the chosen season or driver) |
| What-if re-scoring | `/rules`, `/analysis/rescore` (GET, or POST for a custom table), `/analysis/flips` |
| Title robustness | `/analysis/robustness` (every season, then one season with the curve) |
| Luck simulator | `/rules`, `/analysis/montecarlo`, `/analysis/montecarlo/convergence` |
| Validation | `/validate` |
| API docs | Lists example requests for every route, with a link to `/docs` |

To make the connection between the dashboard and the API visible, every page ends with an expandable box listing the exact API requests used to build it, which can be pasted into a browser to see the raw JSON. When the user changes a widget, such as a slider or a drop-down, the page sends a new request with the new parameters. Answers are cached in the dashboard for one hour, so returning to a page or changing a setting back does not repeat the same request; errors are never cached. If the API cannot be reached or returns an error, the page shows a red message containing the API's explanation, rather than crashing or showing partial results. The sidebar shows a green indicator when the API is connected.

### 8.7 Tradeoffs

Separating the API and the dashboard means two services must be started and hosted. The free Render server also goes to sleep after a period without use and takes about a minute to wake up, so the dashboard waits up to 120 seconds for a response and shows a message while connecting. Settings that are not saved in advance, such as a different random seed for the robustness analysis, took about 25 to 40 seconds on the hosted server when we measured them, and the dashboard displays a loading message in those cases. A single Flask application serving both pages and JSON would have been simpler to deploy, but separating the two demonstrates that the API stands on its own: anyone can request the same results with a browser, curl, or Python, without using the dashboard.

## 9. Dashboard design

### 9.1 Overall Structure

The dashboard, built with Streamlit and Plotly, has nine pages arranged in three sidebar sections that follow the pipeline. "The data" (Overview, Pipeline, and Data explorer) introduces the dataset and shows how it was acquired and cleaned. "The analyses" (What-if re-scoring, Title robustness, and Luck simulator) contains one page per analysis. "Can you trust it?" (Validation, API docs, and About and limitations) shows how we checked our results, how to use the API directly, and what our assumptions are. This order lets a user move from understanding the data, to exploring the analyses, to judging how far the results can be trusted.

Every page follows the same layout so that users do not need to relearn each one. A short plain-language introduction explains what the page answers. The controls, such as season, points system, and sliders, appear at the top, followed by the charts. Each chart has a one-line "What to look for" caption explaining how to read it. Each page ends with an expandable box listing the exact API requests used to build it, which connects every chart to the API (Section 8.6). The Pipeline page shows the stages from acquisition to display, the number of rows in each table, and the cleaning log, so the dashboard reflects the full pipeline rather than only the final plots.

### 9.2 Why These Visualizations

For each chart, we chose the form that best answers the page's question, and we considered what the obvious alternative would show or hide.

| Chart (page) | What it shows | Why not the obvious alternative | What it may hide |
|---|---|---|---|
| Cumulative points by race, one line per driver (Re-scoring) | How the title fight developed and where the lead changed | A bar chart of final points shows only the end result, not when the title was decided or how close it was during the season | Drivers outside the new top five (the official champion is always included) |
| Standings table styled as a timing tower with a "gap to leader" column (Re-scoring) | The new and official order side by side, with exact points | A bar chart makes small gaps hard to read; the gap column shows directly how close each title was | Lower positions are shown only up to 20th |
| Heatmap of season × points system (Re-scoring) | Which titles change under which systems, for every season at once (from 1991 by default, with a switch to include earlier seasons) | A list of changed titles would hide patterns, such as 1994 changing under four of the five systems | The cell shows only whether the champion changed; the names appear on hover |
| Bar per season, colored by era (Robustness) | How robust every title is at the chosen δ | A line would suggest a trend between seasons, but each season is a separate event; coloring by era marks the approximate seasons before 1991 | Who the rival was (shown in the one-season table below) |
| Robustness curve with a dotted line at the slider value (Robustness) | How quickly one title becomes uncertain as the changes grow | A single number at one δ hides whether the title is fragile only to large changes or also to small ones | Variation between random seeds |
| Horizontal bars with 95% interval whiskers, plus a podium (Luck simulator) | Each driver's chance of winning the title | A pie chart makes small shares hard to compare and cannot show uncertainty; the whiskers show the simulation error | The model's assumptions, which the interval does not capture |
| Step-outline histograms of final points (Luck simulator) | The spread of possible points for the top two drivers | Overlapping solid bars mixed into an unreadable color where they overlapped; outlines keep both shapes visible | Individual simulations |
| Convergence line with a log-scale x-axis (Luck simulator) | Whether enough simulations were run | A linear axis would squeeze the small values of N, where most of the change happens, into the left edge | Convergence for other seeds |
| Stacked area of how races ended (Overview) | How the share of finishes, mechanical failures, and other outcomes changed since 1950 | Separate lines would not show that the shares add up to 100% of results | Thin bands, such as collisions, are hard to compare over time |
| Log-scale bar chart of table sizes (Pipeline) | The number of rows in each database table | On a linear scale the small tables (3 to 136 rows) would be invisible next to 26,379 results | Exact differences between large tables (the counts are written on the bars) |

### 9.3 Accessibility

All data colors come from the Okabe-Ito palette [6], which remains distinguishable for the most common forms of color blindness. Color is never the only way information is shown. The real champion is always orange and also marked "★ real champion" in the label. Matching seasons on the Validation page are green and also show a ✓. Changed titles in the heatmap differ from unchanged ones in lightness as well as color, and hovering over a cell names the drivers. Every axis has a title with units, percentages are formatted as percentages, and controls that need explanation have a "?" tooltip, for example explaining what ±20% means for the points table.

The dashboard uses a dark theme, with near-white text on a near-black background (a contrast ratio of about 17:1, well above the 4.5:1 recommended for body text [7]). The starting-lights animation on the Overview page is decorative and stays still for users who have turned on "reduce motion" in their system settings. The podium on the Luck simulator page has a text label for screen readers, and its information is repeated in the bar chart. All results tables can be sorted, and the Data explorer can download the selected rows as a CSV file.

### 9.4 Interpretability

We wrote all page text and captions in plain language for a reader who knows little about Formula 1. To avoid presenting hypothetical results as fact, the dashboard uses race-control-style messages: a yellow flag warns that seasons before 1991 are approximate, a black flag explains Michael Schumacher's exclusion from the 1997 championship, and a red flag shows any error from the API with its explanation. Chart titles repeat the current settings (for example, "Every season at ±20%"), so a screenshot always shows the parameters that produced it. The Luck simulator reports how many results were replaced in every season, so users can see when a 100% luck index is uninformative (Section 7.3). The defaults, such as the 2008 season, ±20%, and 10,000 simulations, load immediately because their results are saved in advance, and settings that take longer display a loading message.

### 9.5 Visual Theme

We gave the dashboard a racing-inspired look: a dark "asphalt" theme, a red accent color, a checkered strip above each page title, our own checkered-flag logo, and a timing-tower style for standings. We deliberately avoided Formula 1's logo, official font, and brand colors, because they are trademarks and our About page states that the project is not affiliated with Formula 1. The red accent is used only for buttons, sliders, and decoration and never encodes data, so the charts keep the color-blind-safe palette. We also tried a race-car mouse cursor but removed it, because a custom cursor made it less clear where the user was pointing on a chart.

### 9.6 Changes After Testing

We revised the dashboard after clicking through every page ourselves and on the live site. The overlapping histograms on the Luck simulator page were changed to outlines because the colors mixed where they overlapped. Hover text and tables that showed driver IDs (such as "hamilton") now show full names. A table column that cut off its percentages was widened. A warning about pre-1991 seasons that appeared twice on the Re-scoring page now appears once. A box labeled "Did not finish" was renamed "Not classified", because it counted drivers without an official finishing position, and a driver who retires late in a race can still be classified. Finally, the Title robustness page previously faded without explanation while unsaved settings were computed, and it now shows a loading message. An automated test runs every page against the real API and checks the error messages and the list of API calls, so these pages are checked whenever the code changes.

### 9.7 Tradeoffs and Limitations

Streamlit allows us to build interactive controls and charts quickly in Python, but it gives less control over layout than hand-written HTML, and every change to a widget reruns the page. The stacked area chart on the Overview page makes thin categories hard to compare, and small multiples (one small chart per category) would be easier to read. A dark theme can be harder to read for some users, which is why we kept the text near-white. Finally, our testing was informal: we did not run a structured usability study, so some parts of the dashboard may still be unclear to first-time users.

## 10. Scalability

To evaluate how our pipeline would perform with a larger dataset, we conducted a scalability analysis by increasing the original dataset to twice (2N) and ten times (10N) its size. At the time of testing, our dataset included 25,873 driver results across 76 seasons (1950–2025). We duplicated the existing seasons to simulate an increase in data size and measured the computation time, memory usage, and storage requirements of different components of our pipeline.

| Operation | Original (N) | 2N | 10N |
|---|---:|---:|---:|
| Number of driver results | 25,873 | 51,746 | 258,730 |
| Database size | 2.9 MB | 5.8 MB | 29.0 MB |
| Estimated data acquisition time | 0.9 hours | 1.7 hours | 8.6 hours |
| Retrieve all race results | 0.55 s | 1.38 s | 22.44 s |
| Retrieve summary statistics | 0.02 s | 0.04 s | 0.20 s |
| Validate all seasons | 0.31 s | 1.06 s | 6.69 s |
| Championship flips | 0.72 s | 1.37 s | 7.00 s |
| Robustness analysis for all seasons | 1.00 s | 1.95 s | 10.96 s |
| Monte Carlo simulation for one season | 0.12 s | 0.11 s | 0.11 s |

We conducted these benchmarks locally with precomputed results disabled to measure the time required to perform each analysis from scratch. Actual response times may differ on our hosted server due to its limited computational resources. The full results are in [`docs/scalability_benchmark.md`](https://github.com/cathyyliu408/f1-whatif/blob/main/docs/scalability_benchmark.md), and `make benchmark` reproduces them.

### 10.1 Data Acquisition

As the dataset increases in size, downloading historical race results becomes more time-consuming due to the API's rate limits. At ten times the original dataset size, the estimated acquisition time increased from 0.9 hours to 8.6 hours. To reduce unnecessary requests, we cached previously downloaded JSON files locally. As additional seasons become available, we download only the new seasons rather than the entire dataset again. If the provider corrects an earlier season, the cached files for that season must be deleted so that it is downloaded again (Section 11.5).

### 10.2 Computational Time

Analyses that require recalculating standings across all seasons experienced the largest increases in computation time. For example, the robustness analysis increased from 1.00 second to 10.96 seconds when the dataset increased tenfold. In contrast, the Monte Carlo simulation remained relatively consistent because it only requires data from the selected season.

We used NumPy vectorization to perform calculations more efficiently and precomputed frequently requested results, including championship flips, robustness analyses, validation results, and default Monte Carlo simulations. If the dataset continued to grow, we could perform more computationally intensive analyses in the background and update saved results only for affected seasons.

### 10.3 Memory Usage

Memory usage is particularly important for the Monte Carlo simulation because multiple simulated outcomes are stored in NumPy arrays. We evaluated how increasing the number of simulations affected peak memory usage.

| Number of simulations | Peak memory usage |
|---|---:|
| 10,000 | 17 MB |
| 20,000 | 34 MB |
| 100,000 | 170 MB |

Increasing the number of simulations from 10,000 to 100,000 resulted in a tenfold increase in peak memory usage. Given the limited memory available on our hosted server, we restricted the number of simulations to 20,000 per request. If we wanted to support larger simulations, we could divide them into smaller batches and combine the results, reducing the amount of memory required at any given time.

### 10.4 Storage

The size of our SQLite database increased proportionally with the number of records, from 2.9 MB to 29.0 MB at ten times the original dataset size. SQLite would still be sufficient at this scale, particularly because our application primarily retrieves existing records. We also created indexes on frequently queried fields, such as season and driver ID, to improve data retrieval.

If we expanded our dataset to include lap-by-lap information or needed to support multiple simultaneous database updates, we would consider migrating to PostgreSQL. We could also evaluate Parquet for storing larger datasets used primarily for analytical purposes.

### 10.5 API Latency and Dashboard Responsiveness

One of the main bottlenecks we identified was retrieving all individual race results for the dashboard's Overview page. When the dataset increased tenfold, the time required to retrieve all results increased from 0.55 seconds to 22.44 seconds. Since the Overview page only required summary statistics, retrieving every individual record was unnecessary.

We addressed this by creating a separate `/data/summary` endpoint that calculates summary statistics on the server and returns them in a single request. At ten times the original dataset size, retrieving these summary statistics took only 0.20 seconds compared with 22.44 seconds for retrieving all individual results.

We also implemented pagination and cached dashboard responses for one hour to reduce repeated API requests. If the dataset continued to grow, we could improve pagination by retrieving records after the last displayed record instead of repeatedly skipping previously retrieved rows. This would reduce the computational cost of navigating larger datasets and help maintain dashboard responsiveness.

Dashboard rendering itself grows slowly with the data. The charts plot summaries, such as one bar per season or one line per driver, rather than individual results, and the Data explorer loads one season at a time, so the amount drawn on a page grows with the number of seasons, not with the number of results.

### 10.6 Limitations of the Scalability Analysis

Since we increased the dataset size by duplicating existing seasons, our analysis primarily evaluated how the pipeline would respond to an increase in the number of seasons. It did not account for changes in the complexity of individual races, the addition of lap-by-lap data, or an increase in simultaneous website users. Further testing would be needed to determine how these factors affect memory usage, computation time, and overall dashboard performance.

### 10.7 Summary of Bottlenecks and Fixes

| Bottleneck | What degrades as the data grows | Measured (N → 10N) | Already in place | Next change |
|---|---|---|---|---|
| Acquisition | Download time, limited by the provider's rate limit | 0.9 → 8.6 hours | Local cache of raw files; only new seasons are downloaded | Refresh only seasons the provider has changed |
| Storage | Database size | 2.9 → 29.0 MB | SQLite with indexes on season and driver | PostgreSQL or Parquet if lap-by-lap data are added |
| All-season analyses (compute time and API latency) | Time grows in proportion to the data | Robustness 1.00 → 10.96 s; flips 0.72 → 7.00 s | NumPy vectorization; answers for the default settings saved in advance | Background jobs; update saved answers only for affected seasons |
| Retrieving every result (API latency and dashboard responsiveness) | Time grows faster than the data | 0.55 → 22.44 s | `/data/summary` route; pagination; one-hour dashboard cache | Keyset pagination |
| Monte Carlo memory | Memory grows with the number of simulations | 17 MB at 10,000 → 170 MB at 100,000 | Limit of 20,000 simulations per request | Run simulations in batches |

## 11. Limitations and failure modes

This section describes where our system can fail and which of our conclusions depend on fragile assumptions. We group the limitations into hosting, data, analysis assumptions, validation, and engineering, and then list the specific changes to the data or environment that would invalidate our results.

### 11.1 Hosting and Availability

The most serious practical failure occurred during our oral defense. Our dashboard is hosted on Streamlit Community Cloud and our API on Render's free plan, and during the defense the API could not be reached. Because the dashboard deliberately obtains every number from the API (Section 8.6), none of the analysis pages could load data, and the sidebar showed a red "can't reach the API" message instead of results. We could not complete our live demonstration, even though the code, database, and dashboard were working. This exposed a weakness in our hosting design rather than in the analyses: the hosted API is a single point of failure for the entire website.

Several features of our hosting choice contribute to this risk:

| Hosting limitation | Effect on users |
|---|---|
| The free Render plan offers no uptime guarantee and runs a single instance | If that one instance is down, restarting, or being redeployed, every dashboard page fails at once, with no backup server to take over |
| The free service goes to sleep after 15 minutes without requests | The first visitor after a quiet period waits while it starts again (33 seconds when we measured it after the defense, and up to about a minute), and a page can time out if the start is slow |
| The free plan provides about one tenth of a CPU and 512 MB of memory | Settings that are not saved in advance took about 25 to 40 seconds when we measured them, and Monte Carlo runs are capped at 20,000 simulations to stay within memory |
| The dashboard and the API are hosted by two different companies | The website depends on both services being available at the same time, and an outage at either one breaks it |
| The two services redeploy separately after every change | For a short time after an update, the new dashboard can talk to the old API; this caused two pages to crash once before we added safeguards (Section 9.6) |
| We have no monitoring or alerts on the free plan | We learn that the site is down only when someone visits it, as happened during the defense |
| The dashboard has no offline fallback | When the API is unreachable, the dashboard shows nothing, rather than older saved results |

The analyses themselves were unaffected: anyone can run the full system locally with `make api` and `make dashboard`, using the database committed to our repository, and obtain identical results. With more time and budget we would reduce this risk in four ways. First, we would move the API to a paid, always-on instance, which removes the sleep delay and is more reliable. Second, we would add an external health check that requests `/health` every few minutes and alerts us when it fails. Third, we would give the dashboard a fallback: because the default results are already saved, the dashboard could ship a copy of those saved answers and show them, clearly labeled as a saved snapshot, whenever the API is unreachable. Fourth, we would host the API and dashboard on the same platform, or package both in one container, so that one outage cannot leave half the website running. For any future live presentation, we would also prepare a recorded walkthrough and run the system locally as a backup.

### 11.2 Data Limitations

**Single, volunteer-maintained source.** All of our data come from Jolpica-F1, a volunteer service with no guarantee of availability or accuracy (Section 4). Our database is a snapshot built on 8 December 2026, so any later corrections by the provider are not included.

**Retirement reasons are missing in recent seasons.** From 2023 onward, almost every retirement is recorded only as "Retired", with no cause. We classify these as "other" because we cannot tell a mechanical failure from a crash, so with the default settings the luck simulator replaces only one result in 2023 and none in 2024 to 2026. The 100% luck index for those seasons therefore says nothing about luck. This is a limitation of the data, and no change to our method can recover the missing causes.

**Seasons before 1991 are approximate.** We do not model dropped scores (when only a driver's best results counted, with rules that changed almost every year) or shared drives, and fastest-lap data exist only from 2004, so the fastest-lap point awarded in the 1950s cannot be applied. Our champion differs from the official one in 3 of the 41 seasons before 1991 (1950, 1964, and 1988), and the luck simulator is restricted to 1991 onward.

**Manual decisions in cleaning.** The 136 status texts were assigned to five categories by hand, and some are ambiguous (for example, "Puncture" or "Tyre" could be bad luck or driver error; we placed them in "other"). The half-point and double-point races were found with a rule based on points ratios, and eight races with ambiguous results were left at normal points. A different reviewer could reasonably make different choices, which would change which results the luck simulator can replace.

### 11.3 Most Fragile Assumptions in the Analyses

The following assumptions have the largest effect on our conclusions, listed from most to least fragile.

| Assumption | Analysis | Why it is fragile | Effect if it is wrong |
|---|---|---|---|
| Drivers and teams would have raced the same way under different rules or without failures | All three | Teams adapt strategy to the scoring system; a driver chasing points under a win-heavy system may take more risks | All three analyses describe what rules or luck would have done to the actual results, not what would really have happened |
| A replaced race goes like a typical race for that driver that season (bootstrap from their own finishes) | 7.3 | It ignores the circuit, the car's pace at that race, and the driver's position when the car failed, because we have no lap-by-lap data | A driver who retired while leading is treated like an average race, so luck may be understated or overstated |
| Insert-and-shift: the rest of the field keeps its order | 7.3 | Every replacement pushes the drivers behind down a place, so leaders can lose points from other drivers' replacements | In seasons with many failures (the 1990s and early 2000s), the luck index partly measures how unreliable the whole field was |
| Only unclassified results are replaced | 7.3 | 181 results since 1991 are late mechanical failures that were still classified, and these keep their real place | The effect of failures near the end of a race is understated (for example, Massa's Hungary 2008 engine failure) |
| Points changes are uniform and independent for each position | 7.2 | Real points systems change in structured ways, such as raising the value of a win | A different noise model would give different robustness values; we did not test other models |
| Comparing the top 10 with Kendall's tau | 7.1 | Changes below 10th place are ignored | Re-scoring could reorder the lower field without this being reported |
| Each historical preset keeps the season's real sprint points | 7.1 | Sprints did not exist in earlier eras | A re-scored 2021 to 2026 season is a mix of old race points and modern sprint points |

Two thresholds are judgment calls: a driver needs at least three finishes before the luck simulator draws only from their own results (otherwise their teammate's are added), and robustness uses ±20% by default. The dashboard and the API let users change ±δ and choose the replacement method, so these choices can be tested.

### 11.4 Limits of Our Validation

Our validation shows that the scoring function reproduces the official standings for every season from 1991 to 2026, but it has three limits. First, both our results and the official standings come from the same provider, so an error in the provider's race results would appear in both and would not be detected. Second, validation only checks positions that score points under the real rules. An earlier version of our cleaning counted four disqualified drivers as finishers, and validation could not catch this because those positions never scored points; we found and fixed it only through a code review. Third, no validation is possible for the hypothetical results themselves, because the seasons they describe never happened. Our built-in checks (re-scoring with the real rules, δ = 0, and no replaced results) confirm that each analysis returns the real result when nothing is changed, but they cannot confirm that a changed result is realistic.

### 11.5 Changes That Would Invalidate Our Results

The table below lists specific changes to the data or environment, what would happen to our system, and whether we would notice.

| Change | What would happen | Would we notice? |
|---|---|---|
| Jolpica corrects a historical result | Our snapshot keeps the old value. Rebuilding reuses the cached raw files, so the cache for that season must be deleted and downloaded again | Not automatically. A rebuild changes the data version, which discards all saved answers so that none can be based on old data |
| Jolpica adds a new status text | The cleaning step stops with an error listing the unknown statuses | Yes. A new status can never be silently assigned to the wrong category; it must be added to `status_map.csv` by hand |
| Jolpica starts recording retirement causes again, or stops recording them for earlier seasons | The number of results the luck simulator can replace changes, and so do the luck indexes | Yes. The number of replaced results is reported with every answer |
| A required field in Jolpica's JSON is renamed (for example, the driver ID) | The cleaning step stops with an error | Yes |
| An optional field is renamed (for example, fastest-lap information) | The field would be stored as missing, and fastest-lap bonus points would silently disappear | Yes, because validation against the official standings for 2019 to 2024, when the bonus was awarded, would fail |
| F1 introduces a new points system (for example, in 2027) | The new season would be scored with the wrong rules until `rules.py` is updated by hand | Yes. Validation for that season would fail |
| Jolpica changes its rate limit or becomes unavailable | A full download (about 1 hour at our safe rate) slows down or fails; our script retries with increasing waits | Yes. The script stops with an error, and the committed database still works |
| Our API's response format changes | A dashboard cached before the change may hold answers without the new fields | Yes. Pages fall back safely and discard incomplete cached answers (Section 9.6) |
| The hosted API is down | Every dashboard page shows a red error message instead of results | Only when someone visits the site, as happened during our defense (Section 11.1) |

### 11.6 Engineering Limitations

Answers computed for settings that are not saved in advance are kept only in the API's memory, so they are lost whenever the free server restarts or goes to sleep, and the next request must compute them again. Our automated tests run the API and every dashboard page on our own computers, but they do not test the hosted deployment, which is why problems such as deploy timing and the outage were found only on the live site. Testing also missed one concurrency bug for a long time: simultaneous requests could fail because of how SQLite connections were shared between threads. We found and fixed it shortly before submission and added a test, but it shows that our tests mostly checked one request at a time. SQLite also suits our read-only workload but would need to be replaced by a database server such as PostgreSQL if users could save their own data. Finally, the scalability limits are described in Section 10.

### 11.7 Challenges and What Did Not Work

Several of our first approaches did not work, and the fixes shaped the final design:

| What did not work | What we found | What we changed |
|---|---|---|
| Our first validation run | Two drivers near the bottom of the 1991 and 1994 standings were in the wrong order | Added the tie-breaking rule described in Section 7 (earliest best result), after which every season matched |
| Rounding points before ranking | A test with a custom points table of very small values made Rosberg and Hamilton tie in 2016, and the tie-break then picked the wrong champion | Rankings now use exact fractions, and rounding is applied only for display |
| Loading every result on the Overview page | The page made 26 requests of 1,000 rows (259 at ten times the data; Section 10.5) | Added the `/data/summary` route, which returns the counts in one request |
| Computing every analysis on the free server | The all-season analyses took 6 to 15 seconds each on the hosted API | Saved the answers for the dashboard's default settings in advance (Section 8.5) |
| Deploying the dashboard and API separately | After one update, the new dashboard reached the old API first, kept its incomplete answers, and two pages crashed | Pages now fall back safely and discard incomplete cached answers (Section 9.6) |
| Negative random seeds | NumPy rejects them, so the API returned a server error (500) | The seed must now be 0 or more, so invalid values receive a clear 422 error |
| Overlapping histograms and a race-car cursor | The histogram colors mixed into an unreadable color, and the cursor made it unclear where the user was pointing | Switched to outlined histograms and removed the cursor (Section 9) |
| Simultaneous API requests | Some overlapping requests failed because of how SQLite connections were shared between threads | Allowed connections to be used across threads and added a test (Section 8.5) |

### 11.8 What We Would Do Differently

With more time, our priorities would be: (1) make the website resilient to a hosting outage with an always-on API, an external health check, and an offline snapshot of the saved answers in the dashboard; (2) add a second data source, such as the FIA's published classifications, to check race results independently and to recover retirement causes for 2023 to 2026; (3) add lap-by-lap position data so that a replaced race can start from where the driver actually was when the car failed; (4) model dropped scores and shared drives so that seasons before 1991 are exact; and (5) add automated tests that run against the deployed website after every update.

## 12. Screenshots

The screenshots below were taken from the live dashboard (https://f1-whatif-bis634.streamlit.app). Each page is shown with its default settings, except the Data explorer (Figure 3), where a season and driver were selected, and the API docs page (Figure 11), where the example request was sent. Each caption states what the screenshot demonstrates.

![Overview page](screenshots/fig01_overview.jpg)

**Figure 1.** *Overview page: the dataset at a glance (77 seasons, 1,172 races, 26,379 race results, and 820 drivers from 1950 to 2026) and the question the site asks.*

![Pipeline page](screenshots/fig02_pipeline.jpg)

**Figure 2.** *Pipeline page: the six stages from the Jolpica-F1 API to this dashboard, with the data version and build date, showing that the dashboard reflects the full pipeline.*

![Data explorer](screenshots/fig03_data_explorer.jpg)

**Figure 3.** *Data explorer: cleaned results filtered by season and driver (2008, Felipe Massa), including the classified flag and our status category. The rows can be downloaded as a CSV file.*

![Re-scoring controls](screenshots/fig04_rescore_controls.jpg)

**Figure 4.** *Re-scoring controls: the user chooses a season, a preset or custom points table, and whether to apply half/double-point races. Under the 1991–2002 system, the 2008 title changes from Hamilton to Massa (Kendall's tau = 0.91).*

![Title race chart](screenshots/fig05_title_race.jpg)

**Figure 5.** *Title race chart: cumulative points race by race under the chosen system, with the real champion marked ★, showing where the lead changed and how close the finish was.*

![Flip finder](screenshots/fig06_flip_grid.jpg)

**Figure 6.** *Flip finder: every season since 1991 under all five historical systems; highlighted cells are the 11 season–system pairs in which the champion changes.*

![Title robustness curve](screenshots/fig07_robustness_curve.jpg)

**Figure 7.** *Title robustness: Hamilton's 2008 title falls from 100% robust to 54% as the maximum change to the points table grows. The dotted line marks the slider value (±20%, 72.3%), and the table shows who wins the random tables.*

![Luck simulator title chances](screenshots/fig08_luck_chances.jpg)

**Figure 8.** *Luck simulator: title chances after replacing mechanical failures (10,000 simulations). Massa wins 81.6% and Hamilton 18.4%, with 95% intervals; the real champion is orange and marked ★.*

![Luck simulator checks](screenshots/fig09_luck_checks.jpg)

**Figure 9.** *Luck simulator checks: the distribution of final points for the top two drivers, and the convergence plot showing that the estimates are stable well before 10,000 simulations.*

![Validation page](screenshots/fig10_validation.jpg)

**Figure 10.** *Validation page: our scoring reproduces the official standings in all 36 seasons from 1991 to 2026 (930 driver results compared); each ✓ marks a season that matches exactly.*

![API docs page](screenshots/fig11_api_docs.jpg)

**Figure 11.** *API docs page: sending an example request to the hosted API and viewing the JSON response, showing that the dashboard's results come from the API.*

## 13. Use of tools

### 13.1 Languages and Libraries

The whole project is written in Python, using the libraries below. We kept the list short and chose widely used, free, open-source tools so that anyone can reproduce the project from `requirements.txt`.

| Tool | What we used it for | Why |
|---|---|---|
| requests | Downloading data from the Jolpica-F1 API; the dashboard's calls to our API | Simple, reliable HTTP requests with retries |
| pandas | Flattening the JSON responses into tables, cleaning, and building tables for the dashboard | Standard tool for tabular data |
| NumPy | Vectorized scoring: the robustness matrix multiplication and running all Monte Carlo simulations at once | About 300 times faster than looping in Python (Section 7.2) |
| SciPy | Kendall's tau for comparing standings | A tested implementation, so we did not write our own |
| SQLite (Python's built-in sqlite3) | Storing the cleaned data, cleaning log, and saved answers | A single file with no server to run (Section 5) |
| FastAPI, Pydantic, and Uvicorn | The API: routes, automatic parameter checking, response models, and interactive `/docs` | Checks every parameter from type hints and documents itself (Section 8.1) |
| Streamlit and Plotly | The dashboard pages, controls, and interactive charts | Interactive pages and charts in Python, without writing HTML or JavaScript |
| pytest and httpx | 190 automated tests of the cleaning, scoring, analyses, API, and every dashboard page | The tests run the real API in-process, so no server is needed |

### 13.2 Development and Reproducibility

We used Git and GitHub for version control, with almost every change made on its own branch and merged through a pull request. A Makefile runs each pipeline stage with one command: `make data` (download, clean, and precompute), `make api`, `make dashboard`, `make test`, and `make benchmark` (the scalability measurements in Section 10). The repository also includes a development container configuration, so it can be opened in GitHub Codespaces with the API and dashboard starting automatically.

### 13.3 Hosting and External Resources

The API is hosted on Render's free plan and the dashboard on Streamlit Community Cloud; both redeploy automatically when the main branch changes (the limitations of this choice are discussed in Section 11.1). Our data come from the Jolpica-F1 API (Section 2). The charts use the Okabe-Ito color-blind-safe palette [6], and the dashboard uses the free Titillium Web font from Google Fonts.

## 14. Author contribution statement

Ashley Huang took the lead on data collection and preparation, while Cathy Liu took the lead on the analysis and dashboard development. We worked together on data cleaning, validation, interpreting the results, and preparing the final report and presentation. We also supported each other with our respective responsibilities throughout the project.

## 15. References

1. Jolpica-F1 contributors. *Jolpica-F1: an open-source API for Formula 1 data* (successor to the Ergast API). https://github.com/jolpica/jolpica-f1
2. Creative Commons. *Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)*. https://creativecommons.org/licenses/by-nc-sa/4.0/
3. Kendall, M. G. (1938). A new measure of rank correlation. *Biometrika*, 30(1/2), 81–93. https://doi.org/10.2307/2332226
4. Efron, B. (1979). Bootstrap methods: Another look at the jackknife. *The Annals of Statistics*, 7(1), 1–26. https://doi.org/10.1214/aos/1176344552
5. Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference. *Journal of the American Statistical Association*, 22(158), 209–212. https://doi.org/10.1080/01621459.1927.10502953
6. Okabe, M., & Ito, K. (2008). *Color Universal Design (CUD): How to make figures and presentations that are friendly to colorblind people*. https://jfly.uni-koeln.de/color/
7. World Wide Web Consortium (W3C). (2018). *Web Content Accessibility Guidelines (WCAG) 2.1*, Success Criterion 1.4.3: Contrast (Minimum). https://www.w3.org/TR/WCAG21/#contrast-minimum
