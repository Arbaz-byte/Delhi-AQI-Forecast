"""Do other Delhi XKDR stations have data after our extract ends?

Read-only with respect to data/raw: results go to data/checks/xkdr_stations/.
Uses the same API key and session as aqi.ingest.aqi_xkdr.
"""
from __future__ import annotations

import io
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from aqi.ingest import aqi_xkdr as xkdr  # noqa: E402

EXTRACT_END = pd.Timestamp("2026-11-08 22:00")   # last hour in the frozen export
CHECK_START = "2026-11-08"
CITY = "Delhi"
TOLERANCE = pd.Timedelta(hours=24)
OUT = ROOT / "data" / "checks" / "xkdr_stations"


def get(session, path: str, params=None):
    response = session.get(f"{xkdr.BASE_URL}{path}", params=params, timeout=xkdr.REQUEST_TIMEOUT)
    if not response.ok:
        raise RuntimeError(f"XKDR returned HTTP {response.status_code} for {path}: {response.text[:500]}")
    if str(response.headers.get("X-Truncated", "false")).strip().lower() in {"true", "1", "yes"}:
        raise RuntimeError(f"{path} was truncated; shorten the date range.")
    return response


def last_readings(frame: pd.DataFrame) -> pd.DataFrame:
    """Last non-null timestamp per station and pollutant."""
    valid = frame.dropna(subset=["value"]).copy()
    valid["collected_at"] = pd.to_datetime(valid["collected_at"])
    return (
        valid.groupby(["station_id", "parameter_name"])
        .collected_at.max()
        .unstack()
        .reindex(columns=xkdr.PARAMETERS)
    )


def verdict(
    last: pd.DataFrame,
    target: str = xkdr.STATION_ID,
    parameter: str = "PM2.5",
    check_end: str | None = None,
) -> str:
    check_end = check_end or datetime.now(xkdr.LOCAL_TZ).date().isoformat()
    if last.empty:
        return (
            f"NO DATA returned from {CHECK_START} through {check_end}; "
            "the query result alone cannot distinguish a provider cutoff from a request issue."
        )

    limit = EXTRACT_END + TOLERANCE
    column = last[parameter]
    others = column.drop(index=target, errors="ignore").dropna()
    ahead = int((others > limit).sum())
    note = f"{ahead} of {len(others)} other stations have {parameter} after {limit:%d %b %H:%M}."
    target_last = column.get(target)
    if pd.notna(target_last) and target_last > limit:
        return f"NEW DATA for {target}: last {parameter} is {target_last:%d %b %Y %H:%M}. {note}"
    if ahead > len(others) / 2:
        return f"STATION OUTAGE likely: most stations continue but {target} does not. {note}"
    if others.empty:
        return (
            f"UNCLEAR: no other Delhi station returned {parameter} to establish "
            "whether the stop is provider-wide."
        )
    if ahead == 0:
        return (
            f"PROVIDER-WIDE DATA STOP likely: no other Delhi station has {parameter} "
            f"after {limit:%d %b %H:%M}. This points to a shared feed/export cutoff, "
            f"not a confirmed root cause. {note}"
        )
    return f"UNCLEAR: only some stations continue. {note}"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    today = datetime.now(xkdr.LOCAL_TZ).date().isoformat()
    session = xkdr.make_session()
    try:
        meta = get(session, "/v1/meta").text
        stations = get(session, "/v1/stations", [("city", CITY), ("source", "cpcb_caaqm"), ("format", "csv")]).text
        params = [("city", CITY), ("source", "cpcb_caaqm")]
        params += [("parameter", p) for p in xkdr.PARAMETERS]
        params += [
            ("start", CHECK_START),
            ("end", today),
            ("agg", "raw"),
            ("format", "csv"),
        ]
        response = get(session, "/v1/measurements", params)
    finally:
        session.close()

    (OUT / "meta.json").write_text(meta, encoding="utf-8")
    (OUT / "stations.csv").write_text(stations, encoding="utf-8")

    frame = pd.read_csv(io.StringIO(response.text.lstrip("﻿")))
    expected = response.headers.get("X-Row-Count")
    if expected and int(expected) != len(frame):
        raise RuntimeError(f"X-Row-Count says {expected}, but CSV contains {len(frame)} rows.")
    last = last_readings(frame)
    last.to_csv(OUT / "last_reading_by_station.csv")

    print("XKDR export information (/v1/meta):")
    print(meta[:1200])
    print(f"\nMeasurement rows returned from {CHECK_START} through {today}: {len(frame)}")
    print(f"\nLast reading per {CITY} station from {CHECK_START} through {today} (IST):")
    print(last.sort_values("PM2.5", ascending=False).to_string())
    missing = sorted(set(pd.read_csv(io.StringIO(stations)).get("station_id", [])) - set(last.index))
    if missing:
        print(
            f"\nStations with no PM reading from {CHECK_START} through {today}: "
            f"{', '.join(map(str, missing))}"
        )
    print("\n" + verdict(last, check_end=today))
    print(f"Saved to {OUT}")


if __name__ == "__main__":
    main()
