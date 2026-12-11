"""Behavioral tests for :mod:`aqi.audit`.

These tests use small synthetic pandas objects to check the audit helpers'
data-loading, validation, calendar, wind, and time-series diagnostic behavior
without relying on project datasets or network access.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from aqi import audit
from aqi import audit as sa  # provider-specific source audit tests


def test_load_hourly_sets_time_index_and_preserves_input_order(monkeypatch, tmp_path):
    source = pd.DataFrame(
        {
            "time": ["2025-01-01 01:00", "2025-01-01 00:00"],
            "temperature": [2.0, 1.0],
        }
    )
    monkeypatch.setattr(pd, "read_parquet", lambda _: source.copy())

    frame = audit.load_hourly(tmp_path / "weather.parquet")

    assert frame.index.name == "time"
    assert frame.index.tolist() == [
        pd.Timestamp("2025-01-01 01:00"),
        pd.Timestamp("2025-01-01 00:00"),
    ]
    assert frame["temperature"].tolist() == [2.0, 1.0]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (pd.DataFrame(columns=["time"]), "No rows"),
        (pd.DataFrame({"temperature": [1.0]}), "no 'time' column"),
    ],
)
def test_load_hourly_rejects_empty_or_missing_time_column(
    monkeypatch, tmp_path, source, message
):
    monkeypatch.setattr(pd, "read_parquet", lambda _: source.copy())

    with pytest.raises(ValueError, match=message):
        audit.load_hourly(tmp_path / "weather.parquet")


def test_check_structure_returns_summary_for_complete_hourly_index():
    index = pd.date_range("2025-01-01", periods=3, freq="h", name="time")

    summary = audit.check_structure(pd.DataFrame(index=index))

    assert summary.loc["rows", "value"] == 3
    assert summary.loc["first", "value"] == index[0]
    assert summary.loc["last", "value"] == index[-1]
    assert summary.loc["timezone", "value"] == "naive (local IST)"
    assert summary.loc["duplicates", "value"] == 0
    assert summary.loc["gaps", "value"] == 0


@pytest.mark.parametrize(
    ("index", "error", "message"),
    [
        (pd.Index([0, 1]), TypeError, "DatetimeIndex"),
        (
            pd.DatetimeIndex(["2025-01-01", "2025-01-01"]),
            ValueError,
            "duplicate",
        ),
        (
            pd.DatetimeIndex(["2025-01-01 01:00", "2025-01-01 00:00"]),
            ValueError,
            "monotonic",
        ),
        (
            pd.DatetimeIndex(["2025-01-01 00:00", "2025-01-01 02:00"]),
            ValueError,
            "gaps",
        ),
    ],
)
def test_check_structure_rejects_invalid_indexes(index, error, message):
    with pytest.raises(error, match=message):
        audit.check_structure(pd.DataFrame(index=index))


def test_missing_summary_counts_nan_and_common_sentinels_only_for_numeric_data():
    frame = pd.DataFrame(
        {
            "pm25": [np.nan, -999, 12.0, 9999],
            "station": ["A", "B", "C", "D"],
        }
    )

    summary = audit.missing_summary(frame)

    assert summary.loc["pm25"].to_dict() == {"nan": 1, "sentinel": 2}
    assert "station" not in summary.index


def test_range_violations_counts_strictly_outside_bounds():
    frame = pd.DataFrame({"pm25": [0.0, 1.0, 5.0, 10.0, np.nan]})

    result = audit.range_violations(frame, {"pm25": (1.0, 5.0)})

    assert result.loc["pm25", "below"] == 1
    assert result.loc["pm25", "above"] == 1
    assert result.loc["pm25", "min"] == 0.0
    assert result.loc["pm25", "max"] == 10.0


def test_constant_runs_require_minimum_length_and_missing_values_break_runs():
    index = pd.date_range("2025-01-01", periods=8, freq="h")
    series = pd.Series([1, 1, 1, np.nan, 2, 2, 2, 2], index=index)

    runs = audit.constant_runs(series, min_hours=3)

    assert runs[["value", "hours"]].to_dict("records") == [
        {"value": 2.0, "hours": 4},
        {"value": 1.0, "hours": 3},
    ]
    assert runs.loc[1, "start"] == index[0]
    assert runs.loc[1, "end"] == index[2]


def test_add_calendar_assigns_seasons_and_december_to_following_season_year():
    index = pd.DatetimeIndex(
        ["2024-12-01", "2025-01-01", "2025-04-01", "2025-08-01", "2025-10-01"]
    )

    result = audit.add_calendar(pd.DataFrame(index=index))

    assert result["season"].astype(str).tolist() == [
        "Winter",
        "Winter",
        "Pre-monsoon",
        "Monsoon",
        "Post-monsoon",
    ]
    assert result["season_year"].tolist() == [2025, 2025, 2025, 2025, 2025]
    assert "month" not in pd.DataFrame(index=index).columns


@pytest.mark.parametrize("year, expected", [(2024, 8784), (2025, 8760)])
def test_expected_hours_in_year(year, expected):
    assert audit.expected_hours_in_year(year) == expected


def test_wind_components_follow_meteorological_direction_and_handle_calm():
    index = pd.RangeIndex(5)
    speed = pd.Series([1.0, 1.0, 1.0, 1.0, 0.0], index=index)
    direction = pd.Series([0.0, 90.0, 180.0, 270.0, 123.0], index=index)

    result = audit.wind_components(speed, direction)

    np.testing.assert_allclose(result["u"], [0.0, -1.0, 0.0, 1.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(result["v"], [-1.0, 0.0, 1.0, 0.0, 0.0], atol=1e-12)


def test_wind_rose_wraps_north_bins_speed_and_can_normalise():
    speed = pd.Series([1.0, 5.0, 10.0, 20.0, 30.0, 0.0])
    direction = pd.Series([360.0, 90.0, 180.0, 270.0, 45.0, 0.0])

    counts = audit.wind_rose_table(speed, direction, normalise=False)
    percentages = audit.wind_rose_table(speed, direction)

    assert counts.loc["N", "0–<5"] == 1
    assert counts.loc["E", "5–<10"] == 1
    assert counts.loc["S", "10–<20"] == 1
    assert counts.loc["W", "20–<30"] == 1
    assert counts.loc["NE", "30+"] == 1
    assert counts.to_numpy().sum() == 5
    assert percentages.to_numpy().sum() == pytest.approx(100.0)


def test_deseasonalise_removes_month_hour_means():
    index = pd.date_range("2025-01-01", periods=48, freq="h")
    values = np.tile(np.arange(24, dtype=float), 2) + np.repeat([0.0, 10.0], 24)

    result = audit.deseasonalise(pd.Series(values, index=index))

    np.testing.assert_allclose(result.iloc[:24], -5.0)
    np.testing.assert_allclose(result.iloc[24:], 5.0)


def test_autocorrelation_returns_values_at_requested_lags():
    series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])

    result = audit.autocorrelation(series, [1, 2])

    assert result.index.tolist() == [1, 2]
    assert result.tolist() == pytest.approx([1.0, 1.0])


def test_daily_anomaly_uses_baseline_without_absorbing_later_level():
    index = pd.date_range("2024-01-01", "2026-01-03 23:00", freq="h")
    values = np.where(index.year == 2026, 20.0, 10.0)

    result = audit.daily_anomaly(pd.Series(values, index=index), "2025-01-03")

    assert result.loc["2026-01-01":"2026-01-03"].tolist() == [10.0, 10.0, 10.0]


def test_find_level_shift_locates_synthetic_mean_change():
    index = pd.date_range("2025-01-01", periods=60, freq="h")
    series = pd.Series([10.0] * 30 + [20.0] * 30, index=index)

    change_time, before, after = audit.find_level_shift(
        series, str(index[0]), str(index[-1]), min_segment=5
    )

    assert change_time == index[30]
    assert before == pytest.approx(10.0)
    assert after == pytest.approx(20.0)



# --------------------------------------------------------------------------
# Shared-source audit tests (canonical OpenAQ/XKDR-shaped data)
# --------------------------------------------------------------------------

def shared_source_frame():
    """Return synthetic canonical pollutant observations with one hourly gap."""
    return pd.DataFrame({
        "timestamp": pd.to_datetime([
            "2025-01-01 00:00", "2025-01-01 01:00",
            "2025-01-01 03:00", "2025-01-01 04:00",
        ]),
        "parameter": ["PM2.5"] * 4,
        "sensor_id": ["sensor-1"] * 4,
        "pm25": [10.0, 20.0, 30.0, 40.0],
        "pm10": [20.0, 40.0, 60.0, 80.0],
    })


def test_duplicate_summary_counts_duplicate_observation_key():
    frame = shared_source_frame()
    frame.loc[3, "timestamp"] = frame.loc[2, "timestamp"]
    row = audit.duplicate_summary(
        frame, ["sensor_id", "timestamp", "parameter"]
    ).iloc[0]
    assert row.row_count == 4
    assert row.unique_key_count == 3
    assert row.duplicate_row_count == 1


def test_duplicate_summary_rejects_empty_key():
    with pytest.raises(ValueError, match="at least one"):
        audit.duplicate_summary(shared_source_frame(), [])


def test_timestamp_diagnostics_reports_invalid_and_minute_offset():
    frame = shared_source_frame()
    frame["timestamp"] = frame["timestamp"].astype(object)
    frame.loc[0, "timestamp"] = "not-a-timestamp"
    frame.loc[1, "timestamp"] = "2025-01-01 01:30"
    row = audit.timestamp_diagnostics(frame).iloc[0]
    assert row.valid_timestamp_count == 3
    assert row.invalid_timestamp_count == 1
    assert row.minute_of_hour == "0,30"


def test_timestamp_diagnostics_does_not_mutate_input():
    frame = shared_source_frame()
    before = frame.copy(deep=True)
    audit.timestamp_diagnostics(frame)
    pd.testing.assert_frame_equal(frame, before)


def test_measurement_diagnostics_flags_invalid_numeric_values():
    frame = pd.DataFrame({"pm25": [10, -2, "bad", np.inf, np.nan, 20]})
    row = audit.measurement_diagnostics(frame, ["pm25"]).iloc[0]
    assert row.null_count == 1
    assert row.non_numeric_count == 1
    assert row.non_finite_count == 1
    assert row.negative_count == 1
    assert row.valid_numeric_count == 3
    assert row["min"] == -2
    assert row["max"] == 20


def test_gap_runs_counts_missing_hour_intervals():
    timestamps = pd.to_datetime([
        "2025-01-01 00:00", "2025-01-01 01:00",
        "2025-01-01 04:00", "2025-01-01 06:00",
    ])
    assert audit.gap_runs(timestamps).tolist() == [2, 1]


def test_gap_summary_reports_total_and_longest_gap():
    timestamps = pd.to_datetime([
        "2025-01-01 00:00", "2025-01-01 01:00",
        "2025-01-02 04:00", "2025-01-02 06:00",
    ])
    row = audit.gap_summary(timestamps).iloc[0]
    assert row.gap_count == 2
    assert row.total_missing_intervals == 27
    assert row.longest_gap_intervals == 26
    assert row.gaps_over_24_intervals == 1


def test_coverage_by_year_reports_calendar_and_active_span_coverage():
    row = audit.coverage_by_year(
        shared_source_frame(), group_cols=["parameter", "sensor_id"]
    ).iloc[0]
    assert row.observation_count == 4
    assert row.calendar_hours == 8760
    assert row.active_span_hours == 5
    assert row.active_span_coverage_pct == pytest.approx(80.0)
    assert row.longest_gap_hours == 1


def test_coverage_by_year_separates_years_and_leap_year():
    frame = pd.DataFrame({
        "timestamp": pd.to_datetime(["2024-12-31 23:00", "2025-01-01 00:00"])
    })
    result = audit.coverage_by_year(frame)
    assert result.year.tolist() == [2024, 2025]
    assert result.calendar_hours.tolist() == [8784, 8760]


def test_coverage_by_year_applies_inclusive_date_cutoff():
    frame = pd.DataFrame({
        "timestamp": pd.to_datetime([
            "2025-01-01 00:00", "2025-01-01 23:00", "2025-01-02 00:00"
        ])
    })
    row = audit.coverage_by_year(frame, cutoff="2025-01-01").iloc[0]
    assert row.observation_count == 2
    assert row.last_timestamp == pd.Timestamp("2025-01-01 23:00")
    assert row.calendar_hours == 24


def test_coverage_by_month_uses_calendar_hours():
    frame = pd.DataFrame({
        "timestamp": pd.to_datetime([
            "2025-01-01 00:00", "2025-01-01 01:00", "2025-01-31 23:00"
        ])
    })
    row = audit.coverage_by_month(frame).iloc[0]
    assert row.expected_hours == 744
    assert row.observation_count == 3
    assert row.coverage_pct == pytest.approx(3 / 744 * 100)


def test_coverage_by_month_respects_inclusive_cutoff():
    frame = pd.DataFrame({
        "timestamp": pd.to_datetime(["2025-01-01 00:00", "2025-01-02 00:00"])
    })
    row = audit.coverage_by_month(frame, cutoff="2025-01-01").iloc[0]
    assert row.observation_count == 1
    assert row.expected_hours == 24


def test_shared_audit_helpers_reject_missing_columns():
    frame = shared_source_frame()
    with pytest.raises(ValueError, match="Missing required"):
        audit.timestamp_diagnostics(frame, "missing_timestamp")
    with pytest.raises(ValueError, match="Missing required"):
        audit.measurement_diagnostics(frame, ["missing_pollutant"])
    with pytest.raises(ValueError, match="Missing required"):
        audit.coverage_by_year(frame, group_cols=["missing_sensor"])


def test_shared_audit_helpers_do_not_mutate_input():
    frame = shared_source_frame()
    before = frame.copy(deep=True)
    audit.duplicate_summary(frame, ["sensor_id", "timestamp"])
    audit.measurement_diagnostics(frame, ["pm25", "pm10"])
    audit.gap_runs(frame["timestamp"])
    audit.coverage_by_year(frame, group_cols=["parameter", "sensor_id"])
    audit.coverage_by_month(frame, group_cols=["parameter", "sensor_id"])
    pd.testing.assert_frame_equal(frame, before)


# --------------------------------------------------------------------------
# OpenAQ + XKDR provider-specific audit tests
# --------------------------------------------------------------------------
def frame(source, stamps, values, pollutant="pm25", sensor="s1"):
    return pd.DataFrame({
        "source": source, "pollutant": pollutant, "value": values, "unit": "µg/m³",
        "sensor": sensor, "ts_ist": pd.to_datetime(stamps), "source_file": "x",
    })


def hours(n, start="2025-01-01"):
    return pd.date_range(start, periods=n, freq="h")


def test_openaq_utc_start_becomes_ist():
    raw = pd.DataFrame({
        "timestamp_utc": ["2025-09-07 22:30:00+00:00"], "parameter": ["pm25"],
        "value": [28.8], "unit": ["µg/m³"], "sensor_id": [12235002],
    })
    out = sa.standardise_openaq(raw)
    assert out.loc[0, "ts_ist"] == pd.Timestamp("2025-09-08 04:00")
    assert out.loc[0, "sensor"] == "12235002"


def test_xkdr_names_are_normalised_and_other_pollutants_dropped():
    raw = pd.DataFrame({
        "station_id": ["site_1420"] * 3, "parameter_name": ["PM2.5", "PM10", "NO2"],
        "unit": ["µg/m³"] * 3, "collected_at": pd.to_datetime(["2022-01-01"] * 3),
        "value": [1.0, 2.0, 3.0],
    })
    assert sorted(sa.standardise_xkdr(raw)["pollutant"]) == ["pm10", "pm25"]


def test_xkdr_clock_mismatch_count():
    raw = pd.DataFrame({
        "collected_at": pd.to_datetime(["2022-02-25 19:00", "2022-02-25 20:00"]),
        "collected_at_utc": pd.to_datetime(
            ["2022-02-25 13:30+00:00", "2022-02-25 20:00+00:00"], utc=True),
    })
    assert sa.xkdr_clock_mismatches(raw) == 1


def test_two_pollutants_on_one_stamp_are_not_duplicates():
    data = pd.concat([frame("XKDR", hours(3), [1, 2, 3]),
                    frame("XKDR", hours(3), [4, 5, 6], pollutant="pm10")])
    assert sa.duplicate_report(data)["duplicate_stamp_rows"].sum() == 0


def test_conflicting_duplicates_are_counted():
    data = frame("OpenAQ", ["2025-01-01 00:00"] * 2 + ["2025-01-01 01:00"], [10, 12, 9])
    row = sa.duplicate_report(data).iloc[0]
    assert row["duplicate_stamp_rows"] == 1
    assert row["stamps_with_conflicting_values"] == 1


def test_to_hourly_averages_and_ignores_negative():
    data = frame("OpenAQ", ["2025-01-01 00:00", "2025-01-01 00:30", "2025-01-01 01:00"],
                [10, 20, -1])
    out = sa.to_hourly(data)
    assert out["value"].tolist() == [15]
    assert out["n_rows"].tolist() == [2]


def test_coverage_reports_empty_years_as_zero():
    hourly = sa.to_hourly(frame("OpenAQ", hours(24, "2022-01-01"), np.ones(24)))
    table = sa.coverage(hourly, "2022-01-01", "2023-12-31 23:00").set_index("period")
    assert table.loc["2022", "observed_hours"] == 24
    assert table.loc["2023", "coverage_pct"] == 0
    assert table.loc["2023", "expected_hours"] == 8760


def test_gap_runs():
    seen = hours(10).delete([2, 3, 4, 8])
    gaps = sa.source_gap_runs(seen, hours(10)[0], hours(10)[-1])
    assert gaps["hours"].tolist() == [3, 1]


def test_lag_scan_recovers_a_known_shift():
    rng = np.random.default_rng(0)
    values = rng.uniform(10, 400, 1000)
    openaq = frame("OpenAQ", hours(1000), values)
    xkdr = frame("XKDR", hours(1000) + pd.Timedelta(hours=1), values)  # end-labelled
    best = sa.best_shifts(sa.lag_scan(openaq, xkdr, "pm25"))
    assert best.loc[0, "shift_hours"] == -1
    assert best.loc[0, "mae"] == pytest.approx(0)
    assert bool(sa.equivalence_checks(best).loc[0, "equivalent"])


def test_biased_series_is_not_equivalent():
    values = np.linspace(10, 400, 1000)
    openaq = frame("OpenAQ", hours(1000), values)
    xkdr = frame("XKDR", hours(1000), values + 25)
    best = sa.best_shifts(sa.lag_scan(openaq, xkdr, "pm25", shifts=[0]))
    assert best.loc[0, "bias"] == pytest.approx(25)
    assert not bool(sa.equivalence_checks(best).loc[0, "equivalent"])


def test_thin_overlap_gives_no_best_shift():
    openaq = frame("OpenAQ", hours(10), np.arange(10.0))
    assert sa.best_shifts(sa.lag_scan(openaq, openaq, "pm25", shifts=[0])).empty


def _yearly(openaq_pct, xkdr_pct):
    return pd.DataFrame([
        {"source": s, "pollutant": "pm25", "period": str(y), "coverage_pct": p}
        for s, p in (("OpenAQ", openaq_pct), ("XKDR", xkdr_pct)) for y in (2019, 2020)
    ])


@pytest.mark.parametrize("equivalent, status", [(True, "equivalent"), (False, "not_equivalent")])
def test_decide_prefers_coverage_then_checks_live_feed(equivalent, status):
    checks = pd.DataFrame([{"pollutant": "pm25", "sensor": "live", "equivalent": equivalent}])
    out = sa.decide(_yearly(40, 95), checks, [2019, 2020], {"pm25": "live"})
    assert out["training_source"] == "XKDR"
    assert out["live_feed_status"] == status


def test_decide_without_overlap_is_undetermined():
    checks = pd.DataFrame(columns=["pollutant", "sensor", "equivalent"])
    out = sa.decide(_yearly(40, 95), checks, [2019, 2020], {"pm25": "live"})
    assert out["live_feed_status"] == "undetermined"


def test_decide_blocks_when_nothing_passes():
    checks = pd.DataFrame(columns=["pollutant", "sensor", "equivalent"])
    out = sa.decide(_yearly(10, 20), checks, [2019, 2020], {})
    assert "Do not start modelling" in out["action"]
