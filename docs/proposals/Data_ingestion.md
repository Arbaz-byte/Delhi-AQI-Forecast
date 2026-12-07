# Proposal: Dual-Source Historical Data Intake and Audit

**Prepared:** 7 December 2026\
**Project:** Delhi AQI Forecast --- Ashok Vihar, Delhi\
**Decision requested:** Approve the completed OpenAQ and XKDR historical
ingestion as the raw-data baseline, and approve a structured,
independent audit and source-selection phase before preparing the
forecasting dataset.

## 1. Summary

The project has completed its initial historical data collection from
two sources:

1.  **OpenAQ** --- location `8917`
2.  **XKDR** --- site `site_1420`

Both sources are stored separately in year-wise raw-data directories,
with fetch manifests. The project is moving from source-specific
ingestion work to **independent data auditing, cross-source comparison,
and documented dataset selection**.

Raw source files will remain separate and unchanged. We will not assume
that the sources are interchangeable, combine their observations
automatically, or select a source merely because it has more rows or a
longer date range.

The next notebook, `notebooks/03_ingestion_data.ipynb`, will inventory the
ingested data, audit each source independently, compare the sources over
genuinely comparable overlapping periods, and document a defensible
decision about the data to use for forecasting.

The analysis cutoff is **7 December 2026**. This is an analysis
boundary, not a claim that either source contains observations through
that date.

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
The visible XKDR project structure also includes yearly Parquet data and
metadata files. The exact files and schemas must be discovered from disk
during the audit rather than inferred from folder names.

### 2.2 Manifest-level observations

The currently inspected manifests show this broad availability:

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

The visible manifests also indicate:

-   OpenAQ uses sensor identifiers `26032` and `34785` in earlier
    available years and `12235001` and `12235002` in recent years.
-   XKDR records separate PM2.5 and PM10 row counts, alongside total
    rows and server row counts.
-   The visible XKDR 2026 manifest reports a last observation timestamp
    of `2026-11-08T22:00:00`, although the request period extends to 7
    December 2026.
-   The visible OpenAQ 2026 manifest reports a last observation
    timestamp of `2026-12-07T05:30:00`.

These observations are preliminary and must be verified against stored
partitions and metadata.

### 2.3 Completion status

**Completed:**

-   Initial historical collection from OpenAQ location `8917`.
-   Initial historical collection from XKDR site `site_1420`.
-   Separate raw storage for each source.
-   Year-wise data organization.
-   Fetch manifests, including monthly manifests.

**Not yet established:**

-   Reliable and continuous hourly coverage for either source.
-   Timestamp, unit and aggregation comparability.
-   Whether the two source locations and instruments represent
    comparable measurements.
-   Which source is the stronger candidate for forecasting.
-   Whether limited use of the second source is justified.
-   The final canonical hourly dataset and approved training range.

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
-   **Explicit cutoff:** apply the 7 December 2026 analysis boundary
    consistently. Preserve original source timestamps and document the
    cutoff convention.
-   **Reproducibility:** record configuration, input files, audit rules,
    software assumptions and outputs.

## 4. Proposed audit notebook

Create:

``` text
notebooks/
└── 03_ingestion_data.ipynb
```

The notebook is the analysis and decision record for this phase. It
should orchestrate reusable functions, display tables and plots, explain
findings, and record decisions. Reusable logic belongs in `src/aqi/` and
should be tested separately.

### Part 0 --- Configuration and source inventory

**Objective:** establish exactly what data is available before analysis.

Tasks:

-   Resolve the project root and define raw, interim and report paths.
-   Set the analysis cutoff to 7 December 2026.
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
-   Observations after the 7 December 2026 analysis cutoff.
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

### Part 5 --- Approved dataset preparation

**Objective:** produce an interim forecasting input only after the
source-selection decision is reviewed.

Tasks:

-   Apply approved source, pollutant, sensor and date-range rules.
-   Preserve source provenance and original timestamp fields.
-   Create documented canonical column names and data types.
-   Keep missing hours missing.
-   Do not interpolate or synthesize observations in this phase.
-   Check uniqueness at the approved observation key.
-   Record exclusions and row counts at each transformation step.
-   Re-run final integrity and coverage checks.
-   Export the dataset and metadata.

Candidate canonical fields may include:

-   `timestamp` --- documented canonical timestamp.
-   `timestamp_start` and `timestamp_end` --- where supplied and
    relevant.
-   `pm25` and `pm10` --- only when available and valid under approved
    rules.
-   `source` --- OpenAQ or XKDR.
-   `location_id` / `site_id`.
-   `sensor_id` --- where available.
-   `unit`.
-   `source_file` or another traceability field.

Do not assume every source supplies every field. Preserve
source-specific fields in raw data and metadata.

**Outputs:**

-   Approved interim Parquet dataset.
-   Dataset metadata JSON.
-   Final coverage and quality summary.
-   Selection decision report.
-   Transformation/exclusion log.

## 5. Proposed code organization

Keep the notebook focused on orchestration and interpretation. Reusable
audit and comparison logic should live in the package.

``` text
src/
└── aqi/
    ├── ingest/
    │   ├── openaq.py
    │   ├── aqi_xkdr.py
    │   └── ...
    │
    ├── audit.py
    ├── source_comparison.py
    └── ...

notebooks/
└── ingestion_data.ipynb

tests/
├── test_audit.py
├── test_source_comparison.py
├── test_openaq.py
└── test_aqi_xkdr.py
```

Responsibilities:

-   `audit.py`: source-independent checks for schema, missingness,
    duplicates, temporal coverage, gaps and measurement summaries.
-   `source_comparison.py`: overlap discovery, defensible timestamp
    matching, paired metrics and comparison summaries.
-   Source-specific adapters: map each source's actual schema into the
    audit framework without discarding original fields.
-   `ingestion_data.ipynb`: configure and run audits, display results,
    document interpretation and record the selection decision.
-   Tests: verify audit and comparison functions using controlled
    offline fixtures, including edge cases.

The existing ingestion scripts and raw-data layout should not be changed
merely to accommodate the audit notebook.

## 6. Proposed output layout

Keep generated reports separate from raw inputs.

``` text
reports/
└── source_audit/
    ├── inventory/
    │   ├── source_file_inventory.csv
    │   ├── manifest_summary_openaq.csv
    │   ├── manifest_summary_xkdr.csv
    │   └── inventory_issues.csv
    │
    ├── openaq/
    │   ├── schema_report.csv
    │   ├── timestamp_integrity.csv
    │   ├── yearly_coverage.csv
    │   ├── monthly_coverage.csv
    │   ├── hourly_gaps.csv
    │   ├── measurement_quality.csv
    │   └── sensor_transitions.csv
    │
    ├── xkdr/
    │   ├── schema_report.csv
    │   ├── timestamp_integrity.csv
    │   ├── yearly_coverage.csv
    │   ├── monthly_coverage.csv
    │   ├── hourly_gaps.csv
    │   ├── measurement_quality.csv
    │   └── sensor_transitions.csv
    │
    ├── comparison/
    │   ├── overlap_inventory.csv
    │   ├── matched_pair_counts.csv
    │   ├── paired_metrics.csv
    │   └── comparison_findings.md
    │
    └── decision/
        ├── source_selection_report.json
        ├── source_selection_report.md
        └── final_dataset_validation.json

data/
└── interim/
    └── selected_dataset/
        ├── delhi_aqi_hourly.parquet
        └── dataset_metadata.json
```

This is the target layout. Implementation may consolidate or add report
files if actual source schemas and audit findings require it. Reports
should record the run date, analysis cutoff, input files and relevant
audit-rule version.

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
    the 7 December 2026 analysis cutoff.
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

## 9. Next phase after approval

After the selected dataset passes its audit and selection gate:

1.  Establish leakage-safe training-row eligibility rules and quantify
    how many rows each rule removes.
2.  Build reproducible rolling-origin baselines for the 24-, 48- and
    72-hour forecasting horizons.
3.  Review baseline performance and data limitations.
4.  Proceed to feature engineering and model comparison only after
    baselines are reproducible.

Automated daily serving refresh remains outside this phase.

------------------------------------------------------------------------

## Decision requested

Approve the following:

-   Retain OpenAQ and XKDR as separate, immutable raw sources.
-   Treat historical ingestion from both sources as completed for the
    current collection run, subject to inventory verification.
-   Create `notebooks/ingestion_data.ipynb` as the source audit,
    comparison and selection notebook.
-   Audit each source independently before attempting cross-source
    matching.
-   Use 7 December 2026 as the analysis cutoff while reporting each
    source's actual last observation.
-   Keep audit reports and selection decisions reproducible.
-   Do not merge, interpolate, or finalize the forecasting dataset until
    the evidence-based selection gate has been reviewed.
