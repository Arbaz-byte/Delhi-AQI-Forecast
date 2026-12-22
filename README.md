# Delhi AQI Forecasting

Forecasting Delhi PM2.5 **24–72 hours ahead** with **prediction intervals whose
coverage is actually measured** — built from public station data, weather and
satellite fire detections.

> **Status: retrospective station export complete; live source open.** XKDR
> (`site_1420`) is the historical source for training, validation and
> evaluation only, not a live feed. OpenAQ's current sensor pair is a candidate
> only; it failed the Notebook 03 agreement gate and has not been approved.
> The notebook has exported an XKDR-only hourly interim dataset. Notebook 04's
> saved results report all eight structural checks passing; the updated
> validation tests have not yet been rerun. See
> [`docs/04_export_validation.md`](docs/04_export_validation.md). Modeling
> eligibility, chronological evaluation, other-input integration and
> forecasting remain ahead.

## Why this project

Plenty of AQI predictors exist. The goal here is honest evaluation on real,
messy data: fair baselines (persistence first), time-correct validation, and
intervals whose claimed confidence can be checked — including where the model
fails (Diwali spikes, wind shifts, rare extremes).

## Current scope (v1)

1. **Complete:** gather and audit the historical Ashok Vihar station sources.
2. **Decisions recorded 19 Dec 2026:** XKDR is the frozen historical source,
   but it is not an approved live feed. The live source remains open and no
   live source may be assumed. The 2018-02-01–2026-11-08 export is the
   retrospective Tier 1 dataset; development runs to 2025-09-30 and winter
   2025-26 is the final test. OpenAQ is not live-approved until D4 passes.
3. **Completed 15 Dec 2026:** review the interim export-validation results and
   record the remaining timing, coverage, weather, and code-test limitations.
4. **Implemented 20 Dec 2026:** added `src/aqi/ingest/xkdr_weather.py` and
   offline coverage for `tests/test_xkdr_weather.py`. The module fetches
   Ashok Vihar on-site weather (AT, RH, WS, WD, SR, BP and RF) in separate,
   parameter-labelled yearly/XKDR files and manifests. It is not a live feed.
5. **Completed 22 Dec 2026:** added the analysis helpers in
   `src/aqi/station_weather.py` and 21 focused tests in
   `tests/test_station_weather.py`; all pass. Notebook 05 confirms the station
   clock is IST at the start of the hour, but its wind record cannot resolve
   Open-Meteo's November 2024 break (O1 remains open). See
   [`docs/decision.md`](docs/decision.md) and [`docs/LOG.md`](docs/LOG.md).
6. **Next (24 Dec):** fetch Open-Meteo weather using an explicit `models=`
   choice into a new location, then rerun Notebook 05 sections 5–7 against the
   existing station data; review section 6.2's before/after agreement results
   as well. No Open-Meteo fetch or data-file changes were made on 22 Dec. After
   that comparison, define leakage-safe eligibility and chronological
   evaluation before integrating approved inputs.

The source audit and selection are documented in
[`notebooks/03_ingestion_data.ipynb`](notebooks/03_ingestion_data.ipynb) and
[`docs/proposals/Data_ingestion.md`](docs/proposals/Data_ingestion.md).
The audit used an 11 December 2026 cutoff. XKDR's latest PM2.5 observation
in that extract was 8 November 2026, but XKDR is historical-only under D1 and
is not a candidate for live inference. OpenAQ's current sensor pair 12235002
(PM2.5) and 12235001 (PM10) failed Notebook 03's gate: close share 71.8% /
76.9% versus 80% required, correlation 0.996 / 0.995, and bias −0.20 /
−0.08 µg/m³. It may be tested only through an OpenAQ-served backtest.
No modelling has been completed.
The export-validation notebook is read-only and its saved results do not
resolve the one-hour clock ambiguity or justify live serving.

## Setup

```bash
git clone https://github.com/<Arbaz-byte>/delhi-aqi-forecast.git
cd delhi-aqi-forecast
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
cp .env.example .env             # add keys only when a source needs one
```

## Layout

```
delhi-aqi-forecast/
├── README.md
├── LICENSE
├── pyproject.toml
├── .env.example
├── data/
│   ├── README.md        data dictionary and decisions
│   ├── raw/             as downloaded (not committed)
│   └── interim/         cleaned, aligned Parquet (not committed)
├── notebooks/           audit and exploration
└── src/aqi/
    └── ingest/          one module per data source
```

Folders are added only when the work needs them.

## Data and licensing

Raw datasets are not redistributed. Each source's terms are checked and
recorded in `data/README.md`, and the repo ships download code and attribution
instead of data. API keys live in `.env` and are never committed.

## License

Code: [MIT](LICENSE). Data remains under each source's own terms.
