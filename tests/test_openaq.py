"""Offline tests for aqi.ingest.openaq - no network, no real API key.

Run from the project root:  python -m pytest tests/test_openaq.py -v
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src.aqi.ingest import openaq as oq  # noqa: E402

IST = oq.LOCAL_TIMEZONE


# --------------------------------------------------------------------------- helpers
class FakeResponse:
    def __init__(self, results, status=200):
        self.status_code = status
        self.headers = {}
        self._results = results

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return {"results": self._results}


def _hour(utc_dt: datetime) -> dict:
    local = utc_dt.astimezone(IST)
    end = utc_dt + pd.Timedelta(hours=1)
    return {
        "value": 100.0,
        "parameter": {"units": "µg/m³"},
        "period": {
            "datetimeFrom": {"utc": utc_dt.isoformat().replace("+00:00", "Z"), "local": local.isoformat()},
            "datetimeTo": {"utc": end.isoformat().replace("+00:00", "Z"), "local": end.astimezone(IST).isoformat()},
        },
    }


class FakeSession:
    """Serves /locations, /sensors/<id> and /sensors/<id>/hours from memory."""

    def __init__(self, locations, hours_by_sensor, details=None):
        self.locations = locations
        self.hours_by_sensor = hours_by_sensor
        self.details = details or {}
        self.headers = {}
        self.calls: list[str] = []
        self.closed = False

    def get(self, url, params=None, timeout=None):
        endpoint = url.split("/v3/")[1]
        self.calls.append(endpoint)
        page = params["page"]
        limit = params["limit"]
        if endpoint == "locations":
            data = self.locations
        elif endpoint.endswith("/hours"):
            sid = int(endpoint.split("/")[1])
            data = self.hours_by_sensor.get(sid, [])
        else:
            sid = int(endpoint.split("/")[1])
            data = [self.details.get(sid, {"id": sid})]
        return FakeResponse(data[(page - 1) * limit : page * limit])

    def close(self):
        self.closed = True


def _sensor(sid, name, with_dates=True):
    s = {"id": sid, "parameter": {"name": name, "units": "µg/m³"}}
    if with_dates:
        s["datetimeFirst"] = {"utc": "2018-12-14T18:30:00Z", "local": "2018-12-15T00:00:00+05:30"}
        s["datetimeLast"] = {"utc": "2026-12-01T00:00:00Z", "local": "2026-12-01T05:30:00+05:30"}
    return s


def _location(lid, sensors, name=None):
    return {
        "id": lid,
        "name": name or f"Loc {lid}",
        "coordinates": {"latitude": 28.7, "longitude": 77.18},
        "sensors": sensors,
    }


def _ist_hours(start_local: str, n: int, skip: set[int] = frozenset()):
    """n consecutive hourly rows beginning at an IST wall time; skip = offsets to drop."""
    t0 = pd.Timestamp(start_local, tz=IST).tz_convert("UTC").to_pydatetime()
    return [_hour(t0 + pd.Timedelta(hours=i)) for i in range(n) if i not in skip]


def _frame(param, start_local, n, skip=frozenset(), sensor_id=1):
    rows = _ist_hours(start_local, n, skip)
    return pd.DataFrame(
        {
            "timestamp_utc": [pd.Timestamp(r["period"]["datetimeFrom"]["utc"]) for r in rows],
            "parameter": param,
            "sensor_id": sensor_id,
        }
    )


@pytest.fixture(autouse=True)
def _no_sleep_and_key(monkeypatch):
    monkeypatch.setattr(oq, "REQUEST_PAUSE_SECONDS", 0)
    monkeypatch.setattr(oq, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("OPEN_AQ_KEY", "test-key")
    monkeypatch.setattr(oq, "LOCATION_IDS", (8917,))
    monkeypatch.setattr(oq, "PARAMETERS", {"pm25", "pm10"})


# --------------------------------------------------------------------------- _gap_stats
def test_gap_stats_no_gaps():
    idx = pd.date_range("2025-01-01 00:00", periods=24, freq="h")
    assert oq._gap_stats(idx, idx[0], idx[-1]) == (0, 0)


def test_gap_stats_interior_gap():
    idx = pd.date_range("2025-01-01 00:00", periods=48, freq="h").delete(range(10, 15))  # 5 missing
    assert oq._gap_stats(idx, idx[0], idx[-1]) == (5, 0)


def test_gap_stats_counts_leading_and_trailing_gaps():
    full = pd.date_range("2025-01-01 00:00", "2025-01-31 23:00", freq="h")
    idx = full[48:-30]  # 48 h missing at start, 30 h at end
    longest, over_24 = oq._gap_stats(idx, full[0], full[-1])
    assert (longest, over_24) == (48, 2)


def test_gap_stats_empty_window_is_one_big_gap():
    start, end = pd.Timestamp("2025-02-01"), pd.Timestamp("2025-02-28 23:00")
    assert oq._gap_stats(pd.DatetimeIndex([]), start, end) == (28 * 24, 1)


# --------------------------------------------------------------------------- monthly manifest
NOW = pd.Timestamp("2026-12-07 14:30")


def test_monthly_manifest_full_coverage_has_zero_gap_and_100pct():
    frame = _frame("pm25", "2025-01-01 00:00", 31 * 24)
    out = oq._build_monthly_manifest(frame, 2025, "ok", date(2025, 1, 1), date(2025, 1, 31), now=NOW)
    row = out[(out["month"] == 1) & (out["parameter"] == "pm25")].iloc[0]
    assert row["rows"] == 744 and row["calendar_hours"] == 744
    assert row["coverage_pct"] == 100.0
    assert row["longest_gap_h"] == 0 and row["gaps_gt_24h"] == 0
    assert row["first_utc"] == "2024-12-31T18:30:00+00:00"
    assert row["status"] == "ok"


def test_monthly_manifest_only_reports_requested_months():
    frame = _frame("pm25", "2018-12-15 00:00", 17 * 24)
    out = oq._build_monthly_manifest(frame, 2018, "ok", date(2018, 12, 1), date(2018, 12, 31), now=NOW)
    assert set(out["month"]) == {12}  # not Jan-Nov


def test_monthly_manifest_partial_first_month_counts_leading_gap():
    # requested from 1 Dec, data only from 15 Dec -> 14 days missing at start
    frame = _frame("pm25", "2018-12-15 00:00", 17 * 24)
    out = oq._build_monthly_manifest(frame, 2018, "ok", date(2018, 12, 1), date(2018, 12, 31), now=NOW)
    row = out[out["parameter"] == "pm25"].iloc[0]
    assert row["longest_gap_h"] == 14 * 24
    assert row["gaps_gt_24h"] == 1
    assert row["coverage_pct"] == round(100 * 17 * 24 / (31 * 24), 1)


def test_monthly_manifest_current_month_not_penalised_for_future_hours():
    now = pd.Timestamp("2026-12-07 14:30")  # last complete hour = 13:00 on 7 Dec
    frame = _frame("pm25", "2026-12-01 00:00", 6 * 24 + 14)  # 1 Dec 00:00 .. 7 Dec 13:00
    out = oq._build_monthly_manifest(frame, 2026, "ok", date(2026, 12, 1), date(2026, 12, 7), now=now)
    row = out[out["parameter"] == "pm25"].iloc[0]
    assert row["calendar_hours"] == 6 * 24 + 14
    assert row["coverage_pct"] == 100.0 and row["longest_gap_h"] == 0


def test_monthly_manifest_missing_parameter_gets_empty_rows():
    frame = _frame("pm25", "2025-03-01 00:00", 31 * 24)
    out = oq._build_monthly_manifest(frame, 2025, "ok", date(2025, 3, 1), date(2025, 3, 31), now=NOW)
    pm10 = out[out["parameter"] == "pm10"].iloc[0]
    assert pm10["rows"] == 0 and pm10["status"] == "empty" and pm10["coverage_pct"] == 0.0
    assert pm10["longest_gap_h"] == 744 and pd.isna(pm10["first_utc"])


def test_monthly_manifest_month_with_no_data_is_empty_not_ok():
    frame = _frame("pm25", "2025-01-01 00:00", 31 * 24)
    out = oq._build_monthly_manifest(frame, 2025, "ok", date(2025, 1, 1), date(2025, 2, 28), now=NOW)
    feb = out[(out["month"] == 2) & (out["parameter"] == "pm25")].iloc[0]
    assert feb["rows"] == 0 and feb["status"] == "empty"


def test_monthly_manifest_failed_year_has_zero_rows_with_failed_status():
    out = oq._build_monthly_manifest(None, 2025, "failed", date(2025, 1, 1), date(2025, 12, 31), now=NOW)
    assert len(out) == 12 * 2  # 12 months x (pm25, pm10)
    assert (out["rows"] == 0).all() and (out["status"] == "failed").all()
    assert list(out.columns) == oq.MONTHLY_MANIFEST_COLUMNS


def test_monthly_manifest_duplicate_hours_are_not_double_counted():
    frame = _frame("pm25", "2025-01-01 00:00", 24)
    frame = pd.concat([frame, frame], ignore_index=True)
    out = oq._build_monthly_manifest(frame, 2025, "ok", date(2025, 1, 1), date(2025, 1, 1), now=NOW)
    assert out[out["parameter"] == "pm25"].iloc[0]["rows"] == 24


def test_monthly_manifest_leap_february():
    frame = _frame("pm25", "2024-02-01 00:00", 29 * 24)
    out = oq._build_monthly_manifest(frame, 2024, "ok", date(2024, 2, 1), date(2024, 2, 29), now=NOW)
    row = out[out["parameter"] == "pm25"].iloc[0]
    assert row["calendar_hours"] == 29 * 24 and row["coverage_pct"] == 100.0


def test_monthly_manifest_multiple_sensors_listed():
    a = _frame("pm25", "2025-01-01 00:00", 24, sensor_id=11)
    b = _frame("pm25", "2025-01-01 00:00", 24, sensor_id=12)
    out = oq._build_monthly_manifest(pd.concat([a, b]), 2025, "ok", date(2025, 1, 1), date(2025, 1, 1), now=NOW)
    assert out[out["parameter"] == "pm25"].iloc[0]["sensors"] == "11,12"


# --------------------------------------------------------------------------- fetch_hourly
def _session_for(start_local="2025-01-01 00:00", n=48):
    locations = [
        _location(8917, [_sensor(1, "pm25"), _sensor(2, "pm10"), _sensor(3, "no2")]),
        _location(999, [_sensor(7, "pm25", with_dates=False)]),
    ]
    hours = {1: _ist_hours(start_local, n), 2: _ist_hours(start_local, n), 7: _ist_hours(start_local, n)}
    return FakeSession(locations, hours)


def test_fetch_hourly_downloads_only_selected_location_and_parameters():
    session = _session_for()
    frame = oq.fetch_hourly(session=session, start_date="2025-01-01", end_date="2025-01-02")
    assert set(frame["parameter"]) == {"pm25", "pm10"}
    assert set(frame["location_id"]) == {8917}
    assert "sensors/7/hours" not in session.calls and "sensors/3/hours" not in session.calls
    assert len(frame) == 96


def test_fetch_hourly_skips_detail_calls_for_unselected_locations():
    session = _session_for()
    oq.fetch_hourly(session=session, start_date="2025-01-01", end_date="2025-01-02")
    assert "sensors/7" not in session.calls  # sensor 7 has no dates but is not downloaded


def test_fetch_hourly_still_lists_other_locations_in_metadata():
    frame = oq.fetch_hourly(session=_session_for(), start_date="2025-01-01", end_date="2025-01-02")
    assert {loc["id"] for loc in frame.attrs["locations"]} == {8917, 999}
    assert {s["sensor"]["id"] for s in frame.attrs["sensors"]} == {1, 2, 7}


def test_fetch_hourly_fetches_details_when_selected_sensor_lacks_dates():
    locations = [_location(8917, [_sensor(1, "pm25", with_dates=False)])]
    detail = _sensor(1, "pm25")
    session = FakeSession(locations, {1: _ist_hours("2025-01-01 00:00", 24)}, details={1: detail})
    frame = oq.fetch_hourly(session=session, start_date="2025-01-01", end_date="2025-01-01")
    assert "sensors/1" in session.calls
    assert frame["sensor_first_utc"].notna().all()


def test_fetch_hourly_trims_rows_outside_requested_local_dates():
    # API returns 1 Jan 00:00 IST - 3 Jan 00:00 IST, we only asked for 1-2 Jan
    session = FakeSession([_location(8917, [_sensor(1, "pm25")])], {1: _ist_hours("2025-01-01 00:00", 49)})
    frame = oq.fetch_hourly(session=session, start_date="2025-01-01", end_date="2025-01-02")
    local = frame["timestamp_utc"].dt.tz_convert(IST)
    assert len(frame) == 48
    assert local.min().isoformat().startswith("2025-01-01T00:00")
    assert local.max().isoformat().startswith("2025-01-02T23:00")  # last hour kept


def test_fetch_hourly_drops_duplicate_sensor_hours():
    rows = _ist_hours("2025-01-01 00:00", 24)
    session = FakeSession([_location(8917, [_sensor(1, "pm25")])], {1: rows + rows})
    frame = oq.fetch_hourly(session=session, start_date="2025-01-01", end_date="2025-01-01")
    assert len(frame) == 24


def test_fetch_hourly_window_ends_at_next_local_midnight():
    frame = oq.fetch_hourly(session=_session_for(), start_date="2025-01-01", end_date="2025-01-02")
    assert frame.attrs["window_start_utc"].startswith("2024-12-31T18:30:00")
    assert frame.attrs["window_end_utc"].startswith("2025-01-02T18:30:00")


def test_fetch_hourly_paginates():
    n = oq.PAGE_SIZE + 5
    session = FakeSession([_location(8917, [_sensor(1, "pm25")])], {1: _ist_hours("2025-01-01 00:00", n)})
    frame = oq.fetch_hourly(session=session, start_date="2025-01-01", end_date="2025-03-01")
    assert len(frame) == n
    assert session.calls.count("sensors/1/hours") == 2


def test_fetch_hourly_input_validation(monkeypatch):
    with pytest.raises(ValueError):
        oq.fetch_hourly(session=_session_for(), start_date="01-01-2025", end_date="2025-01-02")
    with pytest.raises(ValueError):
        oq.fetch_hourly(session=_session_for(), start_date="2025-02-01", end_date="2025-01-01")
    with pytest.raises(ValueError):
        oq.fetch_hourly(session=_session_for(), radius_meters=0, start_date="2025-01-01", end_date="2025-01-02")
    monkeypatch.delenv("OPEN_AQ_KEY", raising=False)
    monkeypatch.delenv("OPENAQ_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPEN_AQ_KEY"):
        oq.fetch_hourly(session=_session_for(), start_date="2025-01-01", end_date="2025-01-02")


def test_fetch_hourly_no_locations_or_no_rows_raise_lookup_error():
    with pytest.raises(LookupError):
        oq.fetch_hourly(session=FakeSession([], {}), start_date="2025-01-01", end_date="2025-01-02")
    empty = FakeSession([_location(8917, [_sensor(1, "pm25")])], {1: []})
    with pytest.raises(LookupError):
        oq.fetch_hourly(session=empty, start_date="2025-01-01", end_date="2025-01-02")


def test_fetch_hourly_does_not_close_a_session_it_does_not_own():
    session = _session_for()
    oq.fetch_hourly(session=session, start_date="2025-01-01", end_date="2025-01-02")
    assert session.closed is False


# --------------------------------------------------------------------------- write_raw
def test_write_raw_round_trip_and_no_temp_files(tmp_path):
    frame = oq.fetch_hourly(session=_session_for(), start_date="2025-01-01", end_date="2025-01-02")
    target = tmp_path / "2025" / "hourly_2025.parquet"
    oq.write_raw(frame, target)
    assert len(pd.read_parquet(target)) == len(frame)
    assert target.with_suffix(".meta.json").exists()
    assert not list(target.parent.glob("*.tmp"))


# --------------------------------------------------------------------------- fetch_years
def _fake_fetch_factory(calls, fail_years=(), empty_years=()):
    def fetch(start_date, end_date):
        calls.append((start_date, end_date))
        year = int(start_date[:4])
        if year in fail_years:
            raise RuntimeError("boom")
        if year in empty_years:
            raise LookupError("nothing")
        first, last = date.fromisoformat(start_date), date.fromisoformat(end_date)
        n = ((last - first).days + 1) * 24
        frame = _frame("pm25", f"{start_date} 00:00", n)
        frame["sensor_id"] = 1
        return frame

    return fetch


def _fake_write(frame, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)


def test_fetch_years_writes_both_manifests(tmp_path):
    calls = []
    manifest = oq.fetch_years(
        date(2023, 11, 1), date(2024, 2, 29), tmp_path,
        fetch=_fake_fetch_factory(calls), write=_fake_write,
    )
    assert list(manifest["year"]) == [2023, 2024]
    assert (manifest["status"] == "ok").all()
    monthly = pd.read_csv(tmp_path / "fetch_manifest_monthly.csv")
    assert list(monthly.columns) == oq.MONTHLY_MANIFEST_COLUMNS
    # 2023: Nov+Dec, 2024: Jan+Feb -> 4 months x (pm25, pm10)
    assert len(monthly) == 8
    assert set(monthly["month"]) == {1, 2, 11, 12}
    pm25 = monthly[monthly["parameter"] == "pm25"]
    assert (pm25["coverage_pct"] == 100.0).all() and (pm25["longest_gap_h"] == 0).all()


def test_fetch_years_skips_finished_past_year_but_refetches_incomplete_one(tmp_path):
    calls = []
    fetch = _fake_fetch_factory(calls)
    oq.fetch_years(date(2023, 1, 1), date(2023, 12, 31), tmp_path, fetch=fetch, write=_fake_write)
    assert len(calls) == 1
    oq.fetch_years(date(2023, 1, 1), date(2023, 12, 31), tmp_path, fetch=fetch, write=_fake_write)
    assert len(calls) == 1  # skipped; monthly manifest carried forward
    assert len(pd.read_csv(tmp_path / "fetch_manifest_monthly.csv")) == 24
    # wider request for same year -> must refetch, not trust the old partial file
    oq.fetch_years(date(2022, 1, 1), date(2023, 12, 31), tmp_path, fetch=fetch, write=_fake_write)
    assert len(calls) == 2  # 2022 fetched, 2023 skipped (still complete)


def test_fetch_years_refetches_year_previously_fetched_only_partially(tmp_path):
    calls = []
    fetch = _fake_fetch_factory(calls)
    oq.fetch_years(date(2023, 1, 1), date(2023, 6, 30), tmp_path, fetch=fetch, write=_fake_write)
    oq.fetch_years(date(2023, 1, 1), date(2023, 12, 31), tmp_path, fetch=fetch, write=_fake_write)
    assert calls[-1] == ("2023-01-01", "2023-12-31")
    assert len(calls) == 2


def test_fetch_years_force_refetches(tmp_path):
    calls = []
    fetch = _fake_fetch_factory(calls)
    oq.fetch_years(date(2023, 1, 1), date(2023, 12, 31), tmp_path, fetch=fetch, write=_fake_write)
    oq.fetch_years(date(2023, 1, 1), date(2023, 12, 31), tmp_path, force=True, fetch=fetch, write=_fake_write)
    assert len(calls) == 2


def test_fetch_years_records_failure_and_empty_and_continues(tmp_path):
    calls = []
    manifest = oq.fetch_years(
        date(2021, 1, 1), date(2023, 12, 31), tmp_path,
        fetch=_fake_fetch_factory(calls, fail_years=(2021,), empty_years=(2022,)), write=_fake_write,
    )
    status = dict(zip(manifest["year"], manifest["status"]))
    assert status == {2021: "failed", 2022: "empty", 2023: "ok"}
    assert "boom" in manifest.loc[manifest["year"] == 2021, "message"].iloc[0]
    monthly = pd.read_csv(tmp_path / "fetch_manifest_monthly.csv")
    assert set(monthly[monthly["year"] == 2021]["status"]) == {"failed"}
    assert set(monthly[monthly["year"] == 2022]["status"]) == {"empty"}
    assert (monthly[monthly["year"] != 2023]["rows"] == 0).all()


def test_fetch_years_retries_failed_year_on_next_run(tmp_path):
    calls = []
    oq.fetch_years(date(2021, 1, 1), date(2021, 12, 31), tmp_path,
                   fetch=_fake_fetch_factory(calls, fail_years=(2021,)), write=_fake_write)
    manifest = oq.fetch_years(date(2021, 1, 1), date(2021, 12, 31), tmp_path,
                              fetch=_fake_fetch_factory(calls), write=_fake_write)
    assert len(calls) == 2 and manifest["status"].iloc[0] == "ok"
    monthly = pd.read_csv(tmp_path / "fetch_manifest_monthly.csv")
    assert "failed" not in set(monthly["status"])  # old failed rows replaced
    assert set(monthly[monthly["parameter"] == "pm25"]["status"]) == {"ok"}
    assert len(monthly) == 24  # no duplicates


def test_fetch_years_keeps_other_years_from_old_manifests(tmp_path):
    calls = []
    fetch = _fake_fetch_factory(calls)
    oq.fetch_years(date(2022, 1, 1), date(2022, 12, 31), tmp_path, fetch=fetch, write=_fake_write)
    manifest = oq.fetch_years(date(2023, 1, 1), date(2023, 12, 31), tmp_path, fetch=fetch, write=_fake_write)
    assert list(manifest["year"]) == [2022, 2023]
    assert set(pd.read_csv(tmp_path / "fetch_manifest_monthly.csv")["year"]) == {2022, 2023}


def test_fetch_years_current_year_is_always_refetched(tmp_path, monkeypatch):
    monkeypatch.setattr(oq, "_today_local", lambda: date(2026, 12, 7))
    calls = []
    fetch = _fake_fetch_factory(calls)
    for _ in range(2):
        oq.fetch_years(date(2026, 12, 1), date(2026, 12, 7), tmp_path, fetch=fetch, write=_fake_write)
    assert len(calls) == 2


def test_fetch_years_rejects_reversed_range(tmp_path):
    with pytest.raises(ValueError):
        oq.fetch_years(date(2024, 1, 1), date(2023, 1, 1), tmp_path)


def test_end_to_end_with_fake_session_writes_parquet_and_manifests(tmp_path):
    session = _session_for(start_local="2025-01-01 00:00", n=31 * 24)

    def fetch(start_date, end_date):
        return oq.fetch_hourly(session=session, start_date=start_date, end_date=end_date)

    manifest = oq.fetch_years(date(2025, 1, 1), date(2025, 1, 31), tmp_path, fetch=fetch)
    assert manifest["status"].iloc[0] == "ok"
    assert (tmp_path / "2025" / "hourly_2025.parquet").exists()
    assert (tmp_path / "2025" / "hourly_2025.meta.json").exists()
    monthly = pd.read_csv(tmp_path / "fetch_manifest_monthly.csv")
    assert len(monthly) == 2 and (monthly["coverage_pct"] == 100.0).all()