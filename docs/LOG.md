# Project log
---

## 2026-10-26 (Mon)
- **Did:** created the repo, layout, licence, README; first Open-Meteo fetch.
- **Next:** weather ingest module.

## 2026-10-27 (Tue)
- **Did:** `open_meteo.py`: fetch, validate, write raw parquet + meta JSON.
- **Found:** `visibility` is empty in the archive; 70,512 rows validated.

## 2026-10-28 (Wed)
- **Did:** weather audit notebook (11 steps) and the reusable `aqi.audit` helpers.
- **Found:** wind speed drops ~30 % from ~2024-11-06 in every season (looks like a source change); everything else physical; weather at issue time says little about tomorrow's wind.
- **Decided:** D1–D8 (see `data/README.md`). Open: O1–O4.

## 2026-10-30 (Fri)
- **Did:** researched station PM2.5 sources, licences, keys.
- **Found:** hourly PM2.5 concentration exists from 2024-01 (15-min files); the 2017–2023 files are a wide "AQI" table; timestamps are IST labelled `+0000`; PM2.5 updates hourly at :45; BP column is in hPa. Diwali 2026 is Sun 8 Nov.
- **Next:** Week 1 plan in `PLAN.md`; start Sun 1 Nov.

## 2026-11-01 – 2026-11-02
- **Did:** nothing on the project (planned days missed).
- **Decided:** rebase Sprint 1 to Tue 3 Nov → Mon 9 Nov; work list is now `TICKETS.md` (AQI-01 … AQI-11). Nothing was cut except the live logger, which became a stretch ticket.
- **Next:** Tue 3 Nov: AQI-01 reading, AQI-02 setup and first look.

## 2026-11-03 – 2026-11-06
- **Did:** Reading A (benchmarks, availability time): theory only. Moved to data gathering on 6 Nov.
- **Lost:** most of the week; no tickets completed.

## 2026-11-07 (Sat)
- **Did:** downloaded the OpenCity files for Ashok Vihar.
- **Found:** the two files are very different. 2017–2023 is a month × day × hour matrix of what looks like AQI; 2024–25 is a tidy 15-minute table with all pollutants and on-site weather.

## 2026-11-08 – 2026-11-09
- On vacation. 9 Nov: inventoried the repo; all API keys are in `.env`; data.gov.in parked (server down, OpenAQ covers live data); added theory notes (`Weather`, `PastAQI`, `NasaFirms`) under `docs/`.

## 2026-11-10 (Tue)
- **Did:** wrote `notebooks/02_opencity_audit.ipynb` (OpenCity + OpenAQ), `openaq.py` and the matrix reader in `opencity.py`; fetched OpenAQ for Ashok Vihar, 1 Nov – 31 Dec 2025.
- **Found:**
  - OpenCity 2024–25 is Ashok Vihar (`site_1420`): 70,176 rows, 2024-01-01 00:00 to 2025-12-31 23:45 at 15 minutes with no missing timestamps; PM2.5 1–965 µg/m³, 1,582 null cells.
  - 2017–2023 is AQI-like: values 1–500 with 1,148 capped at exactly 500; numbers only from 2018-02-01 09:00 to 2023-12-31 23:00.
  - Solar radiation peaks at 12:00 on the stored clock, so the stored digits are IST and the `+0000` label is wrong.
  - PM2.5 changes at :00 in 78 % of cases and at :45 in 18 %.
  - The `BP (mmHg)` column holds hPa-sized values (973–986).
  - OpenAQ: CPCB location 8917 (Ashok Vihar), sensors listed from 2025-02-19; Nov–Dec 2025 PM2.5 coverage 95.8 %, longest gap 14 h; the 23:00 hour of the window is missing.
- **Decided:** exclude 2017–2023 from the PM2.5 target; clock = IST, pending the OpenCity–OpenAQ seam check.
- **Received, not yet applied:** updated `opencity.py` (`read_15min`, `to_hourly`), `openaq.py` (location filter, window-end fix), `tests/test_opencity.py`, rebuilt notebook.

## 2026-11-11 – 2026-11-14
- No project work logged.

## 2026-11-15 (Sun)
- **Found:** the plan did not fit the time: two projects every day, DSA, tuition, and no ML/DL theory since starting the projects. The Fundus tickets are theory-heavy, which made them the slowest.

- **Decided:** one project per day from Mon 16 Nov: **AQI on Mon / Wed / Fri, Fundus on Tue / Thu / Sat**; each session is 3–4 h plus a 1 h close-out; **Sunday has both projects, 3 h each**; theory and rest in the remaining time. Rules: one project per weekday; no catch-up stacking; a daily close-out (commit, LOG entry, docs, first ticket of the next session). **Checkpoint Sun 29 Nov:** if fewer than 70 % of planned sessions happened, cut sessions to 3 h flat, then drop one Sunday block.


## 2026-11-18 (Wed)
- **Did:** re-executed the Open-Meteo weather audit; added OpenCity legacy/tidy readers and tests; added the OpenAQ hourly fetcher; renamed the data.gov.in snapshot client to `aqi_govt.py`; updated the OpenAQ data notes.

- **Found:** OpenCity tests pass (10 passed). The refreshed OpenAQ pulls contain only Ashok Vihar location 8917: PM2.5 coverage is 94.28% in the 2025 observed span (longest missing run 61 h) and 87.15% in 2026 (242 h). The data.gov.in request ended in `ReadTimeout` before a response was received.

- **Decided:** keep data.gov.in parked for now. A 2025 OpenCity–OpenAQ overlap is available, but the timestamp convention and hourly seam are not yet validated; do not concatenate the sources yet.

## 2026-12-04 (Fri)
- **Did:** completed the OpenCity–OpenAQ overlap findings and source decisions in `notebooks/02_opencity_audit.ipynb`; synchronized the source seam notes in `data/README.md`.
- **Found:** the 2025 overlap contains 7,068 paired PM2.5 hours from 2025-02-19 01:00 to 2025-12-31 23:00 IST. Zero-hour shift is best overall (MAE 5.783 µg/m³, 9.04% of the paired OpenAQ median of 64 µg/m³; correlation 0.991; bias OpenCity − OpenAQ −0.357 µg/m³). Zero shift is best in 10 of 11 months; November's −1 h option improves MAE by just 0.14 µg/m³. The values closely track but are not identical (32.046% within 1 µg/m³). OpenAQ sensor metadata also lists earlier PM2.5 records for location 8917 (2018-12-15 to 2022-10-31) and location 5762 (2018-04-27 to 2018-05-12); these are leads for a separate historical audit, not part of the current pull.
- **Decided:** use the same IST hour convention with no shift. Prefer OpenAQ location 8917 from its first PM2.5 observation onward and OpenCity only for earlier coverage; do not double-count overlap hours or fill OpenAQ outages from OpenCity. A daily GitHub Actions refresh is the proposed next ingestion step, contingent on an idempotent update and persistent storage; raw data stays out of git.
- **Next:** implement/test the OpenAQ loader and canonical hourly target; refresh observations through the current date and recompute coverage; set training coverage/gap rules; audit the older sensors before any backfill; then resolve weather O1 and establish leakage-safe forecast baselines. Choose persistent storage before implementing the daily workflow.

## 2026-12-06 (Sun)
- **Did:** tested the OpenCity hourly aggregation candidates against the 2025 OpenAQ overlap; changed `to_hourly` to average valid quarter-hour samples in the preceding right-closed hour with a minimum-row requirement; made notebook section 7b independently load its inputs and added synthetic alignment checks. Probed historical OpenAQ sensor 26032 for winter 2020–21 and saved the filtered observations and fetch metadata under ignored `data/raw/OpenAq/`. Added provisional training eligibility settings, closed the OpenCity source comparison, wrote an OpenAQ-first intake proposal, and synchronized the related notes and ticket queue.
- **Found:** the best OpenCity window starts at H+15 min (H+15 through H+60), winning in all 11 overlap months. Across 6,941 complete paired hours: MAE 0.625 µg/m³, bias −0.054 µg/m³, correlation 1.000, and 89.814% within 1 µg/m³. Synthetic checks recovered aligned, +15-minute, and one-hour-lag blocks; OpenCity tests pass (12 passed). The historical probe returned 762 PM2.5 rows over 2,160 requested hours (35.28%), with a 20-day-18-hour longest gap. Its comparison with the older AQI-like series gives inconsistent best lags (Pearson −2 h; rank correlation −1 h), so it does not validate historical clock alignment or support a backfill decision.
- **Decided:** close the OpenCity audit as a diagnostic; its H+15 aggregation finding will not be used to extend or fill the training target. Make OpenAQ location 8917 PM2.5 the sole candidate source, subject to a historical coverage/quality gate. Preserve sensor IDs and gaps; do not assume year-sized API pulls are complete. Refresh training data locally; defer the daily Action to Phase 6, where it should fetch a 7–14-day window and persist only the forecast log. Treat eligibility thresholds as provisional. Check Open-Meteo forecast archives before snapshotting weather; forward-log CAMS PM2.5 forecasts.
- **Next:** AQI-23 — inventory and fetch historical OpenAQ PM2.5 in year-sized requests, retain raw data/metadata, and produce a coverage manifest. Make a go/no-go decision before broad preprocessing, eligibility analysis, or model work.

## 2026-12-07 (Mon)
- **Did:** completed the historical-ingestion implementation for the two candidate station sources and updated the ingestion proposal. `src/aqi/ingest/openaq.py` now fetches location 8917 from 2018-12-01 through the current local date in yearly partitions, restricts the intended PM2.5/PM10 parameters, preserves raw sensor metadata, and writes both yearly and monthly fetch manifests. `src/aqi/ingest/aqi_xkdr.py` now provides the equivalent XKDR/site-1420 historical fetch path, with separate PM2.5 and PM10 handling, UTC timestamps, yearly/monthly manifests, truncation checks, and source metadata.
- **Did:** reviewed `notebooks/02_opencity_audit.ipynb` and finalized the OpenCity role as a closed diagnostic. Retained the four-row H+15-through-H+60 PM2.5 aggregation result and all seam metrics in the notebook and data notes. Added/updated focused tests for the OpenAQ and XKDR ingestion contracts in `tests/test_openaq.py` and `tests/test_aqi_xkdr.py`.
- **Found:** the test suites define 66 offline ingestion tests in total (36 OpenAQ tests and 30 XKDR tests). Runtime validation is pending in this environment because the active Python entry points do not expose pytest (`python` is blocked by the parent pyenv configuration and `python3.15` has no pytest module).
- **Found:** the current raw-data layout has two independent historical baselines: OpenAQ location 8917 and XKDR site `site_1420`. Both use year-wise Parquet partitions and fetch manifests, but neither the source schemas nor their year/month coverage have yet been audited from the stored partitions.
- **Read and synchronized:** `README.md`, `data/README.md`, `docs/Weather.md`, `docs/PastAQI.md`, `docs/NasaFirms.md`, `docs/proposals/Data_ingestion.md`, `docs/proposals/OPENAQ_FIRST_PLAN.md`, `docs/LOG.md`, and the relevant ingestion/test/notebook files. The project material now distinguishes implemented ingestion, pending Notebook 03 analysis, and source-selection decisions.
- **Decided:** leave OpenCity out of the next ingestion and modelling path. It remains a historical diagnostic and cross-source comparison reference, but it is not to be silently concatenated with OpenAQ or XKDR and will not be refreshed. The next ingestion study will be Notebook 03, `notebooks/03_ingestion_data.ipynb`, using both OpenAQ and XKDR as separate immutable raw sources.
- **Decided:** Notebook 03 will independently audit inventory, schemas, timestamp semantics, units, duplicates, coverage, sensor transitions and validity; it will compare only genuinely overlapping PM2.5/PM10 periods; and it will decide the eligible source/period/merge rule before dataset preparation. No source will be selected from row count or date range alone.
- **Next:** create and execute `notebooks/03_ingestion_data.ipynb`; produce source audit tables/reports, overlap metrics and an explicit source-selection decision; only then freeze a canonical target dataset and move to EDA and baselines.

## 2026-12-12 (Sat)
- **Did:** completed the dual-source station-data audit and source comparison in `notebooks/03_ingestion_data.ipynb`; exported `data/interim/ashok_vihar_hourly_xkdr.parquet` (76,863 hourly rows); synchronized the project README, data notes, ingestion decision record, and audit goal.
- **Found:** at the notebook's 11 Dec 2026 23:00 IST cutoff, XKDR `site_1420` passed the 75% annual-coverage gate in 7/7 complete years (2019–2025) for both PM2.5 and PM10, with lowest complete-year coverage of 85.7%. OpenAQ passed in 1/7 years and had no observations in 2023–2024. The tested OpenAQ series failed the pre-set equivalence gate. XKDR's latest PM2.5 stamp was 8 Nov 2026 22:00 IST (33 days before cutoff); its longest in-history gap was 15 days.
- **Decided:** use XKDR alone as the Ashok Vihar station source for training and testing. Do not use OpenAQ to train, serve, or fill XKDR gaps. Keep raw records unchanged, retain audit provenance, and do not interpolate or silently remove flagged readings. Historical station-data gathering and source selection are complete; the interim hourly export exists, but modeling eligibility, chronological train/test splits, and forecasting are not complete.
- **Next:** validate the interim export and provenance; define leakage-safe eligibility and chronological train/test splits; recheck XKDR freshness before any live use.

## 2026-12-15 (Tue)
- **Did:** reviewed the saved results in `notebooks/04_export_validation.ipynb`; recorded the validation findings and decisions in `docs/04_export_validation.md`, `data/README.md`, and this README.
- **Found:** the notebook summary reports all eight structural checks passing for the 76,863-row XKDR hourly export. PM2.5 coverage is 95.52%, PM10 coverage is 96.28%; longest gaps are 361 h and 579 h respectively. The clock is consistent with IST, but a one-hour offset remains unresolved. The weather archive ends on 11 Oct 2026, leaving 671 export hours without weather. The saved results also note a reporting granularity change in May–June 2024 and a wind-speed break after Nov 2024.
- **Did:** tightened the structural grid check so a repeated hour cannot hide a missing hour, aligned seasonal labels with the documented Delhi seasons, and added focused regression tests in `tests/test_validation.py`.
- **Test status:** `python -m pytest tests/test_validation.py -q` could not start because the sandbox denied the Python shim access to `/Users/arbazkhan/kael/.python-version`. No test-pass claim is made; use a configured interpreter to run the focused tests.
- **Decided:** preserve the export and missingness without interpolation or silent row removal; treat it as retrospective only. XKDR remains the sole historical station source; OpenAQ is not used for serving or gap filling. Modeling eligibility and evaluation splits remain pending.
- **Deferred:** do not work on `check_xkdr_station.py` or its test until 17 Dec 2026.
- **Next:** run the focused validation tests in a usable environment, then check provenance and quantify training-row eligibility. Resume the station-checker task on 17 Dec. The 19 December D1–D2 decisions supersede any live XKDR recheck.

## 2026-12-19 (Sat)
- **Did:** reconciled the Notebook 03 live-feed findings with the frozen XKDR export and recorded the current retrospective/live status.
- **Found:** Notebook 03's live-sensor gate is no longer an XKDR approval: XKDR is historical-only, and no live source is selected. The only candidate with overlapping history is OpenAQ's current pair, sensors 12235002 (PM2.5) and 12235001 (PM10); it failed the gate with close shares 71.8% and 76.9% against 80%, correlations 0.996 and 0.995, and biases −0.20 and −0.08 µg/m³.
- **Decided:** D1–D5 are recorded in `docs/decision.md`. XKDR remains the frozen historical source only. The live feed is open; a source must meet D4 before any pipeline assumption or serving use. Tier 1 is retrospective over 2018-02-01 08:00–2026-11-08 22:00, with development through 2025-09-30 and winter 2025-26 held for one final test. OpenAQ stays candidate-only pending an explicit OpenAQ-served backtest.
- **Superseded:** Notebook 03 §10's live-refresh recommendations and §4's conclusion that XKDR's 33-day tail was a download-timing effect are replaced by D1, D2 and D5.
- **Next:** implement the D3 chronological splits, retain source/provenance labels on every row, and leave live ingestion/source selection open until D4 is passed.

## 2026-12-20 (Sun)
- **Did:** added `src/aqi/ingest/xkdr_weather.py` for raw Ashok Vihar station weather and `tests/test_xkdr_weather.py` for offline ingestion coverage.
- **Found:** the module requests AT, RH, WS, WD, SR, BP and RF for XKDR `site_1420`, preserves source units and values, derives collected-at UTC from naive IST timestamps, and writes separate yearly Parquet, metadata, and fetch manifests. It performs no filling, filtering, conversion, calibration or deduplication.
- **Decided:** XKDR station weather is reference data for resolving the Open-Meteo November 2024 wind break and testing the ±1-hour clock with solar radiation. It is not a live feed and has not established a November 2024 or clock result.
- **Test status:** `tests/test_xkdr_weather.py` is implemented with offline tests for request construction, response validation, units, missing parameters, manifests, range replacement, catalogue fallback and output metadata. Runtime verification was not possible because the current Python 3.15 interpreter has no `pytest` module.
- **Next:** run the XKDR weather suite in an interpreter with pytest; compare November 2024 XKDR station weather with Open-Meteo; use solar radiation to check clock alignment; only then update O1/D6 and the weather audit.

## 2026-12-22 (Tue)
- **Did:** ran `notebooks/05_station_weather_audit.ipynb` and added reusable analysis helpers in `src/aqi/station_weather.py` with focused coverage in `tests/test_station_weather.py`. Updated the solar-noon calculation to use Pandas' `day_of_year` API. All 21 station-weather tests pass without warnings.
- **Found:** all nine yearly station files reconcile with their manifests; the hourly grid has 76,864 rows without duplicates or conflicts. Solar radiation supports the documented IST, start-of-hour clock (median clear-day offset +2.1 minutes). Pressure is hPa-like despite the mmHg label (median station/Open-Meteo ratio 1.000) and has implausible/stuck runs; the station rainfall totals are 11–38% of Open-Meteo totals with daily correlation 0.298, and wind directions are effectively unrelated (median angular difference about 86–89°). Temperature and humidity have moderate lag-zero anomaly agreement (0.579 and 0.683); wind speed and pressure agreement is weak (0.068 and 0.084). Notebook 05 §7 returns O1 outcome A: Open-Meteo wind changes by -2.55 km/h (-0.82 SD), while the station changes by +0.38 km/h (+0.06 SD). The station is too unstable to establish the cause, so O1 remains open. Section 6.2's before/after agreement results still need review.
- **Decided:** XKDR station weather remains an audit reference only, not a model input or live source. These findings do not alter the frozen PM export or establish a cause for the Open-Meteo wind break.
- **Next (24 Dec):** re-fetch Open-Meteo weather with an explicit `models=` selection into a new location, then rerun Notebook 05 §§5–7 against the existing station weather. Review the refreshed §6.2 results and revisit observations 3 and 6. No Open-Meteo or `data/` files were updated on 22 Dec.