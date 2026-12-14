"""Offline tests for aqi.validation, using small synthetic frame"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from aqi import validation as v # noqa : E402

def make(start="2023-10-01", periods=48, value=10.0):
    t = pd.date_range(start, periods = periods, freq="h")
    return pd.DataFrame({
        v.TIME: t, "pm10": value * 2, "pm25": float(value),
        "available_from_ist": t + pd.Timedelta(hours = 1),
        "source": "XKDR"
    })

def results(df):
    return v.check_export(df).set_index("rule").result

def test_clean_export_passes_every_rule():
    assert (results(make()) == "PASS").all()

def test_skipped_hour_fails_grid_rule():
    assert results(make().drop(index=5))["grid has every hour (no rows skipped)"] == "FAIL"

def test_duplicate_replacing_an_hour_fails_grid_rule():
    df = make()
    df.loc[5, v.TIME] = df.loc[4, v.TIME]
    assert results(df)["grid has every hour (no rows skipped)"] == "FAIL"

def test_duplicate_hour_is_reported():
    df = make()
    df = pd.concat([df, df.iloc[[0]]]).sort_values(v.TIME)
    assert results(df)["timestamps are unique"] == "FAIL"

def test_wrong_availability_and_source_fail():
    df = make()
    df.loc[0, "available_from_ist"] = df.loc[0, v.TIME]
    df.loc[1, "source"] = "OpenAQ"
    r = results(df)
    
    
    assert r["available_from = start + 1 h"] == "FAIL"
    assert r["source is only XKDR"] == "FAIL"

def test_missing_column_raises():
    with pytest.raises(ValueError):
        v.check_export(make().drop(columns=["pm25"]))

def test_presence_counts_nan_rows():
    df = make(periods = 10)
    df.loc[[1, 2], "pm25"] = np.nan
    row = v.presence(df).set_index("pollutant").loc["pm25"]
    assert (row.present, row.missing, row.present_pct) == (8, 2, 80.0)


def test_gap_runs_counts_rows_absent_from_grid():
    assert v.gap_runs(make().drop(index=[3, 4]), "pm25").hours.tolist() == [2]


def test_no_gaps_gives_empty_table():
    assert v.gap_runs(make(), "pm25").empty


def test_winter_label_century_rollover():
    assert v.winter_label(2023) == "2023-24"
    assert v.winter_label(2099) == "2099-00"


def test_full_winter_spans_the_new_year_and_leap_day():
    df = make("2023-10-01", periods=24 * 152)  # 1 Oct 2023 .. 29 Feb 2024
    w = v.winter_coverage(df).set_index(["winter", "pollutant"]).loc[("2023-24", "pm25")]
    assert w.season_hours == 24 * 152
    assert not w.partial
    assert w.coverage_pct == 100 and w.Feb == 100


def test_partial_winter_has_two_denominators():
    df = make("2026-10-01", periods=24 * 31)  # October only
    w = v.winter_coverage(df).set_index("pollutant").loc["pm25"]
    assert w.partial
    assert w.coverage_in_span_pct == 100
    assert w.coverage_pct == pytest.approx(100 * 31 / 151)


def test_anomaly_removes_a_pure_daily_cycle():
    df = make("2023-01-01", periods=24 * 20)
    df["pm25"] = 50.0 + df[v.TIME].dt.hour
    assert (v.add_anomaly(df, "pm25").anomaly == 0).all()


def test_yearly_levels_detects_a_step():
    a = make("2022-01-01", periods=24 * 30, value=10)
    b = make("2023-01-01", periods=24 * 30, value=30)
    df = pd.concat([a, b], ignore_index=True)
    out = v.yearly_levels(df, reference=a).set_index(["pollutant", "year"])
    assert out.loc[("pm25", 2022), "anomaly_median"] == 0
    assert out.loc[("pm25", 2023), "anomaly_median"] == 20
    assert out.loc[("pm25", 2023), "ratio_to_normal"] == 3


def test_diurnal_extremes_reveals_a_clock_offset():
    df = make("2023-01-01", periods=24 * 10)
    df["pm25"] = 100 - 50 * np.cos((df[v.TIME].dt.hour - 15) / 24 * 2 * np.pi)
    by = df[v.TIME].dt.year
    assert v.diurnal_extremes(df, v.TIME, "pm25", by).min_hour[0] == 15
    shifted = df.assign(**{v.TIME: df[v.TIME] - pd.Timedelta(hours=5)})
    assert v.diurnal_extremes(shifted, v.TIME, "pm25", shifted[v.TIME].dt.year).min_hour[0] == 10


def test_season_names_cover_all_months():
    months = pd.Series(pd.date_range("2023-01-01", periods=12, freq="MS"))
    seasons = v.season_of(months)
    assert seasons.notna().all()
    assert seasons.iloc[2:6].tolist() == ["Pre-monsoon (Mar-Jun)"] * 4
    assert seasons.iloc[9:11].tolist() == ["Post-monsoon (Oct-Nov)"] * 2


def test_inputs_are_not_modified():
    df = make()
    df.loc[3, "pm25"] = np.nan
    before = df.copy()
    v.check_export(df), v.presence(df), v.gap_runs(df, "pm25"), v.winter_coverage(df), v.yearly_levels(df)
    pd.testing.assert_frame_equal(df, before)