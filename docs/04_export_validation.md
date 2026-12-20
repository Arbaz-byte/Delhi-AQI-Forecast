# 04 — XKDR interim export validation

**Reviewed:** 15 December 2026  
**Input:** `data/interim/ashok_vihar_hourly_xkdr.parquet` and the Open-Meteo
hourly archive  
**Notebook:** [`notebooks/04_export_validation.ipynb`](../notebooks/04_export_validation.ipynb)  
**Scope:** read-only validation before eligibility analysis or feature work

## Findings in the notebook's saved results

- The export contains 76,863 hourly rows, from 2018-02-01 08:00 through
  2026-11-08 22:00 IST. The notebook summary reports all eight structural
  checks passing.
- PM2.5 is present for 95.52% of export hours and PM10 for 96.28%.
- Winter coverage (October–February) ranges from 87.7% to 99.3% for PM2.5
  and 88.5% to 99.2% for PM10, across winters 2018–19 to 2025–26.
- Long gaps remain visible: 361 hours for PM2.5 (11–26 October 2023) and
  579 hours for PM10 (10 September–4 October 2023).
- The yearly level comparison did not identify a step large enough to justify
  dropping data. PM10 is notably low in 2020; retain this observation rather
  than treating it as a data error.
- Values become whole numbers during May–June 2024; the cause is unknown.
- The clock profile is consistent with IST and rules out a 5.5-hour UTC shift.
  It cannot resolve a one-hour offset or the period-start/period-end
  convention. Keep the documented `stamp + 1 h` availability rule.
- The weather archive ends on 11 October 2026, leaving 671 export hours
  without weather. A wind-speed break after November 2024 is also visible;
  do not use wind across that break until it is investigated. The XKDR
  on-site weather ingestion was implemented on 20 December 2026, but the
  November 2024 comparison and ±1-hour solar-radiation clock check are still
  pending.

These are results recorded in the notebook, not a fresh execution of the
updated validation code.

## Decisions

- Keep the XKDR `site_1420` export as the sole historical station dataset.
  OpenAQ remains audit evidence and is not a serving source, gap-fill source,
  or substitute for XKDR.
- Treat XKDR as historical-only under D1: it is not an approved live feed.
- Keep the live feed open under D2. No live source is assumed by this export
  or by the pipeline.
- Treat Tier 1 as retrospective: train, validate and test on the frozen
  2018-02-01 08:00–2026-11-08 22:00 export, with development data ending
  2025-09-30 and winter 2025-26 held for the final test.
- Preserve missing hours and flagged observations. Do not interpolate, drop
  values, or adjust the clock based on this validation.
- Do not infer a live feed from the retrospective export. A live source is
  approved only after it passes D4.
- Modeling eligibility and chronological evaluation remain open; the current
  training-row thresholds are provisional.

## Code and test status

The structural grid check was tightened so a duplicate timestamp cannot mask
a skipped hour. Seasonal labels were aligned with the documented Delhi
seasons. Focused regression tests were added in
[`tests/test_validation.py`](../tests/test_validation.py).

The focused pytest command could not start in the current shell: the Python
shim was denied access to `/Users/arbazkhan/kael/.python-version` by the
sandbox. Therefore the updated validation tests have not been verified here;
the notebook's saved PASS results must not be read as a test run.

`check_xkdr_station.py` and its test are intentionally deferred until
17 December 2026. They were not part of this validation close-out.

## Next

1. Run the focused validation tests with an available project interpreter.
2. Verify export provenance and measure the provisional eligibility rules,
   including exclusions around long gaps.
3. Keep the station checker and its test deferred until 17 December 2026.
