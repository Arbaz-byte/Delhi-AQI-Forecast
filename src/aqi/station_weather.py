"""Helpers for auditing the XKDR station weather and comparing it with Open-Meteo.

Used by notebooks/05_station_weather_audit.ipynb. Every function returns new
objects and never modifies its input. Station values are kept in their source
units; conversions are done only in ``to_comparison_units``.

Time convention: naive IST, stamped at the START of the hour (XKDR /v1/meta).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

PARAMETERS = ["AT", "RH", "WS", "WD", "SR", "BP", "RF"]
MS_TO_KMH = 3.6
PARAMETER_LABELS = {
    "AT": "Temperature (AT)", "RH": "Humidity (RH)", "WS": "Wind speed (WS)", "WD": "Wind direction (WD)",
    "SR": "Solar radiation (SR)", "BP": "Pressure (BP)", "RF": "Rainfall (RF)",
}
STATION_LON = 77.181665          # site_1420 (XKDR station list)
STD_MERIDIAN = 82.5              # India Standard Time
# Codes that cannot be real readings for any of the seven parameters. 99 and 999 are left out on
# purpose: they are ordinary values for humidity, direction, radiation and pressure.
SENTINELS = (-99999, -9999, -999, -99, 9999, 99999)

SEASONS = {12: "Winter (Dec-Feb)", 1: "Winter (Dec-Feb)", 2: "Winter (Dec-Feb)",
           3: "Pre-monsoon (Mar-Jun)", 4: "Pre-monsoon (Mar-Jun)", 5: "Pre-monsoon (Mar-Jun)",
           6: "Pre-monsoon (Mar-Jun)", 7: "Monsoon (Jul-Sep)", 8: "Monsoon (Jul-Sep)",
           9: "Monsoon (Jul-Sep)", 10: "Post-monsoon (Oct-Nov)", 11: "Post-monsoon (Oct-Nov)"}
SEASON_ORDER = ["Winter (Dec-Feb)", "Pre-monsoon (Mar-Jun)", "Monsoon (Jul-Sep)", "Post-monsoon (Oct-Nov)"]

# Where each clock hypothesis puts the centre of the solar-radiation curve, in minutes
# after the theoretical solar noon, for values stamped at the start of the hour.
CLOCK_HYPOTHESES = {
    "IST, stamped at start of hour (documented)": 0,
    "IST, stamped at end of hour": 60,
    "UTC labelled as IST, start of hour": -330,
    "UTC labelled as IST, end of hour": -270,
}


def named(table: pd.DataFrame) -> pd.DataFrame:
    """Copy of ``table`` with parameter codes (AT, BP, ...) replaced by readable names in the columns,
    the index and any ``parameter`` column. Anything that is not a code is left alone."""
    out = table.copy()
    out.columns = out.columns.map(lambda c: PARAMETER_LABELS.get(c, c))
    out.index = out.index.map(lambda c: PARAMETER_LABELS.get(c, c))
    if "parameter" in out.columns:
        out["parameter"] = out["parameter"].map(lambda c: PARAMETER_LABELS.get(c, c))
    return out


def season_of(index: pd.DatetimeIndex) -> pd.Series:
    return pd.Series(index.month, index=index).map(SEASONS)


# --------------------------------------------------------------------------- loading
def load_station_weather(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read every yearly Parquet file plus the fetch manifest from the raw folder."""
    root = Path(root)
    files = sorted(root.glob("*/hourly_weather_*.parquet"))
    if not files:
        raise FileNotFoundError(f"No hourly_weather_<year>.parquet files under {root}")
    long = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    manifest_path = root / "fetch_manifest.csv"
    manifest = pd.read_csv(manifest_path) if manifest_path.exists() else pd.DataFrame()
    return long, manifest


def check_against_manifest(long: pd.DataFrame, manifest: pd.DataFrame) -> pd.DataFrame:
    """Rows found in the files per year against the rows the fetch manifest recorded."""
    found = long.groupby(long["collected_at"].dt.year).size().rename("rows_in_files")
    table = manifest.set_index("year")[["status", "rows", "units_consistent"]].rename(columns={"rows": "rows_in_manifest"})
    table = table.join(found, how="outer")
    table["rows_match"] = table["rows_in_files"] == table["rows_in_manifest"]
    return table.reset_index().rename(columns={"index": "year"})


def to_wide(long: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Pivot to one row per hour and one column per parameter on a complete hourly grid.

    Identical duplicate rows are collapsed and counted; duplicates whose values
    disagree raise an error, because choosing one would silently change the data.
    """
    key = ["parameter_name", "collected_at"]
    dup = long[long.duplicated(key, keep=False)]
    conflicts = 0
    if len(dup):
        conflicts = int((dup.groupby(key)["value"].nunique(dropna=False) > 1).sum())
        if conflicts:
            raise ValueError(f"{conflicts} timestamps have duplicate rows with conflicting values.")
    wide = long.drop_duplicates(key).pivot(index="collected_at", columns="parameter_name", values="value").sort_index()
    wide = wide.reindex(pd.date_range(wide.index.min(), wide.index.max(), freq="h"))
    wide.index.name = "period_start_ist"
    wide.columns.name = None
    return wide, {"duplicate_rows": int(len(dup)), "conflicting_timestamps": conflicts}


def units_table(long: pd.DataFrame) -> pd.DataFrame:
    """Units found in the data, with basic distribution numbers, per parameter."""
    rows = []
    for p, g in long.groupby("parameter_name"):
        v = g["value"]
        rows.append({"parameter": p, "units": "/".join(sorted(g["unit"].dropna().astype(str).unique())),
                     "rows": len(g), "null_values": int(v.isna().sum()), "min": v.min(), "p01": v.quantile(0.01),
                     "median": v.median(), "p99": v.quantile(0.99), "max": v.max()})
    return pd.DataFrame(rows)


def to_comparison_units(wide: pd.DataFrame) -> pd.DataFrame:
    """Copy with wind speed in km/h (``wind_speed_kmh``), as Open-Meteo reports it.

    Pressure is NOT converted: the station labels it mmHg but its values (median near 982) behave like
    hPa, so a conversion would be wrong. Compare it as stored and check the scale explicitly.
    """
    out = wide.copy()
    out["wind_speed_kmh"] = out["WS"] * MS_TO_KMH
    return out


# --------------------------------------------------------------------------- integrity
def range_violations(wide: pd.DataFrame, ranges: dict[str, tuple]) -> pd.DataFrame:
    """Hours outside broad review ranges, plus impossible sentinel codes. Review, never clip."""
    rows = []
    for p, (lo, hi) in ranges.items():
        s = wide[p].dropna()
        hit = s[s.isin(SENTINELS)]
        rows.append({"parameter": p, "review_low": lo, "review_high": hi,
                     "below": int((s < lo).sum()) if lo is not None else 0,
                     "above": int((s > hi).sum()) if hi is not None else 0,
                     "share_inside_range_pct": float(100 * s.between(lo, hi).mean()) if len(s) else np.nan,
                     "sentinel_hours": len(hit),
                     "sentinel_codes_found": ", ".join(str(int(v)) for v in sorted(hit.unique()))})
    return pd.DataFrame(rows)


def gap_runs(s: pd.Series) -> pd.DataFrame:
    """Runs of consecutive missing hours on the series' hourly grid, longest first."""
    s = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="h"))
    missing = s.isna()
    run = (missing != missing.shift()).cumsum()
    times = s.index.to_series()[missing]
    out = times.groupby(run[missing]).agg(["first", "last", "size"])
    out.columns = ["gap_start", "gap_end", "hours"]
    return out.sort_values(["hours", "gap_start"], ascending=[False, True]).reset_index(drop=True)


def identical_runs(s: pd.Series, min_hours: int, ignore: tuple = (0,)) -> pd.DataFrame:
    """Runs of at least ``min_hours`` identical consecutive readings, longest first.

    Missing hours break a run. Values in ``ignore`` (zero by default: night, calm,
    dry) are never reported because they are normal for some parameters.
    """
    if min_hours < 2:
        raise ValueError("min_hours must be at least 2.")
    run = s.ne(s.shift()).cumsum()
    g = s.groupby(run)
    table = pd.DataFrame({"start": s.index.to_series().groupby(run).first(),
                          "end": s.index.to_series().groupby(run).last(),
                          "hours": g.size(), "value": g.first()})
    table = table[table["value"].notna() & ~table["value"].isin(ignore) & (table["hours"] >= min_hours)]
    return table.sort_values(["hours", "start"], ascending=[False, True]).reset_index(drop=True)


def coverage_by_year(wide: pd.DataFrame) -> pd.DataFrame:
    """Percent of grid hours with a value, per calendar year (within the data's span) and parameter."""
    present = wide.notna().groupby(wide.index.year).sum()
    hours = wide.groupby(wide.index.year).size()
    return (100 * present.div(hours, axis=0)).rename_axis("year")


def winter_coverage(wide: pd.DataFrame) -> pd.DataFrame:
    """Oct-Feb coverage per winter and parameter, counting only hours inside the data's span."""
    first, last = wide.index.min(), wide.index.max()
    rows = []
    for year in range(first.year - 1, last.year + 1):
        season = pd.date_range(pd.Timestamp(year, 10, 1), pd.Timestamp(year + 1, 3, 1) - pd.Timedelta(hours=1), freq="h")
        inside = season[(season >= first) & (season <= last)]
        if len(inside) == 0:
            continue
        block = wide.reindex(inside)
        for p in wide.columns:
            gaps = gap_runs(block[p])
            rows.append({"winter": f"{year}-{(year + 1) % 100:02d}", "parameter": p,
                         "partial": len(inside) < len(season), "hours_in_span": len(inside),
                         "coverage_pct": 100 * block[p].notna().mean(),
                         "longest_gap_h": int(gaps.hours.max()) if len(gaps) else 0})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- anomalies and level shifts
def hourly_anomaly(s: pd.Series, baseline_end: str | pd.Timestamp | None = None) -> pd.Series:
    """Value minus the month x hour-of-day median, fitted on data up to ``baseline_end`` (default: all)."""
    base = s if baseline_end is None else s.loc[:baseline_end]
    clim = base.groupby([base.index.month, base.index.hour]).median()
    normal = clim.reindex(pd.MultiIndex.from_arrays([s.index.month, s.index.hour])).to_numpy()
    return s - normal


def daily_anomaly(s: pd.Series, baseline_end=None, min_hours: int = 18) -> pd.Series:
    """Daily mean of the hourly anomaly; days with fewer than ``min_hours`` values are left empty."""
    a = hourly_anomaly(s, baseline_end)
    g = a.resample("D")
    mean, n = g.mean(), g.count()
    return mean.where(n >= min_hours)


def yearly_levels(wide: pd.DataFrame, params: list[str]) -> pd.DataFrame:
    """Median and spread of the anomaly per calendar year (baseline: all years)."""
    rows = []
    for p in params:
        a = hourly_anomaly(wide[p]).dropna()
        for year, g in a.groupby(a.index.year):
            q25, q75 = g.quantile([0.25, 0.75])
            rows.append({"parameter": p, "year": int(year), "hours": len(g),
                         "anomaly_median": g.median(), "anomaly_iqr": q75 - q25})
    return pd.DataFrame(rows)


def level_step(s: pd.Series, break_date: str, baseline_end: str, before_days: int = 365) -> dict:
    """Mean daily anomaly in the year before the break against the period from the break onward.

    ``step_sd`` expresses the step in standard deviations of the baseline daily anomaly.
    """
    d = daily_anomaly(s, baseline_end)
    b = pd.Timestamp(break_date)
    before = d.loc[b - pd.Timedelta(days=before_days): b - pd.Timedelta(days=1)]
    after = d.loc[b:]
    sd = d.loc[:baseline_end].std()
    step = after.mean() - before.mean()
    return {"before_mean": before.mean(), "after_mean": after.mean(), "step": step,
            "baseline_sd": sd, "step_sd": step / sd, "days_before": int(before.count()), "days_after": int(after.count())}


def find_break(daily: pd.Series, window: tuple[str, str], span_days: int = 365, min_days: int = 180) -> dict:
    """Date inside ``window`` with the largest change between the mean of the following and preceding ``span_days``."""
    d = daily.asfreq("D")
    before = d.rolling(span_days, min_periods=min_days).mean().shift(1)
    after = d[::-1].rolling(span_days, min_periods=min_days).mean()[::-1]
    step = (after - before).loc[window[0]:window[1]].dropna()
    if step.empty:
        raise ValueError("No date in the window has enough data on both sides.")
    when = step.abs().idxmax()
    return {"date": when, "before_mean": before[when], "after_mean": after[when], "step": step[when]}


def classify_o1(station_step_sd: float, meteo_step_sd: float, present: float = 0.5, absent: float = 0.25) -> tuple[str, str]:
    """Pre-stated rule for the Open-Meteo wind break (O1). Returns (outcome, explanation)."""
    meteo_has = abs(meteo_step_sd) >= present
    if meteo_has and abs(station_step_sd) < absent:
        return "A", ("Open-Meteo steps and the station does not: Open-Meteo changed (model or source). "
                     "Re-fetch it with an explicit models= value and compare again.")
    if meteo_has and abs(station_step_sd) >= present and np.sign(station_step_sd) == np.sign(meteo_step_sd):
        return "B", ("Both sources step in the same direction: a common cause (real weather or a shared change). "
                     "Do not conclude that Open-Meteo is broken; investigate.")
    return "C", "Inconclusive under the pre-stated thresholds: rely on the Open-Meteo re-fetch comparison."


# --------------------------------------------------------------------------- clock check from solar radiation
def solar_noon_minutes(dates: pd.DatetimeIndex, lon: float = STATION_LON, std_meridian: float = STD_MERIDIAN) -> pd.Series:
    """Clock time of solar noon in minutes after midnight, for each date (equation-of-time approximation)."""
    n = dates.dayofyear.to_numpy()
    b = 2 * np.pi * (n - 81) / 365.0
    eot = 9.87 * np.sin(2 * b) - 7.53 * np.cos(b) - 1.5 * np.sin(b)
    return pd.Series(720 + 4 * (std_meridian - lon) - eot, index=dates)


def solar_centroid_offsets(sr: pd.Series, lon: float = STATION_LON, daylight: tuple[int, int] = (0, 23),
                           clear_quantile: float = 0.75) -> pd.DataFrame:
    """Per day: centre of the solar-radiation curve against the theoretical solar noon.

    A value stamped at the start of hour h is treated as the mean over [h, h+1), so it is
    placed at h + 0.5. Only days with a value in every hour of ``daylight`` are used (default: all 24). ``clear``
    marks days whose total radiation is in the top ``1 - clear_quantile`` of eligible days
    of the same calendar month, to limit the effect of cloud and haze asymmetry.
    ``offset_min`` is about 0 if the stamps are IST at the start of the hour, about +60 if
    they are at the end of the hour, and about -330 if they are really UTC.
    """
    s = sr.clip(lower=0)
    days = s.groupby(s.index.normalize())
    rows = []
    for day, g in days:
        h = g.index.hour
        window = g[(h >= daylight[0]) & (h <= daylight[1])]
        if len(window) < daylight[1] - daylight[0] + 1 or window.isna().any():
            continue
        total = g.sum()
        if total <= 0:
            continue
        centre = float(((g.index.hour * 60 + 30) * g).sum() / total)
        rows.append({"date": day, "total": total, "centroid_min": centre})
    out = pd.DataFrame(rows)
    if out.empty:
        return pd.DataFrame(columns=["date", "total", "centroid_min", "noon_min", "offset_min", "clear"])
    out["noon_min"] = solar_noon_minutes(pd.DatetimeIndex(out["date"]), lon).to_numpy()
    out["offset_min"] = out["centroid_min"] - out["noon_min"]
    key = [out["date"].dt.year, out["date"].dt.month]
    threshold = out.groupby(key)["total"].transform(lambda x: x.quantile(clear_quantile))
    out["clear"] = out["total"] >= threshold
    return out


def classify_clock(offset_min: float, tolerance: float = 20.0) -> tuple[str, float]:
    """Closest clock hypothesis to a measured offset, or a statement that none is within tolerance."""
    name, expected = min(CLOCK_HYPOTHESES.items(), key=lambda kv: abs(kv[1] - offset_min))
    if abs(expected - offset_min) <= tolerance:
        return name, expected
    return "no hypothesis within tolerance", np.nan


def lag_correlation(station: pd.Series, meteo: pd.Series, lags=range(-3, 4)) -> pd.Series:
    """Correlation of station and Open-Meteo anomalies when the station at t is paired with Open-Meteo at t+lag.

    A best lag of +1 means the station's stamps run one hour behind Open-Meteo's for the same weather.
    """
    a, b = hourly_anomaly(station), hourly_anomaly(meteo)
    return pd.Series({lag: a.corr(b.shift(-lag)) for lag in lags}, name="correlation").rename_axis("lag_h")


def best_lags(correlations: pd.DataFrame, tolerance: float = 0.001) -> dict:
    """Per column, every lag whose correlation is within ``tolerance`` of the highest (ties are reported, not hidden)."""
    return {c: [int(l) for l in correlations.index[correlations[c] >= correlations[c].max() - tolerance]]
            for c in correlations.columns}


# --------------------------------------------------------------------------- comparison with Open-Meteo
def join_with_meteo(station: pd.DataFrame, meteo: pd.DataFrame) -> pd.DataFrame:
    """Inner join of the station frame (hourly IST index) with the Open-Meteo frame (``time`` column)."""
    m = meteo.set_index("time") if "time" in meteo.columns else meteo
    return station.join(m.add_suffix("_om"), how="inner")


def circular_difference(a: pd.Series, b: pd.Series) -> pd.Series:
    """Smallest absolute angle between two directions in degrees (0 to 180)."""
    d = (a - b).abs() % 360
    return d.where(d <= 180, 360 - d)


def agreement(station: pd.Series, meteo: pd.Series, break_date: str, baseline_end: str) -> pd.DataFrame:
    """Hourly agreement before and after the break: correlation, anomaly correlation, median difference."""
    both = pd.concat({"s": station, "m": meteo}, axis=1).dropna()
    a = pd.concat({"s": hourly_anomaly(station, baseline_end), "m": hourly_anomaly(meteo, baseline_end)}, axis=1).dropna()
    b = pd.Timestamp(break_date)
    rows = []
    for label, sel in (("before", lambda x: x.index < b), ("after", lambda x: x.index >= b)):
        x, y = both[sel(both)], a[sel(a)]
        rows.append({"period": label, "hours": len(x), "corr": x.s.corr(x.m), "corr_anomaly": y.s.corr(y.m),
                     "median_diff_station_minus_meteo": (x.s - x.m).median()})
    return pd.DataFrame(rows)


def before_after_by_month(s: pd.Series, break_date: str, start: str = "2018-01-01") -> pd.DataFrame:
    """Mean of monthly medians for each calendar month, before and from the break, with their ratio."""
    monthly = s.loc[start:].resample("MS").median().dropna()
    b = pd.Timestamp(break_date).to_period("M").to_timestamp()
    before, after = monthly[monthly.index < b], monthly[monthly.index >= b]
    out = pd.DataFrame({"before": before.groupby(before.index.month).mean(),
                        "after": after.groupby(after.index.month).mean()}).rename_axis("month")
    out["ratio"] = out["after"] / out["before"]
    return out


def night_day_check(sr: pd.Series, night: tuple[int, int] = (21, 4), threshold: float = 20.0) -> dict:
    """Share of night hours above ``threshold`` W/m2 and of midday (11-13 h) hours at or below zero."""
    h = sr.index.hour
    is_night = (h >= night[0]) | (h <= night[1])
    midday = (h >= 11) & (h <= 13)
    n, m = sr[is_night].dropna(), sr[midday].dropna()
    return {"night_hours": len(n), "night_above_threshold_pct": 100 * (n > threshold).mean() if len(n) else np.nan,
            "midday_hours": len(m), "midday_zero_or_less_pct": 100 * (m <= 0).mean() if len(m) else np.nan}


# --------------------------------------------------------------------------- Open-Meteo model re-fetch (O1 follow-up)
def share_identical_by_year(series_a: pd.Series, series_b: pd.Series, tolerance: float = 0.05) -> pd.DataFrame:
    """Per calendar year: hours where both series have a value, and the share of those within ``tolerance``.

    A share near 100% means the two series come from the same model; a share near 0% means different models.
    """
    both = pd.concat({"a": series_a, "b": series_b}, axis=1, sort=True).dropna()
    same = (both["a"] - both["b"]).abs() <= tolerance
    out = pd.DataFrame({"hours": same.groupby(both.index.year).size(),
                        "identical_share_pct": 100 * same.groupby(both.index.year).mean()})
    return out.rename_axis("year")


def classify_model_refetch(default_step_sd: float, model_step_sd: dict, present: float = 0.5, absent: float = 0.25) -> tuple[str, str, list]:
    """Pre-stated rule for the explicit-model re-fetch. Returns (outcome, explanation, models_without_step).

    M1: default shows the step, at least one single-model series does not: the default blend switched models.
    M2: default and every single-model series show the step in the same direction: the step is in the underlying
        Open-Meteo data, not an artefact of the blend.
    M3: anything else (mixed or in-between): inconclusive.
    N : the default itself does not show the step (the premise of the test fails).
    """
    if abs(default_step_sd) < present:
        return "N", "The default series does not show the step at the pre-stated size, so the test has nothing to explain.", []
    clean = [m for m, v in model_step_sd.items() if abs(v) < absent]
    stepped = [m for m, v in model_step_sd.items() if abs(v) >= present and np.sign(v) == np.sign(default_step_sd)]
    if clean:
        return "M1", ("The default series steps but at least one explicit-model series does not: the default blend changed "
                      "models around the break. Use a single explicit model."), clean
    if model_step_sd and len(stepped) == len(model_step_sd):
        return "M2", ("Every explicit-model series shows the same step: it is in the underlying Open-Meteo data, not caused by the "
                      "default blend. The station cannot verify it, so wind speed stays under caution."), []
    return "M3", "Mixed or in-between results under the pre-stated thresholds: inconclusive.", []


def select_weather_model(candidates: pd.DataFrame, step_absent_sd: float = 0.25) -> str | None:
    """Pick one model from a table with columns ``missing_hours``, ``wind_step_sd`` and ``station_corr``.

    Kept: no missing hours and |wind step| below ``step_absent_sd``. Among those, the highest ``station_corr``.
    Returns None when nothing qualifies.
    """
    ok = candidates[(candidates["missing_hours"] == 0) & (candidates["wind_step_sd"].abs() < step_absent_sd)]
    return None if ok.empty else str(ok["station_corr"].idxmax())
