"""Offline tests for src/aqi/check_xkdr_stations.py. No network, no API key."""
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src" / "aqi"))
import check_xkdr_stations as chk  # noqa: E402

LATE, EARLY = "2026-11-20 10:00:00", "2026-11-08 22:00:00"


def last_for(target, *others):
    ids = ["site_1420"] + [f"site_{i}" for i in range(len(others))]
    return pd.DataFrame({"PM2.5": pd.to_datetime([target, *others])}, index=ids)


@pytest.mark.parametrize("target, others, start", [
    (LATE, [LATE, LATE], "NEW DATA"),
    (EARLY, [LATE, LATE, EARLY], "STATION OUTAGE"),
    (EARLY, [EARLY, EARLY], "PROVIDER-WIDE DATA STOP"),
    (EARLY, [LATE, EARLY, EARLY], "UNCLEAR"),
])
def test_verdict(target, others, start):
    assert chk.verdict(last_for(target, *others)).startswith(start)


def test_target_absent_from_response_is_not_new_data():
    last = last_for(EARLY, LATE, LATE).drop(index="site_1420")
    assert chk.verdict(last).startswith("STATION OUTAGE")


def test_verdict_without_comparison_stations_is_unclear():
    assert chk.verdict(last_for(EARLY)).startswith("UNCLEAR")


def test_last_readings_ignores_null_values():
    frame = pd.DataFrame({"station_id": ["a", "a"], "parameter_name": ["PM2.5", "PM2.5"],
                          "collected_at": [EARLY, LATE], "value": [5.0, None]})
    assert chk.last_readings(frame).loc["a", "PM2.5"] == pd.Timestamp(EARLY)


def test_default_output_is_in_repository_data_directory():
    assert chk.OUT == PROJECT_ROOT / "data" / "checks" / "xkdr_stations"


class Response:
    def __init__(self, text, headers=None, ok=True):
        self.text, self.headers, self.ok, self.status_code = text, headers or {}, ok, 200 if ok else 403


class Session:
    def __init__(self):
        self.paths = []
        self.measurement_params = None

    def get(self, url, params=None, timeout=None):
        path = url.replace(chk.xkdr.BASE_URL, "")
        self.paths.append(path)
        if path == "/v1/meta":
            return Response('{"export": "x"}')
        if path == "/v1/stations":
            return Response("station_id\nsite_1420\nsite_1\nsite_2\n")
        self.measurement_params = params
        csv = ("station_id,parameter_name,collected_at,value\n"
               f"site_1420,PM2.5,{EARLY},1\nsite_1,PM2.5,{LATE},2\n")
        return Response(csv, {"X-Row-Count": "2"})

    def close(self):
        pass


def test_main_end_to_end(monkeypatch, tmp_path, capsys):
    session = Session()
    monkeypatch.setattr(chk, "OUT", tmp_path)
    monkeypatch.setattr(chk.xkdr, "make_session", lambda: session)
    chk.main()
    out = capsys.readouterr().out
    assert "STATION OUTAGE" in out and "site_2" in out
    assert ("start", chk.CHECK_START) in session.measurement_params
    today = datetime.now(chk.xkdr.LOCAL_TZ).date().isoformat()
    assert ("end", today) in session.measurement_params
    assert (tmp_path / "last_reading_by_station.csv").exists()


def test_last_readings_empty_frame_keeps_parameter_columns():
    frame = pd.DataFrame(columns=["station_id", "parameter_name", "collected_at", "value"])
    last = chk.last_readings(frame)
    assert last.empty
    assert last.columns.tolist() == list(chk.xkdr.PARAMETERS)


def test_empty_readings_have_explicit_verdict():
    empty = pd.DataFrame(columns=chk.xkdr.PARAMETERS)
    assert chk.verdict(empty).startswith("NO DATA returned")


def test_truncated_response_is_refused():
    class Truncated:
        def get(self, *a, **k):
            return Response("", {"X-Truncated": "true"})

    with pytest.raises(RuntimeError, match="truncated"):
        chk.get(Truncated(), "/v1/measurements")
