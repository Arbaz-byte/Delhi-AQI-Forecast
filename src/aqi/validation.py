"""Checks for the interim hourly export (used by notebooks/04_export_validation.ipynb).

All timestamps are naive IST wall-clock times marking the START of an hour.
Every function returns new objects and never modifies its input.
"""

from __future__ import annotations
import numpy as np
import pandas as pd

POLLUTANTS = ["pm25","pm10"]
TIME = "period_start_ist"
COLUMNS = [TIME, "pm10", "pm25", "available_from_ist", "source"]
WINTER_MONTHS = [10, 11, 12, 1, 2] # From OCT to Feb

def check_export(df: pd.DataFrame, source: str = "XKDR") -> pd.DataFrame:
    """One PASS/FAIL row per structural rule of the export"""
    absent = [c for c in COLUMNS if c not in df.columns]
    if absent:
        raise ValueError(f"Export is missing columns : {absent}")
    
    t = df[TIME]
    grid = pd.date_range(t.min(), t.max(), freq='h')
    values = df[POLLUTANTS]
    
    rules = [
        ("timestamps are unique", t.is_unique),
        ("timestamps are sorted", t.is_monotonic_increasing),
        ("timestamps sit on the hour", bool((t == t.dt.floor("h")).all())),
        ("grid has every hour (no rows skipped)",
         len(df) == len(grid) and t.nunique() == len(grid) and bool(t.isin(grid).all())),
        ("available_from = start + 1 h", bool((df["available_from_ist"] - t == pd.Timedelta(hours=1)).all())),
        (f"source is only {source}", bool((df["source"] == source).all())),
        ("no negative values", not bool((values < 0).any().any())),
        ("no infinite values", not bool(np.isinf(values.to_numpy(dtype=float)).any())),
        
    ]
    
    return pd.DataFrame([(name, "PASS" if ok else "FAIL") for name, ok in rules],
                        columns=["rule", "result"])

def presence(df: pd.DataFrame) -> pd.DataFrame:
    """Present and missing hour per pollutant, as a share of the rows in thr grid."""
    rows = [{"pollutant": p, "grid_hours": len(df), 
            "present": int(df[p].notna().sum()), "missing": int(df[p].isna().sum()),
            "present_pct": 100 * df[p].notna().mean()} for p in POLLUTANTS]
    
    return pd.DataFrame(rows)

def gap_runs(df: pd.DataFrame, pollutant: str) -> pd.DataFrame:
    """Runs of consecutive missing hours, longest first"""
    s = df.set_index(TIME)[pollutant]
    s = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="h"))
    missing = s.isna()
    run_starts = missing & ~missing.shift(fill_value=False)
    run_ids = run_starts.cumsum()

    rows = []
    for _, group in s[missing].groupby(run_ids[missing]):
        rows.append({
            "gap_start": group.index[0],
            "gap_end": group.index[-1],
            "hours": len(group),
        })

    out = pd.DataFrame(rows, columns=["gap_start", "gap_end", "hours"])
    return out.sort_values(["hours", "gap_start"], ascending=[False, True]).reset_index(drop=True)

def winter_label(year: int) -> str:
    """Winter that starts in October of 'year', e.g. 2023 -> '2023-24'"""
    return f"{year}-{(year + 1) % 100:02d}"

def winter_coverage(df: pd.DataFrame) -> pd.DataFrame:
    """Oct-Feb coverage per winter and pollutant.

    `coverage_pct` uses every hour of the full Oct-Feb season as the denominator.
    `coverage_in_span_pct` uses only the hours inside the export's first..last stamp.
    The two differ only for partial winters.
    """
    indexed = df.set_index(TIME)
    first, last = indexed.index.min(), indexed.index.max()
    rows = []
    
    for year in range(first.year - 1, last.year + 1):
        start = pd.Timestamp(year, 10, 1)
        end = pd.Timestamp(year + 1, 3, 1)  - pd.Timedelta(hours=1)
        if end < first or start > last: # skip other months 
            continue
        season = pd.date_range(start, end, freq='h')
        inside = season[(season >= first) & (season <= last)]
        block = indexed[POLLUTANTS].reindex(season)
        
        for p in POLLUTANTS:
            present = int(block[p].notna().sum())
            gaps = gap_runs(block.loc[inside].rename_axis(TIME).reset_index(), p)
            row = {"winter": winter_label(year), "pollutant": p, "season_hours": len(season),
                "hours_in_span": len(inside), "present": present, "partial": len(inside) < len(season),
                   "coverage_pct": 100 * present / len(season), "coverage_in_span_pct": 100 * present / len(inside),
                "longest_gap_h": int(gaps.hours.max()) if len(gaps) else 0}
            for month in WINTER_MONTHS:
                values = block.loc[block.index.month == month, p]
                row[pd.Timestamp(2000, month, 1).strftime("%b")] = 100 * values.notna().mean()
            rows.append(row)
    return pd.DataFrame(rows)

def add_anomaly(df: pd.DataFrame, pollutant: str, reference : pd.DataFrame | None = None) -> pd.DataFrame:
    """ Value minus the month x hour-of-day median of `reference` (default : `df` itself)."""
    
    reference = df if reference is None else reference
    clim = reference.groupby([reference[TIME].dt.month,
                            reference[TIME].dt.hour])[pollutant].median()
    keys = pd.MultiIndex.from_arrays([df[TIME].dt.month, df[TIME].dt.hour])
    normal = clim.reindex(keys).to_numpy()
    
    return pd.DataFrame({
        TIME: df[TIME], "value": df[pollutant], "normal": normal,
        "anomaly": df[pollutant] - normal
    })

def yearly_levels(df: pd.DataFrame, reference: pd.DataFrame | None = None) -> pd.DataFrame:
    """Median and spread per calender year after removing month x hour seasonality."""
    rows = []
    for p in POLLUTANTS:
        a = add_anomaly(df, p, reference).dropna(subset=["value", "normal"])
        for year, g in a.groupby(a[TIME].dt.year):
            q25, q75 = g.anomaly.quantile([0.25, 0.75])
            ratio = (g.value / g.normal.where(g.normal > 0)).median()
            
            rows.append({
                "pollutant": p,
                "year": int(year),
                "hours": len(g),
                "months": g[TIME].dt.month.nunique(),
                "median": g.value.median(),
                "anomaly_median": g.anomaly.median(),
                "anomaly_iqr": q75 - q25,
                "ratio_to_normal": ratio,
            })
    return pd.DataFrame(rows)

def diurnal_extremes(frame: pd.DataFrame, time: str, column: str, by: pd.Series) -> pd.DataFrame:
    """Hour of day of the lowest and highest median value, for each group in `by`."""
    
    profile = frame.groupby([by.rename("group"),
                frame[time].dt.hour.rename("hour")])[column].median()
    
    rows = []
    for group, s in profile.groupby(level="group"):
        s = s.droplevel("group").dropna()
        if len(s) == 24:
            rows.append({
                "group": group,
                "min_hour": int(s.idxmin()),
                "max_hour": int(s.idxmax()),
            })
    return pd.DataFrame(rows, columns=["group", "min_hour", "max_hour"])

def season_of(times: pd.Series) -> pd.Series:
    """Delhi season for each timestamp."""
    
    names = {
        12: "Winter (Dec-Feb)",
        1: "Winter (Dec-Feb)",
        2: "Winter (Dec-Feb)",
        3: "Pre-monsoon (Mar-Jun)",
        4: "Pre-monsoon (Mar-Jun)",
        5: "Pre-monsoon (Mar-Jun)",
        6: "Pre-monsoon (Mar-Jun)",
        7: "Monsoon (Jul-Sep)",
        8: "Monsoon (Jul-Sep)",
        9: "Monsoon (Jul-Sep)",
        10: "Post-monsoon (Oct-Nov)",
        11: "Post-monsoon (Oct-Nov)",
    }
    return times.dt.month.map(names)