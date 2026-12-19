# 03 — Dual-source ingestion audit: goal and execution contract

**Project:** Delhi AQI Forecasting  
**Station:** Ashok Vihar, Delhi — DPCC / XKDR `site_1420`  
**Sources:** OpenAQ and XKDR (India Air Quality Database)  
**Audit cutoff:** 11 December 2026 23:00 IST  
**Decision recorded:** 12 December 2026; live-use status superseded 19 December 2026
**Status:** Audit, source selection, and XKDR-only interim export complete;
modeling eligibility and evaluation splits are next.

## Goal

This goal has been completed in `notebooks/03_ingestion_data.ipynb`. XKDR site `site_1420` is the sole frozen historical source for training, validation and evaluation. Under D1–D2 it is not a live feed and no live source is selected. OpenAQ remains candidate audit evidence and must not be used for training, serving or gap-filling.

Historical station data gathering, independent audits, source comparison, and source selection are complete. The notebook also exported the selected XKDR-only hourly interim dataset; modeling eligibility and chronological train/test splits remain pending.

## Inputs

### OpenAQ
- Existing year-wise or earlier Parquet partitions under `data/raw/OpenAq/`.
- Existing per-fetch `.meta.json` files and CSV manifests, where available.
- Preserve location and sensor identity. Ashok Vihar CPCB location `8917` is the known current-feed candidate; do not assume every Parquet under the root belongs to this location.

### XKDR
- Existing raw year-wise Parquet/CSV partitions under `data/raw/Xkdr/`.
- Fetch metadata and yearly/monthly manifests, where available.
- Known station key from the successful test: `site_1420`.
- The notebook verified the XKDR timestamp fields and the consistency of
  `collected_at` with its UTC representation under the documented IST
  interpretation.

## Outputs

All generated audit reports are written under `reports/ingestion_audit/`:
- Source file inventory
- Manifest inventory and consistency notes
- Source schema and metadata inspection
- Timestamp integrity and timestamp-minute diagnostics
- Measurement quality summaries for PM2.5 and PM10
- Yearly/monthly coverage tables
- Gap and sensor-transition diagnostics
- Source-separated distribution figures
- Comparability gate and final source-decision record

The notebook does not merge the sources. It exports the selected XKDR-only
hourly interim series to `data/interim/ashok_vihar_hourly_xkdr.parquet`;
leakage-safe eligibility and chronological evaluation splits remain later
steps.

## Required section format

Every substantive section must contain:
1. **Objective** — the question being answered.
2. **Method** — exact fields, denominator, assumptions and code.
3. **Results** — displayed tables/plots with saved outputs.
4. **Observation** — facts directly supported by the outputs.
5. **Conclusion / decision** — interpretation or decision, left blank where evidence is insufficient.

## Non-negotiable rules

- No OpenCity analysis in this phase.
- Raw files are read-only.
- Never silently drop duplicates, invalid timestamps, extreme values or nulls.
- Do not fill missing hours or interpolate.
- Do not infer timezone, period start/end or unit from value patterns alone.
- Do not compare concentrations until pollutant, unit, site, time basis and measurement-period semantics are understood.
- Do not equate the XKDR site identifier with an OpenAQ location or sensor identifier without evidence.
- Keep source identity and source-file provenance on every audit row.
- Use the same 11 December 2026 23:00 IST cutoff in both independent audits.
- An empty report or missing manifest is a finding, not a reason to assume success.

## Audit implementation note

The notebook inspected the saved source schemas and verified that all
147,424 XKDR timestamps were on the hour. No XKDR rows differed between
`collected_at_utc` and `collected_at` when the latter was interpreted as
IST. The audit and its limitations are recorded in the notebook.

## Audit outcome

- XKDR passed the 75% yearly-coverage gate in 7/7 complete years (2019–2025) for both PM2.5 and PM10; OpenAQ passed in 1/7.
- All four tested OpenAQ sensor/pollutant series failed the pre-set equivalence gate.
- XKDR's latest PM2.5 observation was 33 days before the cutoff. The longest in-history gap was 15 days; the scorecard's 33-day gap includes the end-of-file tail.
- The notebook exported `data/interim/ashok_vihar_hourly_xkdr.parquet`:
  76,863 hourly rows from 2018-02-01 08:00 to 2026-11-08 22:00 IST, with no
  interpolation and no OpenAQ rows.
- Use XKDR only for station training/testing. Keep gaps and flagged observations visible; do not blend OpenAQ or interpolate during dataset preparation.

## Next steps

1. Validate the existing XKDR-only interim export and its provenance.
2. Define leakage-safe eligibility and chronological train/test splits.
3. Leave live-source selection open. D4, recorded in `docs/decision.md`, is required before any source can be approved for live use.

## Offline tests

From the repository root:

```bash
PYTHONPATH=src python -m pytest tests/test_source_adapters.py -v
```

These tests mock Parquet reading and use temporary CSV fixtures. They do not call APIs or require credentials.
