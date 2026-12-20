
"""Offline tests for aqi.ingest.xkdr_weather.

No network calls and no real XKDR API key are used.

Run from the repository root:
    python -m pytest tests/test_xkdr_weather.py -v
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aqi.ingest import xkdr_weather as xw  # noqa: E402

STATION = xw.STATION_ID


def _row(parameter="WS", collected_at="2025-01-01 00:00:00", value="1.5",
         station_id=STATION, source="cpcb_caaqm", unit="m/s"):
    return {"station_id": station_id, "parameter_name": parameter, "unit": unit,
            "collected_at": collected_at, "value": value, "source": source}


def _csv(rows):
    return pd.DataFrame(rows).to_csv(index=False)


class FakeResponse:
    def __init__(self, text, status_code=200, headers=None):
        self.text = text
        self.status_code = status_code
        self.headers = headers if headers is not None else {"X-Row-Count": "1", "X-Truncated": "false"}

    @property
    def ok(self):
        return 200 <= self.status_code < 400


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []
        self.closed = False

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return self.response

    def close(self):
        self.closed = True


def _fetch(rows=None, *, start="2025-01-01", end="2025-01-01", headers=None, parameters=xw.WEATHER_PARAMETERS):
    rows = rows if rows is not None else [_row()]
    response = FakeResponse(_csv(rows), headers=headers or {
        "X-Row-Count": str(len(rows)), "X-Truncated": "false", "Content-Type": "text/csv"})
    session = FakeSession(response)
    frame, info = xw.fetch_weather(start, end, session=session, parameters=parameters)
    return frame, info, session


# ------------------------------------------------------------------------- request
def test_request_uses_station_all_weather_codes_and_raw_csv():
    _, info, session = _fetch([_row("WS"), _row("AT", unit="°C")])
    call = session.calls[0]
    assert call["url"].endswith("/v1/measurements")
    assert call["timeout"] == xw.REQUEST_TIMEOUT
    assert call["params"] == (
        [("station", STATION)] + [("parameter", c) for c in xw.WEATHER_PARAMETERS]
        + [("start", "2025-01-01"), ("end", "2025-01-01"), ("agg", "raw"), ("format", "csv")])
    assert info["parameters_requested"] == list(xw.WEATHER_PARAMETERS)


def test_pm_parameters_are_not_requested():
    assert "PM2.5" not in xw.WEATHER_PARAMETERS and "PM10" not in xw.WEATHER_PARAMETERS


def test_source_columns_preserved_and_utc_added():
    frame, _, _ = _fetch([_row("SR", "2025-01-01 12:30:00", "640", unit="W/mt2")])
    assert frame.loc[0, "value"] == 640
    assert frame.loc[0, "unit"] == "W/mt2"
    assert frame.loc[0, "collected_at"] == pd.Timestamp("2025-01-01 12:30:00")
    assert str(frame.loc[0, "collected_at_utc"]) == "2025-01-01 07:00:00+00:00"


def test_sorted_by_parameter_then_time_and_duplicates_kept():
    row = _row("WS", "2025-01-01 01:00:00")
    frame, _, _ = _fetch([row, _row("AT", "2025-01-01 00:00:00", unit="°C"), row])
    assert list(frame["parameter_name"]) == ["AT", "WS", "WS"]
    assert len(frame) == 3


def test_values_are_not_converted_or_filled():
    frame, _, _ = _fetch([_row("WS", value="not-a-number"), _row("WS", "2025-01-01 01:00:00", "-9999")])
    assert pd.isna(frame.loc[0, "value"])
    assert frame.loc[1, "value"] == -9999


# ------------------------------------------------------------------------- validation
@pytest.mark.parametrize("rows, match", [
    ([_row(station_id="other")], "Unexpected station IDs"),
    ([_row(source="other_network")], "Unexpected source network"),
    ([_row(parameter="PM2.5")], "Unexpected parameters"),
    ([_row(collected_at="not-a-date")], "unparseable"),
    ([_row(collected_at="2025-01-02 00:00:00")], "outside the requested"),
])
def test_bad_responses_are_rejected(rows, match):
    with pytest.raises((ValueError, RuntimeError), match=match):
        _fetch(rows)


def test_missing_columns_truncation_and_row_count_are_rejected():
    with pytest.raises(RuntimeError, match="missing columns"):
        xw.fetch_weather("2025-01-01", "2025-01-01", session=FakeSession(
            FakeResponse("station_id,parameter_name,collected_at,value\nsite_1420,WS,2025-01-01,1\n")))
    with pytest.raises(RuntimeError, match="truncated"):
        xw.fetch_weather("2025-01-01", "2025-01-01", session=FakeSession(
            FakeResponse(_csv([_row()]), headers={"X-Row-Count": "1", "X-Truncated": "true"})))
    with pytest.raises(RuntimeError, match="CSV contains 1 rows"):
        xw.fetch_weather("2025-01-01", "2025-01-01", session=FakeSession(
            FakeResponse(_csv([_row()]), headers={"X-Row-Count": "2", "X-Truncated": "false"})))


def test_http_error_empty_body_and_reversed_dates():
    with pytest.raises(RuntimeError, match="HTTP 403"):
        xw.fetch_weather("2025-01-01", "2025-01-01", session=FakeSession(FakeResponse("denied", 403)))
    with pytest.raises(LookupError):
        xw.fetch_weather("2025-01-01", "2025-01-01", session=FakeSession(
            FakeResponse("station_id,parameter_name,unit,collected_at,value,source\n", headers={"X-Row-Count": "0"})))
    with pytest.raises(ValueError, match="on or after"):
        xw.fetch_weather("2025-02-01", "2025-01-01", session=FakeSession(FakeResponse(_csv([_row()]))))


def test_injected_session_is_not_closed():
    assert _fetch()[2].closed is False


# ------------------------------------------------------------------------- units and missing parameters
def test_units_are_recorded_from_the_response():
    _, info, _ = _fetch([_row("WS", unit="m/s"), _row("AT", unit="°C"), _row("RH", unit="%")])
    assert info["units_by_parameter"] == {"AT": ["°C"], "RH": ["%"], "WS": ["m/s"]}
    assert info["units_consistent"] is True


def test_mixed_units_within_a_parameter_are_flagged_not_converted():
    frame, info, _ = _fetch([_row("WS", unit="m/s"), _row("WS", "2025-01-01 01:00:00", "5.4", unit="km/h")])
    assert info["units_consistent"] is False
    assert info["units_by_parameter"]["WS"] == ["km/h", "m/s"]
    assert list(frame["value"]) == [1.5, 5.4]


def test_parameter_absent_from_a_year_is_recorded_not_an_error():
    _, info, _ = _fetch([_row("WS"), _row("AT", unit="°C")])
    assert info["parameters_missing"] == sorted(set(xw.WEATHER_PARAMETERS) - {"WS", "AT"})


# ------------------------------------------------------------------------- manifests
def test_monthly_manifest_has_one_row_per_parameter_and_reports_missing_as_zero():
    frame = pd.DataFrame({"parameter_name": ["WS"] * 24,
                          "collected_at": pd.date_range("2025-01-01", periods=24, freq="h")})
    out = xw.build_monthly_manifest(frame, 2025, "ok", date(2025, 1, 1), date(2025, 1, 1))
    assert set(out["parameter"]) == set(xw.WEATHER_PARAMETERS) and len(out) == len(xw.WEATHER_PARAMETERS)
    assert out.set_index("parameter").loc["WS", "coverage_pct"] == 100
    sr = out.set_index("parameter").loc["SR"]
    assert (sr["rows"], sr["unique_hours"], sr["status"]) == (0, 0, "empty")


def test_monthly_manifest_counts_duplicates_and_failed_status():
    times = list(pd.date_range("2025-01-01", periods=24, freq="h")) + [pd.Timestamp("2025-01-01")] * 2
    frame = pd.DataFrame({"parameter_name": ["WS"] * len(times), "collected_at": times})
    ws = xw.build_monthly_manifest(frame, 2025, "ok", date(2025, 1, 1), date(2025, 1, 1)).set_index("parameter").loc["WS"]
    assert (ws["rows"], ws["unique_hours"], ws["duplicate_rows"]) == (26, 24, 2)
    failed = xw.build_monthly_manifest(None, 2025, "failed", date(2025, 1, 1), date(2025, 12, 31))
    assert len(failed) == 12 * len(xw.WEATHER_PARAMETERS) and set(failed["status"]) == {"failed"}


# ------------------------------------------------------------------------- output files
def test_write_year_round_trip_and_metadata(tmp_path):
    frame, info, _ = _fetch([_row("WS"), _row("AT", unit="°C", value="20")])
    target = tmp_path / "2025" / "hourly_weather_2025.parquet"
    parquet, meta = xw.write_year(frame, target, info)
    assert len(pd.read_parquet(parquet)) == 2
    data = json.loads(meta.read_text())
    assert data["source_station_id"] == STATION and data["row_count"] == 2
    assert data["units_by_parameter"] == {"AT": ["°C"], "WS": ["m/s"]}
    assert "unit conversion" in data["data_handling"]
    assert not list(target.parent.glob("*.tmp"))


# ------------------------------------------------------------------------- parameter catalogue
def test_catalogue_is_saved_and_missing_codes_reported(tmp_path):
    text = "code,name\n" + "\n".join(f"{c},x" for c in xw.WEATHER_PARAMETERS if c != "SR") + "\n"
    missing = xw.check_parameters(FakeSession(FakeResponse(text)), tmp_path)
    assert missing == ["SR"]
    assert (tmp_path / "parameters_catalogue.csv").exists()


def test_failed_catalogue_request_does_not_stop_the_fetch(tmp_path, capsys):
    assert xw.check_parameters(FakeSession(FakeResponse("nope", 500)), tmp_path) is None
    assert "WARNING" in capsys.readouterr().out


# ------------------------------------------------------------------------- driver
class Recorder:
    """Stands in for fetch_weather and counts the calls."""

    def __init__(self, fail_years=()):
        self.calls, self.fail_years = [], set(fail_years)

    def __call__(self, start, end, session=None, parameters=xw.WEATHER_PARAMETERS):
        self.calls.append((start, end))
        if int(start[:4]) in self.fail_years:
            raise RuntimeError("boom")
        t = pd.date_range(start, pd.Timestamp(end) + pd.Timedelta(hours=23), freq="h")
        frame = pd.DataFrame({"station_id": STATION, "parameter_name": "WS", "unit": "m/s",
                              "collected_at": t, "value": 1.0})
        frame["collected_at_utc"] = frame["collected_at"].dt.tz_localize("Asia/Kolkata").dt.tz_convert("UTC")
        return frame, {"server_row_count": len(frame), "truncated": False, "units_by_parameter": {"WS": ["m/s"]},
                       "units_consistent": True, "parameters_missing": sorted(set(xw.WEATHER_PARAMETERS) - {"WS"})}


@pytest.fixture
def rec(monkeypatch):
    r = Recorder()
    monkeypatch.setattr(xw, "fetch_weather", r)
    monkeypatch.setattr(xw, "make_session", lambda: FakeSession(None))
    return r


def run(tmp_path, first, last, **kw):
    return xw.fetch_years(date.fromisoformat(first), date.fromisoformat(last), tmp_path, preflight=False, **kw)


def test_fetch_years_writes_files_and_both_manifests(rec, tmp_path):
    out = run(tmp_path, "2024-12-30", "2025-01-02")
    assert list(out["year"]) == [2024, 2025] and set(out["status"]) == {"ok"}
    assert (tmp_path / "2024" / "hourly_weather_2024.parquet").exists()
    assert (tmp_path / "2025" / "hourly_weather_2025.meta.json").exists()
    monthly = pd.read_csv(tmp_path / "fetch_manifest_monthly.csv")
    assert set(monthly["year"]) == {2024, 2025}
    assert pd.read_csv(tmp_path / "fetch_manifest.csv").loc[0, "units"] == "WS:m/s"


def test_completed_years_are_skipped_and_force_refetches(rec, tmp_path):
    run(tmp_path, "2025-01-01", "2025-01-03")
    run(tmp_path, "2025-01-01", "2025-01-03")
    assert len(rec.calls) == 1
    run(tmp_path, "2025-01-01", "2025-01-03", force=True)
    assert len(rec.calls) == 2


def test_wider_range_replaces_a_narrower_file(rec, tmp_path):
    run(tmp_path, "2025-01-05", "2025-01-06")
    run(tmp_path, "2025-01-01", "2025-01-10")
    saved = pd.read_parquet(tmp_path / "2025" / "hourly_weather_2025.parquet")
    assert saved["collected_at"].min() == pd.Timestamp("2025-01-01") and len(rec.calls) == 2


def test_narrower_range_cannot_replace_existing_data(rec, tmp_path):
    run(tmp_path, "2025-01-01", "2025-01-10")
    before = (tmp_path / "2025" / "hourly_weather_2025.parquet").read_bytes()
    with pytest.raises(RuntimeError, match="would replace it"):
        run(tmp_path, "2025-01-03", "2025-01-04", force=True)
    with pytest.raises(RuntimeError, match="would replace it"):
        run(tmp_path, "2025-01-05", "2025-01-20")          # shifted range would drop 1-4 Jan
    assert len(rec.calls) == 1                            # refused before any request
    assert (tmp_path / "2025" / "hourly_weather_2025.parquet").read_bytes() == before


def test_allow_narrower_is_an_explicit_override(rec, tmp_path):
    run(tmp_path, "2025-01-01", "2025-01-10")
    run(tmp_path, "2025-01-03", "2025-01-04", force=True, allow_narrower=True)
    saved = pd.read_parquet(tmp_path / "2025" / "hourly_weather_2025.parquet")
    assert saved["collected_at"].min() == pd.Timestamp("2025-01-03")


def test_failed_year_is_recorded_and_other_years_continue(monkeypatch, tmp_path):
    r = Recorder(fail_years=[2024])
    monkeypatch.setattr(xw, "fetch_weather", r)
    monkeypatch.setattr(xw, "make_session", lambda: FakeSession(None))
    out = run(tmp_path, "2024-12-30", "2025-01-02").set_index("year")
    assert out.loc[2024, "status"] == "failed" and "boom" in out.loc[2024, "message"]
    assert out.loc[2025, "status"] == "ok"
    assert not (tmp_path / "2024" / "hourly_weather_2024.parquet").exists()
    # a failed year is retried on the next run
    r.fail_years.clear()
    run(tmp_path, "2024-12-30", "2025-01-02")
    assert (tmp_path / "2024" / "hourly_weather_2024.parquet").exists()


def test_reversed_range_is_rejected(rec, tmp_path):
    with pytest.raises(ValueError):
        run(tmp_path, "2025-02-01", "2025-01-01")


# ------------------------------------------------------------------------- configuration
def test_output_folder_is_separate_from_pm_data():
    assert xw.RAW_ROOT.name == f"location_{STATION}"
    assert xw.RAW_ROOT.parent.name == "XkdrWeather"
    assert xw.RAW_ROOT != xw.xkdr.RAW_ROOT


def test_default_range_matches_the_frozen_pm_export():
    assert (xw.START_DATE, xw.END_DATE) == ("2018-01-01", "2026-11-08")


def test_api_key_is_not_needed_offline(monkeypatch):
    monkeypatch.delenv("AQI_API_KEY", raising=False)
    assert len(_fetch()[0]) == 1
