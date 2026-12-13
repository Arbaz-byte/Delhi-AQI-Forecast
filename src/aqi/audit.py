"""Utilities for validating and diagnosing environmental time series.

The helpers cover hourly data loading and structure checks, missing values and
range violations, constant runs, calendar features, wind analysis, and simple
time-series diagnostics such as anomalies and level shifts. They are intended
for reuse across weather, air-quality, and related environmental datasets.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence
import numpy as np
import pandas as pd

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

# Local Delhi seasons (differ from the IMD calendar on purpose; see notebook).

# Pre-Monsoon - Summer
# Post-Monsoon - Winter
SEASON_BY_MONTH = {
    12: "Winter", 1: "Winter", 2: "Winter",
    3: "Pre-monsoon", 4: "Pre-monsoon", 5: "Pre-monsoon", 6: "Pre-monsoon",
    7: "Monsoon", 8: "Monsoon", 9: "Monsoon",
    10: "Post-monsoon", 11: "Post-monsoon",
}
SEASON_ORDER = ["Winter", "Pre-monsoon", "Monsoon", "Post-monsoon"]
MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

COMPASS_16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
WIND_SPEED_BINS = [0, 5, 10, 20, 30, np.inf]
WIND_SPEED_LABELS = ["0–<5", "5–<10", "10–<20", "20–<30", "30+"]


# --------------------------------------------------------------------------
# Loading and structure
# --------------------------------------------------------------------------


def load_hourly(path: str | Path) -> pd.DataFrame:
    """Read an hourly Parquet file and use its ``time`` column as the index.
    
    Parameters
    ----------
    path : str or pathlib.Path
        Path to a Parquet file containing a ``time`` column.
    Returns
    -------
    pandas.DataFrame
        The file contents with ``time`` converted to a ``DatetimeIndex`` named
        ``time``. All other columns are preserved.
        
    Raises
    ------
    ValueError
        If the file contains no rows or has no ``time`` column.
        
    Notes
    -----
    The input order is preserved. The function does not sort timestamps, so
    ``check_structure`` can detect ordering problems.
    """
    df = pd.read_parquet(path)
    
    if df.empty:
        raise ValueError(f"No rows found in {path}")
    if "time" not in df.columns:
        raise ValueError("Parquet data has no 'time' column")
    
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("time")), name="time")
    return df


def check_structure(df: pd.DataFrame) -> pd.DataFrame:
    """
    Validate that a frame has a unique, increasing, complete hourly index.
    
    Parameters
    ----------
    df : pandas.DataFrame
        Frame whose index is expected to be a ``DatetimeIndex`` with one-hour
        spacing.
        
    Returns
    -------
    pandas.DataFrame
        One-column summary indexed by ``rows``, ``first``, ``last``,
        ``years_covered``, ``timezone``, ``duplicates``, and ``gaps``.
        
    Raises
    ------
    TypeError
        If the index is not a ``DatetimeIndex``.
    ValueError
        If timestamps are duplicated, out of order, or not exactly one hour
        apart.
    IndexError
        If the index is empty.
        
    Notes
    -----
    Naive timestamps are reported as local IST; timezone-aware indexes report
    their timezone. The input frame is not modified.
    """
    idx = df.index
    
    if not isinstance(idx, pd.DatetimeIndex):
        raise TypeError("Index must be a DatetimeIndex")
    if idx.has_duplicates:
        raise ValueError(f"{idx.duplicated().sum()} duplicate timestamps")
    if not idx.is_monotonic_increasing:
        raise ValueError("Index is not monotonic increasing")

    steps = idx.to_series().diff().iloc[1:]
    bad = steps[steps != pd.Timedelta(hours=1)]
    if not bad.empty:
        raise ValueError(f"{len(bad)} gaps; first: {bad.head(3).to_dict()}")
    
    expected = int((idx[-1] - idx[0]) / pd.Timedelta(hours=1)) + 1
    if expected != len(idx):
        raise ValueError(f"Expected {expected} rows, found {len(idx)}")

    return pd.DataFrame(
        {
            "rows": [len(idx)],
            "first": [idx[0]],
            "last": [idx[-1]],
            "years_covered": [round(len(idx) / 8766, 2)],
            "timezone": [str(idx.tz) if idx.tz else "naive (local IST)"],
            "duplicates": [0],
            "gaps": [0],
        }
    ).T.rename(columns={0: "value"})


def missing_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Count missing values and common sentinels in numeric columns.
    
    Parameters
    ----------
    df : pandas.DataFrame
        Frame containing data columns to inspect. Non-numeric columns are
        ignored.
        
    Returns
    -------
    pandas.DataFrame
        A row per numeric column with ``nan`` and ``sentinel`` counts. The
        recognized sentinels are ``-9999``, ``-999``, and ``9999``.
    """
    sentinels = [-9999, -999, 9999]
    numeric = df.select_dtypes("number")
    return pd.DataFrame(
        {
            "nan": numeric.isna().sum(),
            "sentinel": numeric.isin(sentinels).sum(),
        }
    )


# --------------------------------------------------------------------------
# Ranges and runs
# --------------------------------------------------------------------------

def range_violations( df: pd.DataFrame, ranges: Mapping[str, tuple[float | None, float | None]],) -> pd.DataFrame:
    """Count numeric values strictly outside configured review ranges.
    
    Parameters
    ----------
    df : pandas.DataFrame
        Data containing the variables to check.
    ranges : mapping of str to (float or None, float or None)
        Column names mapped to inclusive lower and upper review bounds. Use
        ``None`` for an unbounded side.
        
    Returns
    -------
    pandas.DataFrame
        One row per requested variable, indexed by variable name, with the
        configured range, counts below and above it, and observed minimum and
        maximum. Missing values are not counted as violations.
        
    Raises
    ------
    KeyError
        If a requested variable is not a column in ``df``.
    """
    rows = []
    for column, (lower, upper) in ranges.items():
        values = df[column]
        low = int((values < lower).sum()) if lower is not None else 0
        high = int((values > upper).sum()) if upper is not None else 0
        rows.append(
            {
                "variable": column,
                "review_range": f"{lower} to {upper}",
                "below": low,
                "above": high,
                "min": values.min(),
                "max": values.max(),
            }
        )
    return pd.DataFrame(rows).set_index("variable")


def constant_runs(series: pd.Series, min_hours: int = 24) -> pd.DataFrame:
    """Find consecutive runs of identical non-missing values.

    Parameters
    ----------
    series : pandas.Series
        Values to inspect, usually an hourly time series.
    min_hours : int, default=24
        Minimum number of consecutive rows required for a run to be returned.
        Despite the parameter name, duration is counted in rows; timestamps
        are not checked for hourly spacing.

    Returns
    -------
    pandas.DataFrame
        Matching runs with ``value``, ``start``, ``end``, and ``hours``
        columns, sorted from longest to shortest. An empty frame is returned
        when no run meets the threshold.

    Notes
    -----
    Missing values break runs and are never treated as repeated values.
    """
    values = series
    same = values.eq(values.shift()) & values.notna() & values.shift().notna()
    run_id = (~same).cumsum()
    
    runs = (
        pd.DataFrame(
            {"value": values.to_numpy(), "time": values.index,
            "run_id": run_id.to_numpy()}
        )
        .dropna(subset=["value"])
        .groupby("run_id")
        .agg(value=("value", "first"), start=("time", "first"),
            end=("time", "last"), hours=("value", "size"))
    )
    
    return (
        runs[runs["hours"] >= min_hours]
        .sort_values("hours", ascending=False)
        .reset_index(drop=True)
    )


# --------------------------------------------------------------------------
# Calendar and seasons
# --------------------------------------------------------------------------

def add_calendar(df: pd.DataFrame) -> pd.DataFrame:
    """Add local calendar and Delhi-season features to a time-indexed frame.
    
    Parameters
    ----------
    df : pandas.DataFrame
        Frame with a datetime-like index.

    Returns
    -------
    pandas.DataFrame
        A copy of ``df`` with ``month``, ``hour``, ``season``, and
        ``season_year`` columns. ``season`` is an ordered categorical using
        ``SEASON_ORDER``.

    Notes
    -----
    December is assigned to the following ``season_year`` so December,
    January, and February belong to the same winter. Existing columns with
    these feature names are replaced in the returned copy; ``df`` is unchanged.
    """
    out = df.copy()
    out["month"] = out.index.month
    out["hour"] = out.index.hour
    out["season"] = pd.Categorical(
        out["month"].map(SEASON_BY_MONTH), categories=SEASON_ORDER, ordered=True
    )
    out["season_year"] = out.index.year + (out["month"] == 12).astype(int)
    return out


def expected_hours_in_year(year: int) -> int:
    """Return the number of hourly observations in a calendar year.

    Parameters
    ----------
    year : int
        Gregorian calendar year.

    Returns
    -------
    int
        ``8760`` for a common year or ``8784`` for a leap year.
    """
    return (366 if pd.Timestamp(year=year, month=1, day=1).is_leap_year else 365) * 24


# --------------------------------------------------------------------------
# Wind
# --------------------------------------------------------------------------

def wind_components(speed: pd.Series, direction: pd.Series) -> pd.DataFrame:
    """Convert meteorological wind speed and direction to east/north components.

    Parameters
    ----------
    speed : pandas.Series
        Wind speed values. Units are preserved in the resulting components.
    direction : pandas.Series
        Meteorological direction in degrees, measured clockwise from north and
        indicating where the wind comes from. It should align with ``speed``.

    Returns
    -------
    pandas.DataFrame
        ``u`` (eastward) and ``v`` (northward) components, indexed like
        ``speed``. The calculation is ``u = -speed * sin(direction)`` and
        ``v = -speed * cos(direction)`` after converting degrees to radians.

    Notes
    -----
    Calm values (speed equal to zero) yield zero components regardless of
    direction. Missing or misaligned values follow pandas' normal alignment
    and missing-value behavior.
    """
    rad = np.deg2rad(direction)

    return pd.DataFrame(
        {"u": -speed * np.sin(rad), "v": -speed * np.cos(rad)},
        index=speed.index,
    )


def wind_rose_table( speed: pd.Series, direction: pd.Series, normalise: bool = True ) -> pd.DataFrame:
    """Tabulate wind observations by compass sector and speed bin.

    Parameters
    ----------
    speed : pandas.Series
        Wind speeds in km/h, matching the bins in ``WIND_SPEED_BINS``.
    direction : pandas.Series
        Meteorological direction in degrees. Values are wrapped modulo 360.
    normalise : bool, default=True
        If true, return percentages of retained observations; otherwise return
        integer counts.

    Returns
    -------
    pandas.DataFrame
        A 16-row compass-sector by 5-column speed-bin table. Missing pairs,
        zero-speed calm observations, and non-positive speeds are excluded.

    Notes
    -----
    The speed bins are left-closed: ``[0, 5)``, ``[5, 10)``, ``[10, 20)``,
    ``[20, 30)``, and ``[30, infinity)``. Direction 360 degrees wraps to north.
    """
    wind = pd.DataFrame({"s": speed, "d": direction}).dropna()
    wind = wind[wind["s"] > 0]
    
    sector = np.floor((wind["d"] % 360 + 11.25) / 22.5).astype(int) % 16
    sector = pd.Categorical.from_codes(sector, categories=COMPASS_16)
    speed_bin = pd.cut(wind["s"], bins=WIND_SPEED_BINS,
                    labels=WIND_SPEED_LABELS, right=False)

    table = (
        pd.crosstab(sector, speed_bin)
        .reindex(index=COMPASS_16, columns=WIND_SPEED_LABELS, fill_value=0)
    )
    return table / len(wind) * 100 if normalise else table


# --------------------------------------------------------------------------
# Persistence
# --------------------------------------------------------------------------

def deseasonalise(series: pd.Series) -> pd.Series:
    """Subtract the mean for each calendar-month and hour-of-day group.

    Parameters
    ----------
    series : pandas.Series
        Time-indexed values with a datetime-like index.

    Returns
    -------
    pandas.Series
        Residuals after subtracting each observation's month-by-hour mean.
        The original index and name are preserved.
    """
    key = [series.index.month, series.index.hour]
    return series - series.groupby(key).transform("mean")


def autocorrelation(series: pd.Series, lags: Sequence[int]) -> pd.Series:
    """Calculate Pearson autocorrelation for requested observation lags.

    Parameters
    ----------
    series : pandas.Series
        Ordered time-series values. For hourly data, lags are measured in
        hours; otherwise they count rows.
    lags : sequence of int
        Integer lag values to evaluate.

    Returns
    -------
    pandas.Series
        Autocorrelation values indexed by the requested lags. Values may be
        ``NaN`` when a lag cannot be calculated, such as for constant data.
    """
    return pd.Series({lag: series.autocorr(lag=lag) for lag in lags})


# --------------------------------------------------------------------------
# Stability / level shifts
# --------------------------------------------------------------------------

def daily_anomaly(series: pd.Series, baseline_end: str) -> pd.Series:
    """Compute daily-mean anomalies against a baseline day-of-year climatology.

    Parameters
    ----------
    series : pandas.Series
        Time-indexed observations to resample to daily means.
    baseline_end : str
        Inclusive end date for fitting the climatology. Later observations do
        not contribute to the baseline.

    Returns
    -------
    pandas.Series
        Daily means minus the corresponding smoothed baseline climatology,
        indexed by day. Days whose day-of-year is absent from the baseline
        produce ``NaN`` anomalies.

    Notes
    -----
    The climatology groups baseline daily means by day of year and smooths
    those means with a centered 15-day rolling window.
    """
    daily = series.resample("D").mean()
    base = daily.loc[:baseline_end]
    clim = (
        base.groupby(base.index.day_of_year).mean()
        .rolling(15, center=True, min_periods=1).mean()
    )
    return daily - clim.reindex(daily.index.day_of_year).to_numpy()


def find_level_shift(
    series: pd.Series,
    start: str,
    end: str,
    min_segment: int = 20,
) -> tuple[pd.Timestamp, float, float]:
    """
    Find the single least-squares change point in the mean within a time window.

    Parameters
    ----------
    series : pandas.Series
        Time-indexed observations. Missing values in the selected window are
        dropped before fitting.
    start : str
        Inclusive start of the search window.
    end : str
        Inclusive end of the search window.
    min_segment : int, default=20
        Minimum segment size used to constrain candidate split positions.

    Returns
    -------
    tuple of (pandas.Timestamp, float, float)
        Timestamp of the first observation after the split, mean before the
        split, and mean after the split.

    Notes
    -----
    This is a descriptive single-change-point fit, not a significance test.
    It selects the candidate split with minimum combined within-segment
    squared error.
    """
    window = series.loc[start:end].dropna()
    values = window.to_numpy()
    best_sse, best_k = np.inf, None
    
    for k in range(min_segment, len(values) - min_segment):
        sse = (((values[:k] - values[:k].mean()) ** 2).sum()
               + ((values[k:] - values[k:].mean()) ** 2).sum())
        if sse < best_sse:
            best_sse, best_k = sse, k
            
    return window.index[best_k], values[:best_k].mean(), values[best_k:].mean()


# --------------------------------------------------------------------------
# Plot helper
# --------------------------------------------------------------------------

def plot_wind_rose(ax, table: pd.DataFrame, title: str = "") -> None:
    """Draw a stacked wind-rose chart on a polar Matplotlib axis.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        Polar axes, typically created with
        ``fig.add_subplot(..., projection="polar")``.
    table : pandas.DataFrame
        Sector-by-speed-bin values, typically produced by
        :func:`wind_rose_table`. The index should use ``COMPASS_16`` and the
        columns should be speed-bin labels.
    title : str, default=""
        Title to display above the chart.

    Returns
    -------
    None
        Adds bars and labels to ``ax`` in place.
    """
    import matplotlib.pyplot as plt
    
    angles = np.deg2rad(np.arange(16) * 22.5)
    width = np.deg2rad(22.5) * 0.9
    bottom = np.zeros(16)
    colors = plt.cm.viridis(np.linspace(0.15, 0.95, table.shape[1]))

    for color, label in zip(colors, table.columns):
        values = table[label].to_numpy()
        ax.bar(angles, values, width=width, bottom=bottom,
            color=color, label=f"{label} km/h", edgecolor="white", linewidth=0.3)
        bottom += values

    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    ax.set_xticks(angles)
    ax.set_xticklabels(COMPASS_16, fontsize=8)
    ax.set_title(title, pad=14)


# --------------------------------------------------------------------------
# Shared-source audit helpers (OpenAQ + XKDR)
# --------------------------------------------------------------------------

def duplicate_summary(df: pd.DataFrame, subset: Sequence[str]) -> pd.DataFrame:
    """Summarise duplicate observation keys without removing source rows.

    Parameters
    ----------
    df : pandas.DataFrame
        Canonical observations from either provider.
    subset : sequence of str
        Key columns, for example sensor_id, timestamp and parameter.

    Returns
    -------
    pandas.DataFrame
        One-row summary with row_count, unique_key_count,
        duplicate_row_count and duplicate_row_pct. Duplicate rows follow
        pandas duplicated(keep="first") semantics.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    missing = [c for c in subset if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    if not subset:
        raise ValueError("subset must contain at least one key column")
    dup = int(df.duplicated(subset=list(subset), keep="first").sum())
    total = len(df)
    return pd.DataFrame([{
        "row_count": total, "unique_key_count": total - dup,
        "duplicate_row_count": dup,
        "duplicate_row_pct": dup / total * 100 if total else 0.0,
    }])


def timestamp_diagnostics(df: pd.DataFrame, timestamp_col: str = "timestamp") -> pd.DataFrame:
    """Inspect timestamp validity, ordering, timezone representation and offsets.

    Parameters
    ----------
    df : pandas.DataFrame
        Canonical observations from either provider.
    timestamp_col : str, default="timestamp"
        Column containing source observation timestamps.

    Returns
    -------
    pandas.DataFrame
        One-row diagnostic table with valid/invalid counts, first/last
        timestamps, monotonic ordering, timezone representation and observed
        minute-of-hour values. Original values are not modified.

    Notes
    -----
    Does not infer whether naive timestamps mean UTC or IST. That meaning
    must be established from provider metadata/documentation.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    if timestamp_col not in df.columns:
        raise ValueError(f"Missing required column: {timestamp_col}")
    parsed = pd.to_datetime(df[timestamp_col], errors="coerce", format="mixed")
    valid = parsed.dropna()
    if len(valid):
        timezone = str(valid.dt.tz) if valid.dt.tz is not None else "naive"
        first, last = valid.min(), valid.max()
        minutes = ",".join(map(str, sorted(set(valid.dt.minute))))
        monotonic = bool(valid.is_monotonic_increasing)
    else:
        timezone, first, last, minutes, monotonic = None, pd.NaT, pd.NaT, "", True
    return pd.DataFrame([{
        "row_count": len(df), "valid_timestamp_count": len(valid),
        "invalid_timestamp_count": int(parsed.isna().sum()),
        "first_timestamp": first, "last_timestamp": last,
        "is_monotonic_increasing": monotonic, "timezone": timezone,
        "minute_of_hour": minutes,
    }])


def measurement_diagnostics(df: pd.DataFrame, value_columns: Sequence[str]) -> pd.DataFrame:
    """Audit numeric validity and distribution of pollutant measurements.

    Parameters
    ----------
    df : pandas.DataFrame
        Canonical observations from either provider.
    value_columns : sequence of str
        Measurement columns, normally pm25 and pm10.

    Returns
    -------
    pandas.DataFrame
        One row per measurement with null, non-numeric, non-finite and
        negative counts; valid numeric count; minimum, quartiles, median,
        mean and maximum. The input is never modified.

    Notes
    -----
    Negative values are flagged for review, not automatically declared
    invalid. Measurement limits depend on pollutant and unit.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    missing = [c for c in value_columns if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    rows = []
    for col in value_columns:
        original = df[col]
        numeric = pd.to_numeric(original, errors="coerce")
        nonnumeric = int((original.notna() & numeric.isna()).sum())
        nonnull = numeric.dropna()
        finite_mask = np.isfinite(nonnull.to_numpy(dtype=float))
        values = nonnull[finite_mask]
        rows.append({
            "column": col, "row_count": len(df),
            "null_count": int(original.isna().sum()),
            "non_numeric_count": nonnumeric,
            "non_finite_count": int((~finite_mask).sum()),
            "negative_count": int((values < 0).sum()),
            "valid_numeric_count": len(values),
            "min": values.min() if len(values) else np.nan,
            "q25": values.quantile(.25) if len(values) else np.nan,
            "median": values.median() if len(values) else np.nan,
            "mean": values.mean() if len(values) else np.nan,
            "q75": values.quantile(.75) if len(values) else np.nan,
            "max": values.max() if len(values) else np.nan,
        })
    return pd.DataFrame(rows)


def gap_runs(timestamps, expected_interval: str | pd.Timedelta = "1h") -> pd.Series:
    """Count missing expected intervals between consecutive unique timestamps.

    Parameters
    ----------
    timestamps : iterable of datetime-like
        Observation timestamps; invalid and duplicate values are ignored.
    expected_interval : str or pandas.Timedelta, default="1h"
        Expected sampling cadence.

    Returns
    -------
    pandas.Series
        Missing interval counts indexed by the timestamp at the end of each
        gap. Gaps with no missing expected intervals are omitted.

    Raises
    ------
    ValueError
        If expected_interval is zero or negative.
    """
    interval = pd.Timedelta(expected_interval)
    if interval <= pd.Timedelta(0):
        raise ValueError("expected_interval must be positive")
    idx = pd.DatetimeIndex(pd.to_datetime(list(timestamps), errors="coerce", format="mixed"))
    idx = idx[~idx.isna()].sort_values().drop_duplicates()
    if len(idx) < 2:
        return pd.Series(dtype="int64", name="missing_intervals")
    steps = idx.to_series().diff().dropna()
    missing = (steps / interval - 1).round().astype("int64")
    result = missing[missing > 0]
    result.name = "missing_intervals"
    return result


def gap_summary(timestamps, expected_interval: str | pd.Timedelta = "1h") -> pd.DataFrame:
    """Summarise gap count, total missing intervals and longest gap.

    Parameters
    ----------
    timestamps : iterable of datetime-like
        Observation timestamps.
    expected_interval : str or pandas.Timedelta, default="1h"
        Expected sampling cadence.

    Returns
    -------
    pandas.DataFrame
        One-row summary with gap_count, total_missing_intervals,
        longest_gap_intervals and counts of gaps exceeding 24 and 168 intervals.
    """
    gaps = gap_runs(timestamps, expected_interval)
    return pd.DataFrame([{
        "gap_count": len(gaps),
        "total_missing_intervals": int(gaps.sum()) if len(gaps) else 0,
        "longest_gap_intervals": int(gaps.max()) if len(gaps) else 0,
        "gaps_over_24_intervals": int((gaps > 24).sum()),
        "gaps_over_168_intervals": int((gaps > 168).sum()),
    }])


def _filter_to_cutoff(timestamps: pd.Series, cutoff):
    """Apply an inclusive cutoff; date-only strings include the complete date."""
    if cutoff is None:
        return timestamps, None
    cut = pd.Timestamp(cutoff)
    if isinstance(cutoff, str) and len(cutoff.strip()) <= 10:
        cut += pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    tz = getattr(timestamps.dt, "tz", None)
    if tz is not None and cut.tzinfo is None:
        cut = cut.tz_localize(tz)
    elif tz is None and cut.tzinfo is not None:
        cut = cut.tz_localize(None)
    return timestamps[timestamps <= cut], cut


def coverage_by_year(
    df: pd.DataFrame,
    timestamp_col: str = "timestamp",
    group_cols: Sequence[str] = (),
    cutoff: str | pd.Timestamp | None = None,
    expected_interval: str | pd.Timedelta = "1h",
) -> pd.DataFrame:
    """Calculate calendar-year and active-span coverage per optional grouping.

    Parameters
    ----------
    df : pandas.DataFrame
        Canonical observations from either provider.
    timestamp_col : str, default="timestamp"
        Timestamp column with consistently interpreted timezone semantics.
    group_cols : sequence of str, default=()
        Optional dimensions such as parameter and sensor_id.
    cutoff : str or pandas.Timestamp, optional
        Inclusive audit cutoff; date-only strings include the entire date.
    expected_interval : str or pandas.Timedelta, default="1h"
        Expected observation cadence.

    Returns
    -------
    pandas.DataFrame
        One row per group/year with unique count, first/last timestamps,
        calendar coverage, active-span coverage, longest internal gap and
        number of gaps longer than 24 expected intervals.

    Notes
    -----
    Coverage is descriptive and does not prove a provider was obligated to
    report every interval. No rows are inserted and no values are imputed.
    """
    required = [timestamp_col, *group_cols]
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    interval = pd.Timedelta(expected_interval)
    if interval <= pd.Timedelta(0):
        raise ValueError("expected_interval must be positive")

    work = df[required].copy()
    work["_audit_timestamp"] = pd.to_datetime(
        work[timestamp_col], errors="coerce", format="mixed"
    )
    work = work.dropna(subset=["_audit_timestamp"])
    filtered, cut = _filter_to_cutoff(work["_audit_timestamp"], cutoff)
    work = work.loc[filtered.index].copy()
    work["_audit_timestamp"] = filtered

    columns = [
        *group_cols, "year", "observation_count", "first_timestamp",
        "last_timestamp", "calendar_hours", "coverage_pct",
        "active_span_hours", "active_span_coverage_pct",
        "longest_gap_hours", "gaps_over_24h",
    ]
    if work.empty:
        return pd.DataFrame(columns=columns)

    grouped = work.groupby(list(group_cols), dropna=False, sort=True) if group_cols else [((), work)]
    rows = []
    for keys, group in grouped:
        if not isinstance(keys, tuple):
            keys = (keys,)
        times = pd.DatetimeIndex(group["_audit_timestamp"].drop_duplicates().sort_values())
        for year in sorted(set(times.year)):
            yt = times[times.year == year]
            start = pd.Timestamp(year=int(year), month=1, day=1)
            end = pd.Timestamp(year=int(year), month=12, day=31, hour=23)
            if yt.tz is not None:
                start, end = start.tz_localize(yt.tz), end.tz_localize(yt.tz)
            if cut is not None and cut < end:
                end = cut.floor("h")
            calendar_hours = int((end - start) / interval) + 1
            active_hours = int((yt.max() - yt.min()) / interval) + 1
            gaps = gap_runs(yt, interval)
            row = dict(zip(group_cols, keys))
            row.update({
                "year": int(year), "observation_count": len(yt),
                "first_timestamp": yt.min(), "last_timestamp": yt.max(),
                "calendar_hours": calendar_hours,
                "coverage_pct": len(yt) / calendar_hours * 100 if calendar_hours > 0 else np.nan,
                "active_span_hours": active_hours,
                "active_span_coverage_pct": len(yt) / active_hours * 100 if active_hours > 0 else np.nan,
                "longest_gap_hours": int(gaps.max()) if len(gaps) else 0,
                "gaps_over_24h": int((gaps > 24).sum()),
            })
            rows.append(row)
    return pd.DataFrame(rows, columns=columns)


def coverage_by_month(
    df: pd.DataFrame,
    timestamp_col: str = "timestamp",
    group_cols: Sequence[str] = (),
    cutoff: str | pd.Timestamp | None = None,
    expected_interval: str | pd.Timedelta = "1h",
) -> pd.DataFrame:
    """Calculate calendar-month observation coverage per optional grouping.

    Parameters
    ----------
    df : pandas.DataFrame
        Canonical observations from either provider.
    timestamp_col : str, default="timestamp"
        Timestamp column with consistently interpreted timezone semantics.
    group_cols : sequence of str, default=()
        Optional dimensions such as parameter and sensor_id.
    cutoff : str or pandas.Timestamp, optional
        Inclusive audit cutoff; date-only strings include the entire date.
    expected_interval : str or pandas.Timedelta, default="1h"
        Expected observation cadence.

    Returns
    -------
    pandas.DataFrame
        One row per group/year/month with unique observation count,
        expected calendar intervals and coverage percentage.
    """
    required = [timestamp_col, *group_cols]
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    interval = pd.Timedelta(expected_interval)
    if interval <= pd.Timedelta(0):
        raise ValueError("expected_interval must be positive")

    work = df[required].copy()
    work["_audit_timestamp"] = pd.to_datetime(
        work[timestamp_col], errors="coerce", format="mixed"
    )
    work = work.dropna(subset=["_audit_timestamp"])
    filtered, cut = _filter_to_cutoff(work["_audit_timestamp"], cutoff)
    work = work.loc[filtered.index].copy()
    work["_audit_timestamp"] = filtered

    columns = [*group_cols, "year", "month", "observation_count", "expected_hours", "coverage_pct"]
    if work.empty:
        return pd.DataFrame(columns=columns)

    work["_year"] = work["_audit_timestamp"].dt.year
    work["_month"] = work["_audit_timestamp"].dt.month
    rows = []
    grouping = [*group_cols, "_year", "_month"]
    for keys, group in work.groupby(grouping, dropna=False, sort=True):
        if not isinstance(keys, tuple):
            keys = (keys,)
        group_values = keys[:len(group_cols)]
        year, month = keys[len(group_cols):]
        start = pd.Timestamp(int(year), int(month), 1)
        end = start + pd.offsets.MonthBegin(1) - interval
        tz = getattr(group["_audit_timestamp"].dt, "tz", None)
        if tz is not None:
            start, end = start.tz_localize(tz), end.tz_localize(tz)
        if cut is not None and cut < end:
            end = cut.floor("h")
        expected = int((end - start) / interval) + 1
        count = int(group["_audit_timestamp"].nunique())
        row = dict(zip(group_cols, group_values))
        row.update({
            "year": int(year), "month": int(month), "observation_count": count,
            "expected_hours": expected,
            "coverage_pct": count / expected * 100 if expected > 0 else np.nan,
        })
        rows.append(row)
    return pd.DataFrame(rows, columns=columns)



# --------------------------------------------------------------------------
# Provider-specific source audit (OpenAQ + XKDR)
# --------------------------------------------------------------------------
#
# The general-purpose environmental diagnostics above remain unchanged.
# The functions below add the source-specific workflow used to compare the
# OpenAQ and XKDR historical PM2.5/PM10 datasets.
#
# OpenAQ
# ------
# ``timestamp_utc`` is interpreted as the measurement-period start in UTC
# and converted to a naive Asia/Kolkata timestamp for comparison.
#
# XKDR
# ----
# ``collected_at`` is retained as the published local timestamp. Its
# start/end-label meaning is evaluated empirically by ``lag_scan`` rather
# than assumed. ``xkdr_clock_mismatches`` checks its consistency against
# ``collected_at_utc``.
#
# Both providers are standardised to the same long-form schema:
# source, pollutant, value, unit, sensor, ts_ist, source_file.
#
# Raw Parquet files are read only; these helpers do not modify source files.
# --------------------------------------------------------------------------

TZ = "Asia/Kolkata"
POLLUTANTS = ("pm25", "pm10")
_ALIASES = {"pm25": "pm25", "pm2.5": "pm25", "pm10": "pm10"}
COLUMNS = ["source", "pollutant", "value", "unit", "sensor", "ts_ist", "source_file"]


def _finish(frame: pd.DataFrame) -> pd.DataFrame:
    name = frame["pollutant"].astype(str).str.strip().str.lower()
    frame["pollutant"] = name.map(_ALIASES)
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["pollutant", "ts_ist"])
    return frame[COLUMNS].sort_values(["pollutant", "ts_ist"]).reset_index(drop=True)


def standardise_openaq(raw: pd.DataFrame, source_file: str = "") -> pd.DataFrame:
    ts = pd.to_datetime(raw["timestamp_utc"], utc=True, errors="coerce")
    return _finish(pd.DataFrame({
        "source": "OpenAQ",
        "pollutant": raw["parameter"],
        "value": raw["value"],
        "unit": raw["unit"],
        "sensor": raw["sensor_id"].astype(str),
        "ts_ist": ts.dt.tz_convert(TZ).dt.tz_localize(None),
        "source_file": source_file,
    }))


def standardise_xkdr(raw: pd.DataFrame, source_file: str = "") -> pd.DataFrame:
    return _finish(pd.DataFrame({
        "source": "XKDR",
        "pollutant": raw["parameter_name"],
        "value": raw["value"],
        "unit": raw["unit"],
        "sensor": raw["station_id"].astype(str),
        "ts_ist": pd.to_datetime(raw["collected_at"], errors="coerce"),
        "source_file": source_file,
    }))


def load_source(root: Path, standardise) -> pd.DataFrame:
    """Read every ``hourly_*.parquet`` below ``root``."""
    files = sorted(Path(root).rglob("hourly_*.parquet"))
    if not files:
        raise FileNotFoundError(f"No hourly_*.parquet files under {root}")
    frames = [standardise(pd.read_parquet(p), str(p.relative_to(root))) for p in files]
    return pd.concat(frames, ignore_index=True)


def xkdr_clock_mismatches(raw: pd.DataFrame) -> int:
    """Rows where ``collected_at_utc`` is not ``collected_at`` read as IST."""
    local = pd.to_datetime(raw["collected_at"], errors="coerce")
    expected = local.dt.tz_localize(TZ).dt.tz_convert("UTC")
    stored = pd.to_datetime(raw["collected_at_utc"], utc=True, errors="coerce")
    return int((expected != stored).sum())


# ---------------------------------------------------------------- integrity
def duplicate_report(data: pd.DataFrame) -> pd.DataFrame:
    """Duplicates per pollutant (PM2.5 and PM10 sharing a stamp is not one)."""
    rows = []
    for (source, pollutant), g in data.groupby(["source", "pollutant"]):
        per_stamp = g.groupby("ts_ist")["value"].agg(["size", "nunique"])
        per_hour = g.groupby(g["ts_ist"].dt.floor("h")).size()
        rows.append({
            "source": source, "pollutant": pollutant, "rows": len(g),
            "unique_stamps": len(per_stamp),
            "duplicate_stamp_rows": int(len(g) - len(per_stamp)),
            "stamps_with_conflicting_values": int((per_stamp["nunique"] > 1).sum()),
            "unique_hours": len(per_hour),
            "hours_with_2plus_rows": int((per_hour > 1).sum()),
        })
    return pd.DataFrame(rows)


def sensor_summary(data: pd.DataFrame) -> pd.DataFrame:
    """Which sensor wrote what, when, and on which minute of the IST clock."""
    work = data.assign(minute_ist=data["ts_ist"].dt.minute)
    return (work.groupby(["source", "pollutant", "sensor", "minute_ist"])["ts_ist"]
            .agg(rows="size", first="min", last="max").reset_index())


def longest_flat_run(values: pd.Series) -> int:
    """Longest run of identical consecutive values."""
    if values.empty:
        return 0
    run_id = values.ne(values.shift()).cumsum()
    return int(run_id.value_counts().max())


def value_checks(data: pd.DataFrame, ceiling: float = 985.0) -> pd.DataFrame:
    rows = []
    for (source, pollutant), g in data.groupby(["source", "pollutant"]):
        v = g.sort_values("ts_ist")["value"]
        rows.append({
            "source": source, "pollutant": pollutant,
            "unit": ", ".join(sorted(g["unit"].dropna().astype(str).unique())),
            "rows": len(g), "nulls": int(v.isna().sum()),
            "negative": int((v < 0).sum()), "zero": int((v == 0).sum()),
            f"at_or_above_{int(ceiling)}": int((v >= ceiling).sum()),
            "min": v.min(), "median": v.median(), "p01": v.quantile(0.01),"p99": v.quantile(0.99),"max": v.max(),
            "longest_flat_run_rows": longest_flat_run(v.dropna()),
        })
    return pd.DataFrame(rows)


def pm_order_violations(hourly: pd.DataFrame) -> pd.DataFrame:
    """Hours where PM2.5 exceeds PM10, which is physically suspicious."""
    wide = hourly.pivot_table(index=["source", "hour"], columns="pollutant", values="value")
    wide = wide.dropna(subset=[p for p in POLLUTANTS if p in wide])
    bad = (wide["pm25"] > wide["pm10"]).groupby("source")
    return pd.DataFrame({"paired_hours": bad.size(), "pm25_gt_pm10": bad.sum()}).assign(
        share_pct=lambda t: 100 * t["pm25_gt_pm10"] / t["paired_hours"]).reset_index()


# ----------------------------------------------------------------- coverage
def to_hourly(data: pd.DataFrame) -> pd.DataFrame:
    """One value per source, pollutant and IST clock hour (mean of valid rows).

    Used for coverage and profiles only; negative values are left out.
    """
    work = data[data["value"].notna() & (data["value"] >= 0)]
    work = work.assign(hour=work["ts_ist"].dt.floor("h"))
    return (work.groupby(["source", "pollutant", "hour"])["value"]
            .agg(value="mean", n_rows="size").reset_index())


def coverage(hourly: pd.DataFrame, start, end, freq: str = "Y") -> pd.DataFrame:
    """Observed vs calendar hours per year (``freq='Y'``) or month (``'M'``).

    Every source and pollutant gets the same window, so a year with no data
    appears as 0 % instead of disappearing from the table.
    """
    grid = pd.date_range(start, end, freq="h")
    expected = pd.Series(1, index=grid).groupby(grid.to_period(freq)).size()
    rows = []
    for (source, pollutant), g in hourly.groupby(["source", "pollutant"]):
        seen = pd.DatetimeIndex(g["hour"]).intersection(grid)
        observed = pd.Series(1, index=seen).groupby(seen.to_period(freq)).size()
        for period, n_expected in expected.items():
            n = int(observed.get(period, 0))
            rows.append({"source": source, "pollutant": pollutant, "period": str(period),
                        "observed_hours": n, "expected_hours": int(n_expected),
                         "coverage_pct": 100 * n / n_expected})
    return pd.DataFrame(rows)


def source_gap_runs(hours, start, end) -> pd.DataFrame:
    """Contiguous runs of missing hours between ``start`` and ``end``."""
    grid = pd.date_range(start, end, freq="h")
    missing = grid.difference(pd.DatetimeIndex(hours))
    if missing.empty:
        return pd.DataFrame(columns=["gap_start", "gap_end", "hours"])
    stamps = pd.Series(missing)
    run_id = stamps.diff().ne(pd.Timedelta(hours=1)).cumsum()
    out = stamps.groupby(run_id).agg(["min", "max", "size"]).reset_index(drop=True)
    out.columns = ["gap_start", "gap_end", "hours"]
    return out


# --------------------------------------------------------------- comparison
def pair(openaq: pd.DataFrame, xkdr: pd.DataFrame, pollutant: str,
        shift_hours: float = 0.0) -> pd.DataFrame:
    """Exact-stamp match after adding ``shift_hours`` to the XKDR stamp.

    Rows sharing a stamp within one source are averaged first. Returns columns
    ``openaq``, ``xkdr``, ``sensor`` indexed by the OpenAQ period start.
    """
    a = openaq[(openaq["pollutant"] == pollutant) & (openaq["value"] >= 0)]
    b = xkdr[(xkdr["pollutant"] == pollutant) & (xkdr["value"] >= 0)]
    left = a.groupby("ts_ist").agg(openaq=("value", "mean"), sensor=("sensor", "first"))
    right = b.groupby("ts_ist")["value"].mean().rename("xkdr")
    right.index = right.index + pd.Timedelta(hours=shift_hours)
    return left.join(right, how="inner")


def agreement(pairs: pd.DataFrame) -> dict:
    """Difference statistics; ``bias`` is XKDR minus OpenAQ."""
    if pairs.empty:
        return {"n": 0}
    a, b = pairs["openaq"], pairs["xkdr"]
    diff = b - a
    absolute = diff.abs()
    close = absolute <= np.maximum(2.0, 0.05 * a.abs())
    varies = len(pairs) > 2 and a.nunique() > 1 and b.nunique() > 1
    return {
        "n": len(pairs),
        "mae": absolute.mean(),
        "median_abs_diff": absolute.median(),
        "p95_abs_diff": absolute.quantile(0.95),
        "bias": diff.mean(),
        "pearson": a.corr(b) if varies else np.nan,
        "spearman": a.rank().corr(b.rank()) if varies else np.nan,
        "within_1ug_pct": 100 * (absolute <= 1).mean(),
        "close_pct": 100 * close.mean(),
    }


def lag_scan(openaq: pd.DataFrame, xkdr: pd.DataFrame, pollutant: str,
            shifts=None, group_by_sensor: bool = True) -> pd.DataFrame:
    """Agreement for each candidate clock shift, separately per OpenAQ sensor."""
    shifts = np.arange(-6, 6.5, 0.5) if shifts is None else shifts
    rows = []
    for shift in shifts:
        pairs = pair(openaq, xkdr, pollutant, float(shift))
        if pairs.empty:
            continue
        groups = pairs.groupby("sensor") if group_by_sensor else [("all", pairs)]
        for sensor, g in groups:
            rows.append({"pollutant": pollutant, "sensor": sensor,
                         "shift_hours": float(shift), **agreement(g)})
    return pd.DataFrame(rows)


def best_shifts(scan: pd.DataFrame, min_pairs: int = 500) -> pd.DataFrame:
    """Lowest-MAE shift per pollutant and sensor, ignoring thin overlaps."""
    usable = scan[scan["n"] >= min_pairs]
    if usable.empty:
        return scan.iloc[0:0]
    index = usable.groupby(["pollutant", "sensor"])["mae"].idxmin()
    return usable.loc[index].reset_index(drop=True)


# ------------------------------------------------------------------ verdict
THRESHOLDS = {
    "min_pairs": 500,
    "pearson_min": 0.98,
    "median_abs_diff_max": 2.0,
    "abs_bias_max": 2.0,
    "close_pct_min": 80.0,
    "year_coverage_min_pct": 75.0,
}


def equivalence_checks(best: pd.DataFrame, limits: dict = THRESHOLDS) -> pd.DataFrame:
    """Pass/fail for each pollutant and sensor at its best shift."""
    out = best.copy()
    if out.empty:
        return out.assign(equivalent=pd.Series(dtype=bool))
    out["equivalent"] = (
        (out["n"] >= limits["min_pairs"])
        & (out["pearson"] >= limits["pearson_min"])
        & (out["median_abs_diff"] <= limits["median_abs_diff_max"])
        & (out["bias"].abs() <= limits["abs_bias_max"])
        & (out["close_pct"] >= limits["close_pct_min"])
    )
    return out


def years_passing(yearly: pd.DataFrame, source: str, pollutant: str, years,
                limits: dict = THRESHOLDS) -> int:
    t = yearly[(yearly["source"] == source) & (yearly["pollutant"] == pollutant)
            & yearly["period"].isin([str(y) for y in years])]
    return int((t["coverage_pct"] >= limits["year_coverage_min_pct"]).sum())


def decide(yearly: pd.DataFrame, checks: pd.DataFrame, years,
        recent_sensors: dict, pollutant: str = "pm25") -> dict:
    """Pick the training source from coverage, then judge the live-feed pairing.

    ``recent_sensors`` maps pollutant to the OpenAQ sensor that is live now.
    Status is 'equivalent', 'not_equivalent' or 'undetermined'.
    """
    passing = {s: years_passing(yearly, s, pollutant, years) for s in ("OpenAQ", "XKDR")}
    training = max(passing, key=passing.get)
    if passing["OpenAQ"] == passing["XKDR"]:
        training = "OpenAQ"  # tie: keep the source that matches the live feed

    live = checks[(checks["pollutant"] == pollutant)
                & (checks["sensor"] == recent_sensors.get(pollutant))] if len(checks) else checks
    if len(live) == 0:
        status = "undetermined"
    else:
        status = "equivalent" if bool(live["equivalent"].all()) else "not_equivalent"

    if passing[training] == 0:
        action = "Neither source passes the yearly coverage gate. Do not start modelling."
    elif training == "OpenAQ":
        action = "Train and serve on OpenAQ."
    elif status == "equivalent":
        action = ("Train on XKDR history and serve from OpenAQ's live sensor, "
                "applying the measured clock shift. Do not mix rows inside one series.")
    elif status == "not_equivalent":
        action = ("Train on XKDR. Do not feed OpenAQ into that model until the differences "
                "are explained; evaluate an OpenAQ-served backtest first.")
    else:
        action = ("Train on XKDR provisionally. The overlap is too small to approve OpenAQ "
                "as the live feed.")
    return {"training_source": training, "years_passing": passing,
            "years_assessed": len(list(years)), "live_feed_status": status, "action": action}
