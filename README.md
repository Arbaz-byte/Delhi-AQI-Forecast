# Delhi AQI Forecasting

Forecasting Delhi PM2.5 **24–72 hours ahead** with **prediction intervals whose
coverage is actually measured** — built from public station data, weather and
satellite fire detections.

> **Status: station-source audit complete.** The historical station-data
> gathering and source-selection phase is complete. XKDR (`site_1420`) is the
> sole selected source for training and testing; OpenAQ is retained as audit
> evidence only. The notebook has exported an XKDR-only hourly interim
> dataset. Notebook 04's saved results report all eight structural checks
> passing; the updated validation tests have not yet been rerun. See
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
2. **Decision recorded 12 Dec 2026:** use XKDR site `site_1420` alone for
   training and testing; do not train on, serve from, or fill XKDR gaps with
   OpenAQ.
3. **Completed 15 Dec 2026:** review the interim export-validation results and
   record the remaining timing, coverage, weather, and code-test limitations.
4. **Next:** run the focused validation tests with an available interpreter,
   verify provenance, then define leakage-safe eligibility and chronological
   evaluation before integrating other approved inputs.

The source audit and selection are documented in
[`notebooks/03_ingestion_data.ipynb`](notebooks/03_ingestion_data.ipynb) and
[`docs/proposals/Data_ingestion.md`](docs/proposals/Data_ingestion.md).
The audit used an 11 December 2026 cutoff; XKDR's latest PM2.5 observation
in that extract was 8 November 2026, so refresh/freshness must be checked
before any live use. No modelling has been completed.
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
