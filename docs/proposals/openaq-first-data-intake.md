# Proposal: Shift to an OpenAQ-First Historical Data Intake

**Prepared:** 6 December 2026  
**For:** Project collaborators  
**Decision requested:** Approve OpenAQ as the sole candidate PM2.5 training source for the next phase, subject to a historical coverage and quality gate.

## Summary

The OpenCity–OpenAQ comparison has answered its immediate questions about the overlapping records: the stored timestamps support a shared IST clock, and a four-row OpenCity mean beginning at H+15 minutes matches the overlapping OpenAQ hours much better than taking the first OpenCity row. These are useful audit findings, but they do not prove that the providers publish interchangeable measurements.

To keep the project moving, we propose closing further OpenCity seam analysis and shifting to an **OpenAQ-first data intake**. We will collect available historical PM2.5 records in year-sized requests, retain their sensor and request metadata, and assess the merged data before substantial preprocessing or model work. We will proceed only if the resulting coverage is suitable for the project.

## Why change direction

- The OpenCity comparison has produced a documented clock and aggregation finding; additional attempts to reconcile the sources are not necessary for the next modeling decision.
- OpenAQ location 8917 is the current feed and is therefore the clearest candidate for train/serve consistency.
- OpenAQ metadata lists older PM2.5 sensor history, but metadata date ranges alone do not establish usable hourly coverage. A bounded winter 2020–21 probe of sensor 26032 returned 762 rows over 2,160 requested hours (35.28%), with a longest gap of 20 days and 18 hours.
- The probe also showed timestamps at :30 and inconsistent best lags against the older, unlabelled OpenCity AQI-like series. It is not sufficient evidence to add those older records to training.

## Proposed scope and decisions

1. Treat OpenAQ location 8917 PM2.5 as the sole **candidate** training source for the next phase.
2. Fetch candidate historical periods in year-sized requests to make ingestion manageable and coverage differences visible.
3. Keep raw partitions, request metadata, sensor IDs, units, and original period timestamps. Do not combine sensor records blindly.
4. Build a coverage and quality report before choosing a final training range.
5. Keep OpenCity seam results as historical diagnostics. Do not use OpenCity to extend the OpenAQ series or fill its missing hours under this plan.
6. If OpenAQ history does not meet agreed coverage requirements, pause and revisit source selection rather than silently relaxing the gate or merging sources.

## Work plan

### 1. Inventory and fetch

- Review OpenAQ metadata for location 8917 and identify candidate PM2.5 sensors and their reported date ranges.
- Request the relevant historical periods in separate year-sized pulls.
- Save each raw response and its request/sensor metadata; record failed, empty, or partial requests explicitly.
- Preserve sensor identity and the API's start/end timestamps through ingestion.

### 2. Produce a coverage and quality manifest

For each year, sensor, and parameter, report:

- requested period, returned rows, first and last observation timestamps;
- timestamp zone and relationship between period start and period end;
- units, nulls, invalid or duplicate sensor-period keys;
- hourly and monthly coverage, missing-hour runs, and gaps between years;
- sensor changes and extreme values that need review.

Agree on minimum useful coverage before reviewing the final counts. A year-sized request is only a request boundary, not evidence that the year is complete.

### 3. Make a go/no-go decision

- **Go:** if timestamp semantics, units, sensor identity, and coverage are understood and sufficient, build a canonical OpenAQ-only hourly series and continue with missingness, preprocessing, eligibility analysis, and baselines.
- **No-go:** if historical coverage is too sparse, inconsistent, or poorly documented, stop before model work and reconsider the training period or other sources.

Missing hours remain missing unless a later, separately tested rule justifies a fill. Preserve provenance so any sensor transition can be reviewed.

### 4. Continue to forecasting

After the OpenAQ dataset passes the gate:

1. Apply leakage-safe training-row eligibility rules and measure how many rows each rule removes.
2. Establish rolling-origin baselines for the 24-, 48-, and 72-hour horizons.
3. Continue to feature engineering and model comparison only after the baselines are reproducible.
4. Keep automated daily serving refresh out of this phase. A later Phase 6 workflow can fetch a recent 7–14-day window and store only a small forecast log.

## Out of scope for this phase

- Further tuning of the OpenCity aggregation or clock offset.
- Merging OpenCity and OpenAQ to extend or fill the target.
- Interpolation across OpenAQ outages.
- Building the daily GitHub Actions forecast workflow.
- Model selection before the historical OpenAQ coverage gate and baseline evaluation.

## Success criteria

This shift is successful when the team has a reproducible, year-by-year OpenAQ coverage manifest and an explicit decision on the usable training range. If the data passes, the next work can proceed on one source with clear sensor and timestamp provenance; if it fails, the limitation is known before additional modeling effort is invested.
