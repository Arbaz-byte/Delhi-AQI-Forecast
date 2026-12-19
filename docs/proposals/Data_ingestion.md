# Decision Record: Dual-Source Historical Data Intake and Audit

**Prepared:** 7 December 2026\
**Decision recorded:** 12 December 2026; superseded for live use on 19 December 2026\
**Project:** Delhi AQI Forecast --- Ashok Vihar, Delhi\
**Status:** Historical station-data gathering, independent source audit,
cross-source comparison, and source selection are complete.
**Decision:** Use XKDR (`site_1420`) as the only frozen historical source for
training, validation and evaluation. XKDR is not a live feed. Keep OpenAQ as
candidate audit evidence; do not use it to train, fill XKDR gaps or serve
until it passes D4. See `docs/decision.md`.

## 1. Summary

The project completed its historical data collection from
two sources:

1.  **OpenAQ** --- location `8917`
2.  **XKDR** --- site `site_1420`

Both sources are stored separately in year-wise raw-data directories,
with fetch manifests. The dual-source audit and source-selection work in
`notebooks/03_ingestion_data.ipynb` is now complete. The selected source is
XKDR alone for the station training/testing data.

Raw source files will remain separate and unchanged. We will not assume
that the sources are interchangeable, combine their observations
automatically, or select a source merely because it has more rows or a
longer date range.

The audit inventories the ingested data, evaluates each source
independently, compares genuinely overlapping periods, and records the
decision and its limitations. The next step is to validate the exported XKDR-only hourly series, define
modeling eligibility and chronological evaluation splits, and then begin
forecasting work.

The notebook's analysis cutoff is **11 December 2026**. This is an analysis
boundary, not a claim that either source contains observations through that
date. XKDR's latest PM2.5 observation in the audited extract is 8 November
2026 (33 days before the cutoff).

## 2. Current ingestion position

### 2.1 Existing raw-data layout

``` text
data/
└── raw/
    ├── OpenAq/
    │   └── location_8917/
    │       ├── 2018/
    │       ├── 2019/
    │       ├── 2020/
    │       ├── 2021/
    │       ├── 2022/
    │       ├── 2025/
    │       ├── 2026/
    │       ├── fetch_manifest.csv
    │       └── fetch_manifest_monthly.csv
    │
    └── Xkdr/
        └── location_site_1420/
            ├── 2018/
            ├── 2019/
            ├── 2020/
            ├── 2021/
            ├── 2022/
            ├── 2023/
            ├── 2024/
            ├── 2025/
            ├── 2026/
            ├── fetch_manifest.csv
            └── fetch_manifest_monthly.csv
```

The year directories contain downloaded source data and related files.
The audit inventoried the stored yearly Parquet files and their metadata;
folder names and manifest statuses were not used as substitutes for
observation-level coverage.

### 2.2 Manifest-level observations

The audited manifests show this broad availability:

  Year   OpenAQ manifest   XKDR manifest
  ------ ----------------- ---------------
  2018   Successful        Successful
  2019   Successful        Successful
  2020   Successful        Successful
  2021   Successful        Successful
  2022   Successful        Successful
  2023   Empty             Successful
  2024   Empty             Successful
  2025   Successful        Successful
  2026   Successful        Successful

These are fetch-manifest statuses, not proof of complete hourly
coverage. Manifest row counts must not be treated as equivalent to valid
hourly PM2.5 or PM10 observations without inspecting the actual data.

The manifests and stored partitions indicate:

-   OpenAQ uses sensor identifiers `26032` and `34785` in earlier
    available years and `12235001` and `12235002` in recent years.
-   XKDR records separate PM2.5 and PM10 row counts, alongside total
    rows and server row counts.
-   The visible XKDR 2026 manifest reports a last observation timestamp
    of `2026-11-08T22:00:00`, although the request period extends to 7
    December 2026.
-   The visible OpenAQ 2026 manifest reports a last observation
    timestamp of `2026-12-07T05:30:00`.

The audit reconciled manifest-level records with stored observations.
Across the audited files it found 79,118 OpenAQ rows and 147,424 XKDR rows.
The manifest counts are inventory facts only; the coverage decision below
uses observed timestamps and pollutant-specific denominators.

### 2.3 Completion status and selected source

**Completed:**

-   Initial historical collection from OpenAQ location `8917`.
-   Initial historical collection from XKDR site `site_1420`.
-   Separate raw storage for each source.
-   Year-wise data organization.
-   Fetch manifests, including monthly manifests.
-   Independent audits, overlap comparison, and the source-selection
    decision recorded in Notebook 03.

**Audit decision and evidence:**

-   XKDR passes the notebook's 75% annual coverage gate in all seven
    complete years from 2019 through 2025 for both PM2.5 and PM10 (lowest
    complete-year coverage: 85.7%). OpenAQ passes in one of seven years.
-   All four tested OpenAQ sensor/pollutant series fail the notebook's
    pre-set equivalence gate. Similar clock alignment and high correlation
    do not establish interchangeability.
-   The scorecard reports a 33-day latest-data delay and a 33-day longest
    PM2.5 gap for XKDR; the notebook distinguishes the 15-day longest
    in-history gap from the end-of-file tail.
-   **Selected:** XKDR `site_1420` only for training and testing. OpenAQ
    remains raw audit evidence and is not a training, serving, or gap-fill
    source.
-   **Interim export created:** `data/interim/ashok_vihar_hourly_xkdr.parquet`
    contains 76,863 hourly rows from 2018-02-01 08:00 through 2026-11-08
    22:00 IST. PM2.5 is present in 73,419 hours (95.5%) and PM10 in 74,005
    hours (96.3%); missing values remain missing.
-   **Still pending:** validate modeling eligibility, define leakage-safe
    row rules, and create chronological train/test splits.

## 3. Scope and principles

### 3.1 In scope

1.  Inventory existing OpenAQ and XKDR raw data.
2.  Audit each source independently using a common audit framework.
3.  Establish timestamp, timezone, measurement-period and unit
    semantics.
4.  Measure completeness and data quality at yearly, monthly and hourly
    levels.
5.  Investigate sensor identifiers, sensor transitions and available
    metadata.
6.  Compare measurements only over periods where observations are
    genuinely comparable.
7.  Decide which source, period and pollutant records are eligible for
    forecasting.
8.  Export reproducible audit reports and, after approval, a selected
    interim dataset.

### 3.2 Out of scope

-   Further historical downloading unless the audit identifies a
    specific, approved ingestion gap.
-   Modifying or overwriting raw source files.
-   Automatically merging OpenAQ and XKDR observations.
-   Filling missing hours through interpolation during the audit.
-   Treating one source as ground truth without independent evidence.
-   Forecast model development, feature engineering and model selection.
-   Automated daily serving or scheduled forecast refresh.

### 3.3 Data-handling principles

-   **Raw data is immutable:** audit and comparison code reads raw files
    without modifying them.
-   **Source identity is retained:** observations and reports remain
    traceable to provider, location/site, sensor where available, and
    source file.
-   **No silent cleaning:** invalid values, duplicates, missing periods
    and extreme observations are reported before any exclusion or
    correction.
-   **No assumed equivalence:** matching timestamps alone do not prove
    matching measurement intervals or instruments.
-   **Explicit cutoff:** apply the 11 December 2026 analysis boundary
    consistently. Preserve original source timestamps and document the
    cutoff convention.
-   **Reproducibility:** record configuration, input files, audit rules,
    software assumptions and outputs.

## 4. Executed audit notebook and method

Executed:

``` text
notebooks/
└── 03_ingestion_data.ipynb
```

The notebook is the analysis and decision record for this phase. It
orchestrates reusable functions, displays tables and plots, explains
findings, and records decisions. The method below describes the audit
scope used; the recorded results and decision are in the notebook.

### Part 0 --- Configuration and source inventory

**Objective:** establish exactly what data is available before analysis.

Tasks:

-   Resolve the project root and define raw, interim and report paths.
-   Set the analysis cutoff to 11 December 2026.
-   Discover yearly files for OpenAQ and XKDR.
-   Read yearly and monthly fetch manifests.
-   Inventory file names, formats, sizes, date partitions and metadata
    sidecars.
-   Record missing year folders, missing files, empty partitions and
    manifest/file inconsistencies.
-   Confirm that the notebook reads the intended project data.

**Outputs:**

-   Source inventory table.
-   Manifest summary for each source.
-   Missing or unexpected file report.
-   Inventory CSV.

### Part 1 --- Independent source audits

**Objective:** assess OpenAQ and XKDR separately before comparing them.

Run the same conceptual audit framework for each source, with
source-specific schema adapters where necessary.

#### 1A. Schema and metadata

Inspect and report:

-   Available columns and data types.
-   Pollutant/parameter names.
-   Measurement values and units.
-   Observation-period start and end fields.
-   Timestamp timezone information and precision.
-   Location/site identifiers and coordinates, where supplied.
-   Sensor identifiers and sensor metadata.
-   Available quality flags and source-specific metadata.
-   Metadata changes between years or partitions.

Document original field meanings before normalizing or renaming fields.

#### 1B. Timestamp and temporal integrity

Investigate:

-   Whether timestamps represent period starts, period ends or another
    convention.
-   Whether timestamps are UTC, IST or timezone-naive.
-   Whether observations represent hourly measurements or another
    aggregation interval.
-   Duplicate source-period keys.
-   Non-monotonic timestamps.
-   Observations outside the requested period.
-   Observations after the 11 December 2026 analysis cutoff.
-   Unexpected timestamp offsets and interval irregularities.

Retain original timestamps. Any derived common timestamp must be
documented and must not replace the source timestamp.

#### 1C. Measurement validity

For PM2.5 and PM10 separately, report:

-   Total rows and non-null observations.
-   Null and non-finite values.
-   Negative values and other invalid measurements under documented
    rules.
-   Unit consistency.
-   Duplicate observations.
-   Distribution summaries and quantiles.
-   Extreme values for review, without automatically deleting them.
-   Pollutant availability by year and month.

Do not impose arbitrary upper limits or remove unusual values simply
because they are extreme. Flag them for investigation and document any
later eligibility rule.

#### 1D. Coverage and missingness

Calculate coverage at appropriate resolutions:

-   Yearly observations and expected periods.
-   Monthly observation counts and coverage.
-   Hourly coverage and missing-hour counts.
-   Missing-hour run lengths and longest gaps.
-   First and last valid observations.
-   Gaps between years and around sensor transitions.
-   Coverage separately for PM2.5 and PM10.
-   Coverage separately by sensor where applicable.

The expected-hour denominator must use a clearly stated time convention
and requested interval. A successful yearly fetch is not evidence of a
complete year.

**Outputs for each source:**

-   Schema and metadata report.
-   Timestamp integrity report.
-   Measurement quality report.
-   Yearly and monthly coverage tables.
-   Hourly gap report.
-   Sensor/metadata transition report.
-   Source-specific audit summary.

### Part 2 --- Statistical and temporal characterization

**Objective:** understand each source's behavior before drawing
cross-source conclusions.

For each source and pollutant, examine:

-   Distribution and descriptive statistics.
-   Monthly and seasonal patterns.
-   Hour-of-day patterns, where temporal resolution supports them.
-   Missingness patterns by month and season.
-   Extreme observations and sustained unusual periods.
-   PM2.5 and PM10 availability and relationship.
-   Changes around sensor or metadata transitions.

Use comparable plots and table definitions for both sources.

Statistical differences between sources must not automatically be
interpreted as data errors. They may reflect instruments, siting,
aggregation, time alignment or other source characteristics.

**Outputs:**

-   Distribution comparison plots.
-   Monthly/seasonal profile plots.
-   Coverage visualizations.
-   Pollutant relationship summaries.
-   Sensor-transition diagnostics.

### Part 3 --- Overlapping-period comparison

**Objective:** determine whether and how the two sources can be compared
during overlapping periods.

Begin only after the independent audits establish relevant timestamp,
unit and aggregation semantics.

Tasks:

1.  Identify overlapping valid periods for each pollutant.
2.  Establish whether source locations and measurement definitions are
    sufficiently comparable.
3.  Determine a defensible timestamp alignment rule, if one exists.
4.  Match observations only when their measurement intervals are
    comparable.
5.  Report matched and unmatched observation counts.
6.  Compare paired PM2.5 and PM10 measurements.
7.  Investigate differences by year, month, season and sensor segment.
8.  Examine whether agreement changes over time or across sensor
    transitions.

Where paired observations are justified, calculate:

-   Mean absolute error (MAE).
-   Mean bias (XKDR minus OpenAQ; state this sign convention in
    outputs).
-   Root mean squared error (RMSE), where useful.
-   Pearson and/or Spearman correlation, with limitations stated.
-   Paired-observation counts and coverage.
-   Difference distributions and agreement plots.

Correlation alone is not evidence of measurement interchangeability.
Error and correlation metrics must be interpreted alongside units,
timing, measurement methods, instrument metadata and coverage.

If observations cannot be aligned defensibly, report that limitation
rather than forcing a comparison.

**Outputs:**

-   Overlap-period inventory.
-   Matched-pair dataset or reproducible matching specification.
-   Matched/unmatched counts.
-   Per-pollutant comparison metrics.
-   Difference and agreement plots.
-   Comparability limitations report.

### Part 4 --- Source evaluation and selection

**Objective:** make an explicit, evidence-based decision about the
forecasting input.

Evaluate each source using the same documented criteria:

  -----------------------------------------------------------------------
  Criterion                           Evaluation question
  ----------------------------------- -----------------------------------
  Historical coverage                 How much usable history is
                                      available?

  Hourly continuity                   Are observations sufficiently
                                      continuous for forecasting?

  Missingness                         How frequent and how long are data
                                      gaps?

  Measurement semantics               Are units, intervals and timestamps
                                      understood?

  Sensor provenance                   Are sensor identities and
                                      transitions documented?

  Data integrity                      Are duplicates, invalid values and
                                      schema inconsistencies understood?

  Pollutant availability              Are PM2.5 and PM10 available over
                                      the intended period?

  Temporal stability                  Does data behavior change across
                                      years or sensor segments?

  Cross-source evidence               Where comparison is valid, what
                                      does the overlap investigation
                                      show?

  Operational suitability             Is the source sufficiently
                                      documented and reproducible?
  -----------------------------------------------------------------------

Do not select a source by raw row count alone. Do not create a numerical
score unless criteria, weights and thresholds are agreed and justified.

The selection report should state:

-   Primary source selected, or why no source is yet eligible.
-   Selected pollutant(s).
-   Approved historical period.
-   Sensor segments included or excluded and the evidence for each
    decision.
-   Known limitations and unresolved questions.
-   Whether the second source is retained for diagnostics or has an
    approved limited role.
-   Conditions that must be met before forecasting work begins.

**Default decision principle:** prefer one consistent source for the
initial forecasting baseline if it meets agreed quality and coverage
requirements. Multi-source integration or gap-filling is a separate
decision and must not happen automatically.

### Part 5 --- Selected-source interim export

**Objective:** export an auditable hourly working series from the selected
source without merging sources or filling gaps.

Notebook 03 has completed this export for XKDR site `site_1420`:

-   `data/interim/ashok_vihar_hourly_xkdr.parquet` has one row per IST
    clock hour, `pm25`/`pm10` columns, a `source` label, and
    `available_from_ist` one hour after the period start.
-   Missing observations remain missing; no OpenAQ rows or interpolation
    are included.
-   The export spans 2018-02-01 08:00 through 2026-11-08 22:00 and has
    76,863 rows.

Before modeling, validate the export, retain any additional source-file
lineage required by the training pipeline, establish row eligibility and
chronological splits, and record any exclusions.

## 5. Audit implementation

The notebook focuses on orchestration and interpretation. Reusable audit
and comparison logic lives in the package.

``` text
src/
└── aqi/
    ├── ingest/
    │   ├── openaq.py
    │   ├── aqi_xkdr.py
    │   └── ...
    └── audit.py

notebooks/
└── 03_ingestion_data.ipynb

tests/
├── test_audit.py
├── test_source_adapters.py
├── test_openaq.py
└── test_aqi_xkdr.py
```

Responsibilities:

-   `audit.py`: source normalization, independent audits, missingness,
    duplicates, temporal coverage, gaps, overlap matching, paired metrics,
    and comparison summaries.
-   Source-specific adapters: map each source's actual schema into the
    audit framework without discarding original fields.
-   `03_ingestion_data.ipynb`: configure and run audits, display results,
    document interpretation and record the selection decision.
-   Tests: verify audit and comparison functions using controlled
    offline fixtures, including edge cases.

The existing ingestion scripts and raw-data layout should not be changed
merely to accommodate the audit notebook.

## 6. Audit outputs

Keep generated reports separate from raw inputs.

``` text
reports/
└── ingestion_audit/
    ├── tables/
    │   ├── 01_inventory_vs_manifest.csv
    │   ├── 04_gap_summary.csv
    │   ├── 10_scorecard.csv
    │   └── ...
    └── figures/
        └── ...

data/
└── interim/
    └── ashok_vihar_hourly_xkdr.parquet
```

The audit reports and selected-source export were generated at these
locations. The interim file is a working hourly series, not a finalized
leakage-safe training or testing dataset.

## 7. Decision gates

### Gate 1 --- Inventory is trustworthy

Proceed when:

-   Expected raw partitions have been discovered.
-   Manifests have been read and reconciled with stored files.
-   Missing, empty and partial requests are identified.
-   The analysis cutoff is consistently applied.

### Gate 2 --- Each source is independently understood

Proceed when:

-   Units and timestamp semantics are documented or explicitly marked
    unresolved.
-   Sensor and metadata transitions are identified.
-   Duplicate and invalid observations are quantified.
-   Yearly, monthly and hourly coverage is measured.
-   Major gaps and limitations are documented.

### Gate 3 --- Cross-source comparison is defensible

Run paired numerical comparisons only when:

-   Measurement definitions are sufficiently comparable.
-   Timestamp and aggregation alignment is justified.
-   The matching rule is documented.
-   Matched and unmatched counts are reported.

If these conditions are not met, retain the independent audit findings
and state that direct measurement comparison is inconclusive.

### Gate 4 --- Dataset selection is approved

Prepare the final interim dataset only when:

-   The primary source and usable period are explicitly selected.
-   Pollutant and sensor inclusion rules are documented.
-   Known limitations are accepted.
-   The final dataset is traceable to raw source files.
-   Final integrity and coverage checks pass.

If neither source meets agreed requirements, pause and revise the data
strategy before model development.

## 8. Success criteria

This phase is successful when the project has:

1.  A reproducible inventory of ingested OpenAQ and XKDR data through
    the 11 December 2026 analysis cutoff.
2.  Independent, source-specific audit results using consistent
    definitions.
3.  Documented timestamp, timezone, unit, aggregation and sensor
    assumptions.
4.  Yearly, monthly and hourly coverage and missingness reports for
    PM2.5 and PM10.
5.  A documented investigation of overlapping periods, with numerical
    comparisons only where justified.
6.  An explicit source-selection decision and approved historical
    training range, or a documented no-go decision.
7.  A traceable interim dataset only if the selection gate is passed.
8.  Tests for reusable audit and comparison functions.

The phase is not successful merely because both sources have been
downloaded or because one has more rows. It is successful when the
project can explain which observations are suitable for forecasting, why
they are suitable, what was excluded, and how the result can be
reproduced.

## 9. Next phase after the source decision

The notebook has exported the selected hourly series. Before modeling:

1.  Validate `data/interim/ashok_vihar_hourly_xkdr.parquet` and its
    provenance/availability-time fields; do not merge OpenAQ or interpolate.
2.  Establish leakage-safe training-row eligibility and chronological
    train/test splits, and quantify exclusions.
3.  Keep live-source selection open. Do not recheck XKDR for live deployment;
    the live acceptance gate is D4 in `docs/decision.md`.
4.  Build reproducible rolling-origin baselines for the 24-, 48- and
    72-hour forecasting horizons.
5.  Review baseline performance and data limitations before feature
    engineering or model comparison.

Automated daily serving refresh remains outside this phase.

------------------------------------------------------------------------

## Decision recorded 12 December 2026

1. **Select XKDR `site_1420` as the only frozen historical source** for
   training, validation and evaluation. It passes the 75% annual coverage gate
   in 7/7 complete years for both pollutants; OpenAQ passes in 1/7. XKDR is
   not a live feed under the 19 December 2026 decisions.
2. **Do not use OpenAQ** to train, serve, or fill missing XKDR hours. The
   overlap audit found the series close but not equivalent under the
   pre-set gate.
3. Use XKDR's documented-in-notebook IST timestamp interpretation without an
   additional shift. Keep missing hours missing; apply the notebook's
   availability timing when constructing forecast examples.
4. Preserve flagged high values, long flat runs, and PM2.5-greater-than-PM10
   rows for review rather than silently deleting them.
5. Mark the historical station-data gathering and source-selection phase
   complete. The hourly interim export exists; modeling eligibility rules,
   chronological train/test partitions, and evaluation remain future work.

The decision is specific to Ashok Vihar station data and the audited
extracts. It does not certify CPCB measurement accuracy or settle the
freshness of later XKDR data.
