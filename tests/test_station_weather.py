import numpy as np
import pandas as pd
import pytest

from aqi import station_weather as sw


def hourly(start, end):
    return pd.date_range(start, end, freq="h")


def long_frame(wide):
    parts = []
    for p in wide.columns:
        s = wide[p].dropna()
        parts.append(pd.DataFrame({"station_id": "site_1420", "parameter_name": p, "unit": "x",
                                   "collected_at": s.index, "value": s.to_numpy(), "source": "cpcb_caaqm"}))
    return pd.concat(parts, ignore_index=True)


def test_to_wide_builds_complete_grid_and_keeps_gap():
    idx = hourly("2020-01-01", "2020-01-02 23:00").delete(5)
    w, info = sw.to_wide(long_frame(pd.DataFrame({"AT": np.arange(len(idx), dtype=float)}, index=idx)))
    assert len(w) == 48 and w["AT"].isna().sum() == 1 and info["conflicting_timestamps"] == 0


def test_to_wide_collapses_identical_duplicates_and_rejects_conflicts():
    idx = hourly("2020-01-01", "2020-01-01 05:00")
    long = long_frame(pd.DataFrame({"AT": np.arange(6.0)}, index=idx))
    w, info = sw.to_wide(pd.concat([long, long.iloc[[2]]], ignore_index=True))
    assert len(w) == 6 and info["duplicate_rows"] == 2
    bad = long.iloc[[2]].copy(); bad["value"] = 99.0
    with pytest.raises(ValueError):
        sw.to_wide(pd.concat([long, bad], ignore_index=True))


def test_units_conversion_only_wind_and_does_not_touch_source():
    w = pd.DataFrame({"WS": [1.0], "BP": [982.0]})
    c = sw.to_comparison_units(w)
    assert c["wind_speed_kmh"][0] == pytest.approx(3.6) and c["BP"][0] == 982.0
    assert list(w.columns) == ["WS", "BP"]


def test_named_renames_columns_index_and_parameter_column():
    t = pd.DataFrame({"AT": [1], "year": [2020]}).set_index("year")
    assert list(sw.named(t).columns) == ["Temperature (AT)"]
    assert list(sw.named(pd.DataFrame({"x": [1, 2]}, index=["BP", "zzz"])).index) == ["Pressure (BP)", "zzz"]
    assert sw.named(pd.DataFrame({"parameter": ["RF", "q"]}))["parameter"].tolist() == ["Rainfall (RF)", "q"]


def test_best_lags_reports_ties():
    c = pd.DataFrame({"a": [0.5, 0.58, 0.58, 0.57], "b": [0.1, 0.2, 0.1, 0.1]}, index=[-1, 0, 1, 2])
    assert sw.best_lags(c) == {"a": [0, 1], "b": [0]}


def test_gap_runs_and_identical_runs():
    idx = hourly("2020-01-01", "2020-01-01 11:00")
    s = pd.Series([1, 1, 1, np.nan, np.nan, 2, 3, 3, 3, 3, 0, 0], index=idx, dtype=float)
    g = sw.gap_runs(s)
    assert g.iloc[0].hours == 2
    r = sw.identical_runs(s, min_hours=3)
    assert list(r.hours) == [4, 3] and list(r.value) == [3, 1]   # zeros ignored


def test_identical_runs_missing_breaks_run():
    idx = hourly("2020-01-01", "2020-01-01 04:00")
    s = pd.Series([5, 5, np.nan, 5, 5], index=idx, dtype=float)
    assert sw.identical_runs(s, min_hours=3).empty


def test_coverage_and_winter_partial_flag():
    idx = hourly("2018-02-01", "2018-03-31 23:00")
    w = pd.DataFrame({"AT": 1.0}, index=idx)
    wc = sw.winter_coverage(w)
    assert wc.loc[0, "winter"] == "2017-18" and wc.loc[0, "partial"] and wc.loc[0, "coverage_pct"] == 100


def test_range_violations_counts_sentinel():
    w = pd.DataFrame({"RH": [50, 120, -99999.0, 30]})
    r = sw.range_violations(w, {"RH": (0, 100)}).iloc[0]
    assert r.above == 1 and r.below == 1 and r.sentinel_hours == 1 and r.sentinel_codes_found == "-99999"


def test_ordinary_values_99_and_999_are_not_sentinels():
    w = pd.DataFrame({"RH": [99.0, 99.0, 50.0], "BP": [999.0, 982.0, 981.0]})
    r = sw.range_violations(w, {"RH": (0, 100), "BP": (900, 1100)})
    assert (r.sentinel_hours == 0).all()


def _wind(step=0.0, years=("2022-01-01", "2026-06-30"), seed=0):
    idx = hourly(*years)
    rng = np.random.default_rng(seed)
    base = 8 + 3 * np.sin(2 * np.pi * (idx.hour - 14) / 24) + rng.normal(0, 1.5, len(idx))
    base = pd.Series(base, index=idx)
    base[idx >= "2024-11-06"] += step
    return base


def test_level_step_detects_and_ignores():
    brk = "2024-11-06"
    assert sw.level_step(_wind(-3.0), brk, "2024-10-31")["step"] == pytest.approx(-3.0, abs=0.2)
    assert abs(sw.level_step(_wind(0.0), brk, "2024-10-31")["step"]) < 0.2


def test_find_break_locates_date():
    d = sw.daily_anomaly(_wind(-3.0), "2024-10-31")
    b = sw.find_break(d, ("2024-06-01", "2025-03-01"))
    assert abs((b["date"] - pd.Timestamp("2024-11-06")).days) <= 15 and b["step"] < -2.5


def test_classify_o1():
    assert sw.classify_o1(-0.05, -0.85)[0] == "A"
    assert sw.classify_o1(-0.7, -0.85)[0] == "B"
    assert sw.classify_o1(-0.4, -0.85)[0] == "C"
    assert sw.classify_o1(0.1, -0.1)[0] == "C"


def _solar(shift_min=0, days="2023-01-01"):
    idx = hourly(days, "2023-12-31 23:00")
    noon = sw.solar_noon_minutes(idx.normalize().unique()).reindex(idx.normalize()).to_numpy()
    mid = idx.hour * 60 + 30                 # hour midpoint for start-of-hour stamps
    x = (mid - (noon + shift_min)) / 60
    v = 900 * np.cos(np.pi * x / 13) ** 2 * (np.abs(x) < 6.5)
    return pd.Series(v, index=idx)


@pytest.mark.parametrize("shift,label", [(0, "IST, stamped at start"), (60, "IST, stamped at end"),
                                         (-330, "UTC labelled as IST, start")])
def test_clock_check_recovers_known_shift(shift, label):
    sr = _solar(shift)   # curve centre sits `shift` minutes after solar noon in the stamps
    off = sw.solar_centroid_offsets(sr)
    med = off.offset_min.median()
    assert abs(med - shift) < 20
    assert sw.classify_clock(med)[0].startswith(label)


def test_classify_clock_none_within_tolerance():
    assert sw.classify_clock(-150)[0] == "no hypothesis within tolerance"


def test_lag_correlation_finds_one_hour_shift():
    om = _wind(0.0, ("2022-01-01", "2022-12-31"))
    st = om.shift(1)           # station at t equals Open-Meteo at t-1 -> station runs behind -> lag -1? check sign
    lc = sw.lag_correlation(st, om)
    assert lc.idxmax() == -1


def test_circular_difference():
    d = sw.circular_difference(pd.Series([350, 10, 90]), pd.Series([10, 350, 270]))
    assert list(d) == [20, 20, 180]


def test_before_after_by_month_ratio():
    s = _wind(-3.0, ("2019-01-01", "2026-06-30"))
    t = sw.before_after_by_month(s, "2024-11-06", start="2019-01-01")
    assert (t.ratio < 1).all()


def test_night_day_check():
    r = sw.night_day_check(_solar(0))
    assert r["night_above_threshold_pct"] == 0 and r["midday_zero_or_less_pct"] == 0
    r2 = sw.night_day_check(_solar(-330))
    assert r2["night_above_threshold_pct"] > 0


def test_share_identical_by_year():
    idx = hourly("2023-12-31 20:00", "2024-01-01 03:00")
    a = pd.Series(1.0, index=idx)
    b = a.copy(); b[b.index.year == 2024] += 1
    r = sw.share_identical_by_year(a, b)
    assert r.loc[2023, "identical_share_pct"] == 100 and r.loc[2024, "identical_share_pct"] == 0


def test_classify_model_refetch_branches():
    assert sw.classify_model_refetch(-0.8, {"era5": -0.05, "ifs": -0.9})[:3:2] == ("M1", ["era5"])
    assert sw.classify_model_refetch(-0.8, {"era5": -0.7, "ifs": -0.9})[0] == "M2"
    assert sw.classify_model_refetch(-0.8, {"era5": -0.4, "ifs": -0.9})[0] == "M3"
    assert sw.classify_model_refetch(-0.1, {"era5": -0.7})[0] == "N"
    assert sw.classify_model_refetch(-0.8, {"era5": 0.7})[0] == "M3"   # opposite direction is not the same step


def test_select_weather_model():
    t = pd.DataFrame({"missing_hours": [0, 0, 5], "wind_step_sd": [0.05, 0.9, 0.0], "station_corr": [0.5, 0.9, 0.99]}, index=["a", "b", "c"])
    assert sw.select_weather_model(t) == "a"
    assert sw.select_weather_model(t.assign(wind_step_sd=0.9)) is None
