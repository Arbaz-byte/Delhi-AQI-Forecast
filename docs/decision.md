# Project decisions

## Decision (19 Dec 2026)

| # | Decision |
|---|---|
| **D1** | **XKDR is the historical source for training, validation and evaluation only. It is not a live feed.** |
| **D2** | **The live data feed is OPEN: no source is selected and one is still being sourced.** Nothing in the pipeline may assume live data until a source passes D4. |
| **D3** | **Tier 1 is retrospective.** Train, validate and test on the frozen export (2018-02-01 08:00 to 2026-11-08 22:00). Development data runs to 2025-09-30; winter 2025-26 is kept for one final test. |
| **D4** | **A live source is accepted only if all of these hold:** (a) hourly PM2.5 and PM10 for Ashok Vihar with a known publication delay; (b) retrievable history overlapping the XKDR window with at least 500 matched pairs, because XKDR can no longer supply new overlap, and a source with no overlap is *undetermined*, not a pass; (c) agreement measured per sensor with the notebook 03 thresholds, or, if it fails them, an explicit backtest in which the model is served with that source's values; (d) source label and provenance kept on every row, with no mixing into the training history without that evidence. |
| **D5** | **Superseded text in notebook 03:** §10 decisions 1 and 3 (use XKDR for the live refresh; confirm the 33-day tail was a download-timing effect) and the §4 conclusion that the delay was a property of when the copy was downloaded. This section replaces them. |

The only candidate with overlapping history today is OpenAQ's current sensor pair (12235002 for PM2.5, 12235001 for PM10). It **failed** the notebook 03 gate (close share 71.8% and 76.9% against 80% needed; correlation 0.996 and 0.995; bias −0.20 and −0.08 µg/m³). It stays a candidate only through an OpenAQ-served backtest, not as an approved source.

## Implementation note (20 Dec 2026)

The Ashok Vihar XKDR station-weather fetcher is implemented in
`src/aqi/ingest/xkdr_weather.py`, with offline coverage in
`tests/test_xkdr_weather.py`. It fetches AT, RH, WS, WD, SR, BP and RF from
`site_1420` and keeps source units, missing values and provenance. This
implementation does not approve XKDR weather as live data or resolve O1:
November 2024 must still be compared against Open-Meteo, and solar radiation
must still be checked for the ±1-hour clock test.