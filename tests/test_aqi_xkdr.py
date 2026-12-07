"""Offline tests for aqi.ingest.aqi_xkdr.

No network calls and no real XKDR API key are used.

Run from the repository root:
    python -m pytest tests/test_aqi_xkdr.py -v
"""

from __future__ import annotations

import io
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

# Make the project's src/ layout importable when pytest is run at the repo root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from aqi.ingest import aqi_xkdr as xkdr  # noqa: E402


STATION = xkdr.STATION_ID


def _csv(rows: list[dict]) -> str:
    return pd.DataFrame(rows).to_csv(index=False)


def _row(parameter="PM2.5", collected_at="2025-01-01 00:00:00",
         value="100", station_id=STATION, source="cpcb_caaqm"):
    return {
        "station_id": station_id,
        "parameter_name": parameter,
        "unit": "µg/m³",
        "collected_at": collected_at,
        "value": value,
        "source": source,
    }


class FakeResponse:
    def __init__(self, text, status_code=200, headers=None):
        self.text = text
        self.status_code = status_code
        self.headers = headers or {"X-Row-Count": "1", "X-Truncated": "false"}
        self.url = "https://airquality.xkdr.org/v1/measurements"

    @property
    def ok(self):
        return 200 <= self.status_code < 400


class FakeSession:
    """In-memory replacement for requests.Session; never opens a socket."""

    def __init__(self, response):
        self.response = response
        self.headers = {}
        self.calls = []
        self.closed = False

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return self.response

    def close(self):
        self.closed = True


def _fetch(rows=None, *, headers=None, status_code=200, start="2025-01-01",
           end="2025-01-01"):
    rows = rows if rows is not None else [_row()]
    csv_text = _csv(rows)
    response = FakeResponse(
        csv_text,
        status_code=status_code,
        headers=headers or {
            "X-Row-Count": str(len(rows)),
            "X-Truncated": "false",
            "Content-Type": "text/csv",
        },
    )
    session = FakeSession(response)
    frame, info = xkdr.fetch_measurements(start, end, session=session)
    return frame, info, session


# ---------------------------------------------------------------------- API request
def test_fetch_measurements_sends_expected_station_pollutants_and_dates():
    frame, info, session = _fetch([
        _row("PM2.5", "2025-01-01 00:00:00", "75"),
        _row("PM10", "2025-01-01 01:00:00", "130"),
    ])

    call = session.calls[0]
    assert call["url"].endswith("/v1/measurements")
    assert call["timeout"] == xkdr.REQUEST_TIMEOUT
    assert call["params"] == [
        ("station", STATION),
        ("parameter", "PM2.5"),
        ("parameter", "PM10"),
        ("start", "2025-01-01"),
        ("end", "2025-01-01"),
        ("agg", "raw"),
        ("format", "csv"),
    ]
    assert info["station_id"] == STATION
    assert info["parameters"] == ["PM2.5", "PM10"]
    assert len(frame) == 2


def test_fetch_measurements_preserves_source_columns_and_adds_utc_timestamp():
    frame, _, _ = _fetch([_row("PM2.5", "2025-01-01 12:30:00", "123")])

    assert frame.loc[0, "station_id"] == STATION
    assert frame.loc[0, "parameter_name"] == "PM2.5"
    assert frame.loc[0, "value"] == 123
    assert frame.loc[0, "collected_at"] == pd.Timestamp("2025-01-01 12:30:00")
    assert str(frame.loc[0, "collected_at_utc"]) == "2025-01-01 07:00:00+00:00"


def test_fetch_measurements_sorts_by_parameter_then_timestamp():
    frame, _, _ = _fetch([
        _row("PM10", "2025-01-01 02:00:00", "200"),
        _row("PM2.5", "2025-01-01 01:00:00", "80"),
        _row("PM2.5", "2025-01-01 00:00:00", "70"),
    ])
    assert list(frame["parameter_name"]) == ["PM10", "PM2.5", "PM2.5"]
    pm25_times = frame.loc[frame["parameter_name"] == "PM2.5", "collected_at"]
    assert list(pm25_times) == [
        pd.Timestamp("2025-01-01 00:00:00"),
        pd.Timestamp("2025-01-01 01:00:00"),
    ]


def test_fetch_measurements_keeps_duplicate_source_rows():
    duplicate = _row("PM2.5", "2025-01-01 00:00:00", "100")
    frame, _, _ = _fetch([duplicate, duplicate])
    assert len(frame) == 2
    assert frame.duplicated(
        ["station_id", "parameter_name", "collected_at"], keep=False
    ).all()


def test_fetch_measurements_accepts_inclusive_end_date_last_hour():
    frame, _, _ = _fetch(
        [_row("PM10", "2025-01-31 23:00:00", "180")],
        start="2025-01-01",
        end="2025-01-31",
    )
    assert frame.loc[0, "collected_at"] == pd.Timestamp("2025-01-31 23:00:00")


def test_fetch_measurements_rejects_rows_outside_requested_dates():
    with pytest.raises(ValueError, match="outside the requested"):
        _fetch([_row("PM2.5", "2025-01-02 00:00:00")],
               start="2025-01-01", end="2025-01-01")


def test_fetch_measurements_rejects_wrong_station():
    with pytest.raises(ValueError, match="Unexpected station IDs"):
        _fetch([_row(station_id="another_station")])


def test_fetch_measurements_rejects_wrong_source_network():
    with pytest.raises(ValueError, match="Unexpected source network"):
        _fetch([_row(source="some_other_network")])


def test_fetch_measurements_rejects_unexpected_pollutant():
    with pytest.raises(ValueError, match="Unexpected parameters"):
        _fetch([_row(parameter="NO2")])


def test_fetch_measurements_rejects_missing_required_columns():
    bad_csv = "station_id,parameter_name,collected_at,value\nsite_1420,PM2.5,2025-01-01,10\n"
    session = FakeSession(FakeResponse(bad_csv))
    with pytest.raises(RuntimeError, match="missing columns"):
        xkdr.fetch_measurements("2025-01-01", "2025-01-01", session=session)


def test_fetch_measurements_rejects_truncated_response():
    session = FakeSession(
        FakeResponse(
            _csv([_row()]),
            headers={"X-Row-Count": "1", "X-Truncated": "true"},
        )
    )
    with pytest.raises(RuntimeError, match="truncated"):
        xkdr.fetch_measurements("2025-01-01", "2025-01-01", session=session)


def test_fetch_measurements_checks_server_row_count():
    session = FakeSession(
        FakeResponse(
            _csv([_row()]),
            headers={"X-Row-Count": "2", "X-Truncated": "false"},
        )
    )
    with pytest.raises(RuntimeError, match="CSV contains 1 rows"):
        xkdr.fetch_measurements("2025-01-01", "2025-01-01", session=session)


def test_fetch_measurements_empty_response_raises_lookup_error():
    empty_csv = "station_id,parameter_name,unit,collected_at,value,source\n"
    session = FakeSession(FakeResponse(empty_csv, headers={
        "X-Row-Count": "0", "X-Truncated": "false"
    }))
    with pytest.raises(LookupError):
        xkdr.fetch_measurements("2025-01-01", "2025-01-01", session=session)


def test_fetch_measurements_rejects_invalid_timestamp():
    with pytest.raises(ValueError, match="unparseable"):
        _fetch([_row(collected_at="not-a-date")])


def test_fetch_measurements_rejects_reversed_date_range():
    with pytest.raises(ValueError, match="on or after"):
        xkdr.fetch_measurements("2025-02-01", "2025-01-01", session=FakeSession(
            FakeResponse(_csv([_row()]))
        ))


def test_fetch_measurements_does_not_close_injected_session():
    _, _, session = _fetch()
    assert session.closed is False


# ---------------------------------------------------------------------- time coverage
def test_month_window_full_month_has_expected_hours():
    window = xkdr.month_window(
        2025, 1, date(2025, 1, 1), date(2025, 1, 31),
        pd.Timestamp("2025-02-01 00:00"),
    )
    assert window is not None
    start, end, expected = window
    assert start == pd.Timestamp("2025-01-01")
    assert end == pd.Timestamp("2025-01-31 23:00")
    assert expected == 31 * 24


def test_month_window_leap_february():
    window = xkdr.month_window(
        2024, 2, date(2024, 2, 1), date(2024, 2, 29),
        pd.Timestamp("2024-03-01 00:00"),
    )
    assert window[2] == 29 * 24


def test_month_window_excludes_future_hours_in_current_month():
    window = xkdr.month_window(
        2025, 1, date(2025, 1, 1), date(2025, 1, 31),
        pd.Timestamp("2025-01-02 05:00"),
    )
    assert window[1] == pd.Timestamp("2025-01-02 05:00")
    assert window[2] == 30


def test_month_window_does_not_create_rows_for_month_outside_range():
    assert xkdr.month_window(
        2025, 2, date(2025, 1, 1), date(2025, 1, 31),
        pd.Timestamp("2025-02-01"),
    ) is None


def test_gap_statistics_no_gaps():
    idx = pd.date_range("2025-01-01 00:00", periods=24, freq="h")
    assert xkdr.gap_statistics(idx, idx[0], idx[-1]) == (0, 0)


def test_gap_statistics_interior_gap():
    full = pd.date_range("2025-01-01 00:00", periods=48, freq="h")
    observed = full.delete(range(10, 15))
    assert xkdr.gap_statistics(observed, full[0], full[-1]) == (5, 0)


def test_gap_statistics_counts_leading_and_trailing_gaps():
    full = pd.date_range("2025-01-01 00:00", "2025-01-31 23:00", freq="h")
    observed = full[48:-30]
    assert xkdr.gap_statistics(observed, full[0], full[-1]) == (48, 2)


def test_monthly_manifest_reports_missing_pollutant_as_zero_coverage():
    frame = pd.DataFrame({
        "parameter_name": ["PM2.5"] * 24,
        "collected_at": pd.date_range("2025-01-01", periods=24, freq="h"),
    })
    result = xkdr.build_monthly_manifest(
        frame, 2025, "ok", date(2025, 1, 1), date(2025, 1, 1)
    )
    pm10 = result[result["parameter"] == "PM10"].iloc[0]
    assert pm10["rows"] == 0
    assert pm10["unique_hours"] == 0
    assert pm10["coverage_pct"] == 0
    assert pm10["status"] == "empty"


def test_monthly_manifest_counts_duplicate_rows_separately():
    times = list(pd.date_range("2025-01-01", periods=24, freq="h"))
    times += times[:3]
    frame = pd.DataFrame({
        "parameter_name": ["PM2.5"] * len(times),
        "collected_at": times,
    })
    result = xkdr.build_monthly_manifest(
        frame, 2025, "ok", date(2025, 1, 1), date(2025, 1, 1)
    )
    pm25 = result[result["parameter"] == "PM2.5"].iloc[0]
    assert pm25["rows"] == 27
    assert pm25["unique_hours"] == 24
    assert pm25["duplicate_rows"] == 3


def test_monthly_manifest_failed_year_has_failed_status():
    result = xkdr.build_monthly_manifest(
        None, 2025, "failed", date(2025, 1, 1), date(2025, 12, 31)
    )
    assert len(result) == 24
    assert set(result["status"]) == {"failed"}
    assert (result["rows"] == 0).all()


# ---------------------------------------------------------------------- output files
def test_write_year_parquet_and_metadata_round_trip(tmp_path):
    frame, info, _ = _fetch([
        _row("PM2.5", "2025-01-01 00:00:00", "80"),
        _row("PM10", "2025-01-01 01:00:00", "150"),
    ])
    target = tmp_path / "2025" / "hourly_2025.parquet"
    parquet_path, metadata_path = xkdr.write_year(frame, target, info)

    saved = pd.read_parquet(parquet_path)
    assert len(saved) == 2
    assert set(saved["parameter_name"]) == {"PM2.5", "PM10"}
    assert metadata_path.exists()
    metadata = __import__("json").loads(metadata_path.read_text())
    assert metadata["source_station_id"] == STATION
    assert metadata["row_count"] == 2
    assert metadata["request"]["truncated"] is False
    assert not list(target.parent.glob("*.tmp"))


def test_write_year_metadata_records_duplicates_without_dropping_them(tmp_path):
    duplicate = _row()
    frame, info, _ = _fetch([duplicate, duplicate])
    target = tmp_path / "hourly_2025.parquet"
    xkdr.write_year(frame, target, info)

    metadata = __import__("json").loads(target.with_suffix(".meta.json").read_text())
    assert metadata["row_count"] == 2
    assert metadata["duplicate_station_parameter_timestamp_rows"] == 2
    assert len(pd.read_parquet(target)) == 2


# ---------------------------------------------------------------------- configuration
def test_api_key_is_not_required_for_offline_tests(monkeypatch):
    monkeypatch.delenv("AQI_API_KEY", raising=False)
    # Passing a fake session means fetch_measurements never constructs an
    # authenticated requests.Session or reads .env.
    frame, _, _ = _fetch()
    assert len(frame) == 1


def test_output_root_is_xkdr_and_station_specific():
    assert xkdr.RAW_ROOT.name == f"location_{STATION}"
    assert xkdr.RAW_ROOT.parent.name == "Xkdr"
