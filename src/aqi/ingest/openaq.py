"""Fetch hourly OpenAQ pollutant readings near Ashok Vihar, Delhi.

Set ``OPEN_AQ_KEY`` (or ``OPENAQ_API_KEY``) in the repository's ``.env`` file,
then run: ``python -m aqi.ingest.openaq`` (add ``--force`` to refetch finished years).
Edit ``START_DATE`` and ``END_DATE`` below to set the inclusive local date range.
Results are fetched and saved one calendar year at a time.
Only the locations in ``LOCATION_IDS`` have their hourly data downloaded; the
other nearby locations are still listed in the metadata sidecar.

This writes raw hourly concentrations, not a CPCB AQI: AQI calculation
requires pollutant-specific averaging windows and valid coverage. Each row
also includes the sensor's earliest and latest available observation times.
Fetch and location/sensor metadata are saved beside each Parquet file as
``*.meta.json``.

Two manifests are written next to the yearly folders:

* ``fetch_manifest.csv``         - one row per year (status, rows, sensors, ...).
* ``fetch_manifest_monthly.csv`` - one row per year/month/parameter with coverage
  and gap statistics, measured only over the requested date range (months or
  days outside the range, or still in the future, are not counted as missing).
"""

from __future__ import annotations

import calendar
import json
import os
import time as time_module
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

API_URL = "https://api.openaq.org/v3"
ASHOK_VIHAR_LAT = 28.695
ASHOK_VIHAR_LON = 77.181
SEARCH_RADIUS_METERS = 5_000
PAGE_SIZE = 1_000
MAX_PAGES = 100

# Local Time zone
LOCAL_TZ_NAME = "Asia/Kolkata"
LOCAL_TIMEZONE = ZoneInfo(LOCAL_TZ_NAME)


def _today_local() -> date:
    """Today's date in Ashok Vihar local time (not the machine's time zone)."""
    return datetime.now(LOCAL_TIMEZONE).date()


def _now_wall() -> pd.Timestamp:
    """Current naive IST wall-clock time (separate function so tests can patch it)."""
    return pd.Timestamp(datetime.now(LOCAL_TIMEZONE).replace(tzinfo=None))


# Edit these dates to choose the inclusive Ashok Vihar local-time range.
# Earliest PM2.5 record listed for location 8917 is 2018-12-15.
START_DATE = "2018-12-01"
END_DATE = _today_local().isoformat()

# OpenAQ location ids to download. 8917 = "Ashok Vihar, Delhi - DPCC" (CPCB feed).
# Set to None to download every location returned by the radius search.
LOCATION_IDS: tuple[int, ...] | None = (8917,)

# Parameters to fetch. None = every AQI parameter; restrict to reduce volume.
PARAMETERS: set[str] | None = {"pm25", "pm10"}

# The free tier allows 60 requests/minute; pause between calls to stay under it.
REQUEST_PAUSE_SECONDS = 1.1

AQI_PARAMETERS = {
    "pm25",
    "pm10",
    "no2",
    "so2",
    "co",
    "o3",
    "nh3",
    "pb",
}

PARAMETER_ALIASES = {
    "pm2.5": "pm25",
    "pm2_5": "pm25",
    "ozone": "o3",
    "lead": "pb",
}
RAW_DIR = Path(__file__).resolve().parents[3] / "data" / "raw" / "OpenAq"
OUTPUT_PATH = RAW_DIR / "ashok_vihar_hourly.parquet"

MANIFEST_COLUMNS = [
    "year", "requested_start", "requested_end", "status", "rows", "sensors",
    "first_utc", "last_utc", "fetched_at_utc", "message"
]

# Detailed monthly/parameter manifest columns for coverage gate (G3)
MONTHLY_MANIFEST_COLUMNS = [
    "year", "month", "parameter", "rows", "calendar_hours", "coverage_pct",
    "first_utc", "last_utc", "longest_gap_h", "gaps_gt_24h", "sensors", "status"
]

_ONE_HOUR = pd.Timedelta(hours=1)


def _expected_parameters() -> set[str]:
    """Parameters that should appear in the monthly manifest even when absent."""
    return set(PARAMETERS) if PARAMETERS else {"pm25", "pm10"}


def _gap_stats(
    wall_index: pd.DatetimeIndex,
    window_start: pd.Timestamp,
    window_end: pd.Timestamp,
) -> tuple[int, int]:
    """Return (longest_gap_h, gaps_gt_24h) of missing hours inside the window.
    
    ``wall_index`` must be a sorted, de-duplicated, hour-floored naive index lying
    inside ``[window_start, window_end]``. Gaps at the start and end of the window
    (before the first / after the last observation) are counted too.
    """
    points = (
        pd.DatetimeIndex([window_start - _ONE_HOUR])
        .append(wall_index)
        .append(pd.DatetimeIndex([window_end + _ONE_HOUR]))
    )
    steps = np.asarray((points[1:] - points[:-1]) / _ONE_HOUR, dtype=float)
    missing = np.rint(steps - 1).astype(int)
    return int(missing.max()), int((missing > 24).sum())


def _month_window(
    year: int,
    month: int,
    first_day: date,
    last_day: date,
    last_complete_hour: pd.Timestamp,
) -> tuple[pd.Timestamp, pd.Timestamp, int] | None:
    """Hour range of ``year-month`` that was actually requested (and has elapsed).

    Returns ``(first_hour, last_hour, calendar_hours)`` or ``None`` if the month
    does not overlap the requested range.
    """
    month_first = date(year, month, 1)
    month_last = date(year, month, calendar.monthrange(year, month)[1])
    lo, hi = max(month_first, first_day), min(month_last, last_day)
    if hi < lo:
        return None
    window_start = pd.Timestamp(lo)
    window_end = min(pd.Timestamp(hi) + pd.Timedelta(hours=23), last_complete_hour)
    if window_end < window_start:
        return None
    return window_start, window_end, int((window_end - window_start) / _ONE_HOUR) + 1


def _build_monthly_manifest(
    frame: pd.DataFrame | None,
    year: int,
    status: str,
    first_day: date | None = None,
    last_day: date | None = None,
    now: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Build per-month, per-parameter manifest rows for one year.

    Only months/hours inside the requested range (``first_day``..``last_day``,
    clipped to ``year`` and to hours that have already elapsed) are reported, so
    a partial year or the current month is not shown as missing data.
    ``frame=None`` (failed/empty fetch) produces zero-coverage rows for the
    expected parameters carrying ``status``.
    """
    year_first, year_last = date(year, 1, 1), date(year, 12, 31)
    first_day = max(first_day or year_first, year_first)
    last_day = min(last_day or year_last, year_last)
    now_wall = pd.Timestamp(now) if now is not None else _now_wall()
    last_complete_hour = now_wall.floor("h") - _ONE_HOUR

    if frame is not None and not frame.empty:
        wall = (
            pd.to_datetime(frame["timestamp_utc"], utc=True)
            .dt.tz_convert(LOCAL_TZ_NAME)
            .dt.tz_localize(None)
            .dt.floor("h")
        )
        data = pd.DataFrame(
            {
                "parameter": frame["parameter"].to_numpy(),
                "sensor_id": frame["sensor_id"].to_numpy(),
                "wall": wall.to_numpy(),
            }
        )
    else:
        data = pd.DataFrame(
            {"parameter": [], "sensor_id": [], "wall": pd.to_datetime([])}
        )

    parameters = sorted(set(data["parameter"]) | _expected_parameters())
    rows: list[dict[str, Any]] = []
    for parameter in parameters:
        subset = data[data["parameter"] == parameter]
        index = pd.DatetimeIndex(subset["wall"]).dropna().unique().sort_values()
        sensors = ",".join(sorted({str(s) for s in subset["sensor_id"]}))
        for month in range(1, 13):
            window = _month_window(year, month, first_day, last_day, last_complete_hour)
            if window is None:
                continue
            window_start, window_end, calendar_hours = window
            in_month = index[(index >= window_start) & (index <= window_end)]
            longest_gap, gaps_gt_24 = _gap_stats(in_month, window_start, window_end)
            if len(in_month):
                first_utc = in_month.min().tz_localize(LOCAL_TZ_NAME).tz_convert("UTC").isoformat()
                last_utc = in_month.max().tz_localize(LOCAL_TZ_NAME).tz_convert("UTC").isoformat()
            else:
                first_utc = last_utc = None
            rows.append(
                {
                    "year": year,
                    "month": month,
                    "parameter": parameter,
                    "rows": len(in_month),
                    "calendar_hours": calendar_hours,
                    "coverage_pct": round(100 * len(in_month) / calendar_hours, 1),
                    "first_utc": first_utc,
                    "last_utc": last_utc,
                    "longest_gap_h": longest_gap,
                    "gaps_gt_24h": gaps_gt_24,
                    "sensors": sensors,
                    "status": status if status != "ok" else ("ok" if len(in_month) else "empty"),
                }
            )
    return pd.DataFrame(rows, columns=MONTHLY_MANIFEST_COLUMNS)


def _make_session() -> requests.Session:
    """Create a session that backs off on OpenAQ rate limits and transient errors."""
    retry = Retry(
        total=5,
        connect=5,
        read=5,
        status=5,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def _get_results(
    session: requests.Session,
    endpoint: str,
    params: dict[str, Any],
) -> list[dict[str, Any]]:
    """Fetch all pages from an OpenAQ endpoint."""
    results: list[dict[str, Any]] = []
    page = 1
    while True:
        if endpoint.endswith("/hours"):
            print(f"  Requesting {endpoint}, page {page}")
        try:
            response = session.get(
                f"{API_URL}/{endpoint}",
                params={**params, "page": page, "limit": PAGE_SIZE},
                timeout=(10, 30),
            )
        except requests.exceptions.RetryError as exc:
            raise RuntimeError(
                f"OpenAQ request for {endpoint!r} failed after retries. "
                "The API may still be rate-limiting requests; wait and try again."
            ) from exc
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            wait_message = (
                f" Retry after {retry_after} seconds."
                if retry_after
                else " Wait briefly before trying again."
            )
            raise RuntimeError(f"OpenAQ rate limit reached.{wait_message}")
        response.raise_for_status()
        time_module.sleep(REQUEST_PAUSE_SECONDS)
        payload = response.json()
        page_results = payload.get("results")
        if not isinstance(page_results, list):
            raise TypeError(f"OpenAQ response for {endpoint!r} has no results list.")
        results.extend(page_results)
        if endpoint.endswith("/hours"):
            print(f"  {endpoint}: page {page}, received {len(page_results)} rows")
        if len(page_results) < PAGE_SIZE:
            return results
        if page >= MAX_PAGES:
            raise RuntimeError(
                f"Stopped after {MAX_PAGES} pages for {endpoint!r}; "
                "narrow the configured date range."
            )
        page += 1


def _parameter_name(sensor: dict[str, Any]) -> str | None:
    parameter = sensor.get("parameter")
    if not isinstance(parameter, dict):
        return None
    name = PARAMETER_ALIASES.get(
        str(parameter.get("name", "")).strip().lower(),
        str(parameter.get("name", "")).strip().lower(),
    )
    if name not in AQI_PARAMETERS:
        return None
    return name if (PARAMETERS is None or name in PARAMETERS) else None


def fetch_hourly(
    radius_meters: int = SEARCH_RADIUS_METERS,
    session: requests.Session | None = None,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    location_ids: tuple[int, ...] | None = LOCATION_IDS,
) -> pd.DataFrame:
    """Return hourly readings for an inclusive range of Ashok Vihar local dates.

    Only ``location_ids`` are downloaded (``None`` means all locations found).

    Sensor units are retained as reported by OpenAQ; gas readings may need
    unit conversion before applying CPCB breakpoints.
    """
    try:
        first_day = date.fromisoformat(start_date)
        last_day = date.fromisoformat(end_date)
    except ValueError as exc:
        raise ValueError("Dates must use YYYY-MM-DD format.") from exc
    if last_day < first_day:
        raise ValueError("end_date must be on or after start_date.")
    if radius_meters <= 0:
        raise ValueError("radius_meters must be greater than zero.")
    start = datetime.combine(first_day, time.min, tzinfo=LOCAL_TIMEZONE).astimezone(
        timezone.utc
    )
    # The hours endpoint appears to filter on each period's END, so a window that
    # stops at 23:59:59 drops the final 23:00-24:00 hour. End at the next local
    # midnight instead; rows outside the requested local dates are trimmed below
    # in case the endpoint's boundaries are inclusive.
    end = datetime.combine(
        last_day + timedelta(days=1), time.min, tzinfo=LOCAL_TIMEZONE
    ).astimezone(timezone.utc)

    load_dotenv()
    api_key = os.getenv("OPEN_AQ_KEY") or os.getenv("OPENAQ_API_KEY")
    if not api_key:
        raise RuntimeError("Set OPEN_AQ_KEY (or OPENAQ_API_KEY) in the repository's .env file.")

    owns_session = session is None
    if session is None:
        session = _make_session()
    session.headers.update({"X-API-Key": api_key, "Accept": "application/json"})

    query = {
        "coordinates": f"{ASHOK_VIHAR_LAT},{ASHOK_VIHAR_LON}",
        "radius": radius_meters,
        "country": "IN",
        "isMobile": "false",
    }

    try:
        locations = _get_results(session, "locations", query)
        if not locations:
            raise LookupError(
                "OpenAQ returned no monitoring locations within "
                f"{radius_meters} m of Ashok Vihar, Delhi."
            )

        rows: list[dict[str, Any]] = []
        location_metadata: list[dict[str, Any]] = []
        sensor_metadata_records: list[dict[str, Any]] = []
        seen_locations: set[Any] = set()
        seen_sensors: set[Any] = set()
        for location in locations:
            sensors = location.get("sensors", [])
            if not isinstance(sensors, list):
                continue
            coordinates = location.get("coordinates") or {}
            location_id = location.get("id")
            selected = location_ids is None or location_id in location_ids
            if location_id not in seen_locations:
                location_metadata.append(
                    {key: value for key, value in location.items() if key != "sensors"}
                )
                seen_locations.add(location_id)
            for sensor in sensors:
                parameter = _parameter_name(sensor)
                if parameter is None:
                    continue
                sensor_id = sensor.get("id")
                if sensor_id is None:
                    continue

                sensor_metadata = sensor
                if selected:
                    # Extra detail calls only for sensors we actually download;
                    # they count against the 60 requests/minute limit.
                    first_available = sensor_metadata.get("datetimeFirst")
                    last_available = sensor_metadata.get("datetimeLast")
                    if (
                        not isinstance(first_available, dict)
                        or not first_available.get("utc")
                        or not isinstance(last_available, dict)
                        or not last_available.get("utc")
                    ):
                        details = _get_results(session, f"sensors/{sensor_id}", {})
                        if details:
                            sensor_metadata = {**sensor, **details[0]}
                first_available = sensor_metadata.get("datetimeFirst") or {}
                last_available = sensor_metadata.get("datetimeLast") or {}
                if sensor_id not in seen_sensors:
                    sensor_metadata_records.append(
                        {
                            "location_id": location_id,
                            "location_name": location.get("name"),
                            "sensor": sensor_metadata,
                        }
                    )
                    seen_sensors.add(sensor_id)

                if not selected:
                    continue  # metadata is kept, hours are not downloaded

                observations = _get_results(
                    session,
                    f"sensors/{sensor_id}/hours",
                    {
                        "datetime_from": start.isoformat().replace("+00:00", "Z"),
                        "datetime_to": end.isoformat().replace("+00:00", "Z"),
                    },
                )
                for observation in observations:
                    period = observation.get("period") or {}
                    datetime_from = period.get("datetimeFrom") or {}
                    datetime_to = period.get("datetimeTo") or {}
                    rows.append(
                        {
                            "timestamp_utc": datetime_from.get("utc"),
                            "timestamp_local": datetime_from.get("local"),
                            "period_end_utc": datetime_to.get("utc"),
                            "parameter": parameter,
                            "value": observation.get("value"),
                            "unit": (observation.get("parameter") or {}).get(
                                "units",
                                (sensor_metadata.get("parameter") or {}).get("units"),
                            ),
                            "sensor_id": sensor_id,
                            "sensor_first_utc": first_available.get("utc"),
                            "sensor_first_local": first_available.get("local"),
                            "sensor_last_utc": last_available.get("utc"),
                            "sensor_last_local": last_available.get("local"),
                            "location_id": location.get("id"),
                            "location_name": location.get("name"),
                            "latitude": coordinates.get("latitude"),
                            "longitude": coordinates.get("longitude"),
                        }
                    )

        if not rows:
            raise LookupError(
                "No hourly AQI-pollutant observations were returned near "
                "Ashok Vihar for the requested period."
            )

        frame = pd.DataFrame(rows)
        frame["timestamp_utc"] = pd.to_datetime(
            frame["timestamp_utc"], utc=True, errors="coerce"
        )
        frame["period_end_utc"] = pd.to_datetime(
            frame["period_end_utc"], utc=True, errors="coerce"
        )
        for column in ("sensor_first_utc", "sensor_last_utc"):
            frame[column] = pd.to_datetime(frame[column], utc=True, errors="coerce")
        frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
        frame = frame.dropna(subset=["timestamp_utc", "value"])

        # Keep only hours that start on a requested local date. Boundary-inclusive
        # API filtering would otherwise leak a neighbouring year's hour into this
        # year's file (and its monthly manifest).
        local_day = frame["timestamp_utc"].dt.tz_convert(LOCAL_TIMEZONE).dt.date
        frame = frame[(local_day >= first_day) & (local_day <= last_day)]
        frame = frame.drop_duplicates(subset=["sensor_id", "timestamp_utc"], keep="last")
        if frame.empty:
            raise LookupError(
                "No hourly AQI-pollutant observations fell inside the requested "
                "local date range."
            )
        frame = frame.sort_values(
            ["timestamp_utc", "location_name", "parameter"]
        ).reset_index(drop=True)
        units_by_parameter = {
            parameter: sorted(
                frame.loc[frame["parameter"] == parameter, "unit"]
                .dropna()
                .astype(str)
                .unique()
                .tolist()
            )
            for parameter in sorted(frame["parameter"].unique())
        }
        frame.attrs.update(
            {
                "source": "OpenAQ API v3",
                "attribution": "Data provided by OpenAQ and its listed data providers.",
                "location": "Ashok Vihar, Delhi",
                "downloaded_location_ids": (
                    sorted(location_ids) if location_ids is not None else "all"
                ),
                "requested_location": {
                    "latitude": ASHOK_VIHAR_LAT,
                    "longitude": ASHOK_VIHAR_LON,
                    "radius_meters": radius_meters,
                },
                "requested_local_dates": {
                    "start": first_day.isoformat(),
                    "end": last_day.isoformat(),
                    "timezone": str(LOCAL_TIMEZONE),
                },
                "window_start_utc": start.isoformat(),
                "window_end_utc": end.isoformat(),  # exclusive local midnight after end_date
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                "units_by_parameter": units_by_parameter,
                "locations": location_metadata,
                "sensors": sensor_metadata_records,
                "pollutants_not_found": sorted(
                    AQI_PARAMETERS - set(frame["parameter"].unique())
                ),
                "note": (
                    "Raw hourly values and source units; not a calculated CPCB AQI."
                ),
            }
        )
        return frame
    finally:
        if owns_session:
            session.close()


def write_raw(frame: pd.DataFrame, output_path: Path = OUTPUT_PATH) -> Path:
    """Write readings (Parquet) and a metadata sidecar (``*.meta.json``).

    Both files are written to a temporary name first and then renamed, so an
    interrupted run cannot leave a truncated Parquet that later runs would skip.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_parquet = output_path.with_name(output_path.name + ".tmp")
    frame.to_parquet(tmp_parquet, index=False)
    metadata_path = output_path.with_suffix(".meta.json")
    tmp_meta = metadata_path.with_name(metadata_path.name + ".tmp")
    tmp_meta.write_text(
        json.dumps(frame.attrs, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    tmp_parquet.replace(output_path)
    tmp_meta.replace(metadata_path)
    return output_path


def fetch_years(first_day, last_day, year_root, force=False, fetch=None, write=None):
    """One calendar year per folder, plus yearly and monthly manifests.

    A past year is skipped on re-runs only if its Parquet exists AND the manifest
    shows it was fetched successfully for the whole requested span. A year that
    was fetched while still in progress (e.g. up to an earlier END_DATE) is
    refetched. The current year is always refetched.
    """
    if last_day < first_day:
        raise ValueError("last_day must be on or after first_day.")
    fetch, write = fetch or fetch_hourly, write or write_raw
    today = _today_local()
    manifest_path = year_root / "fetch_manifest.csv"
    monthly_manifest_path = year_root / "fetch_manifest_monthly.csv"

    old = pd.read_csv(manifest_path) if manifest_path.exists() else pd.DataFrame(columns=MANIFEST_COLUMNS)
    old_monthly = (
        pd.read_csv(monthly_manifest_path)
        if monthly_manifest_path.exists()
        else pd.DataFrame(columns=MONTHLY_MANIFEST_COLUMNS)
    )

    records = []
    monthly_records = []

    for year in range(first_day.year, last_day.year + 1):
        start, end = max(first_day, date(year, 1, 1)), min(last_day, date(year, 12, 31))
        parquet = year_root / str(year) / f"hourly_{year}.parquet"
        record = {"year": year, "requested_start": start.isoformat(), "requested_end": end.isoformat(),
                  "fetched_at_utc": pd.Timestamp.now("UTC").isoformat()}

        prev = old[old["year"] == year]
        prev_record = prev.iloc[-1].to_dict() if len(prev) else None
        fully_fetched = (
            prev_record is not None
            and prev_record.get("status") == "ok"
            and str(prev_record.get("requested_start")) <= start.isoformat()
            and str(prev_record.get("requested_end")) >= end.isoformat()
        )
        if parquet.exists() and fully_fetched and year < today.year and not force:
            records.append(prev_record)
            print(f"{year}: skipped (file exists)")
            prev_monthly = old_monthly[old_monthly["year"] == year]
            if len(prev_monthly):
                monthly_records.append(prev_monthly)
            else:
                # Manifest predates the monthly report: rebuild it from the file.
                try:
                    monthly_records.append(
                        _build_monthly_manifest(pd.read_parquet(parquet), year, "ok", start, end)
                    )
                except Exception as exc:
                    print(f"{year}: could not rebuild monthly manifest ({type(exc).__name__}: {exc})")
            continue

        frame = None
        try:
            frame = fetch(start_date=start.isoformat(), end_date=end.isoformat())
        except LookupError as exc:
            record.update(status="empty", rows=0, message=str(exc)[:200])
        except Exception as exc:                      # keep going; the manifest shows the failure
            record.update(status="failed", rows=0, message=f"{type(exc).__name__}: {exc}"[:200])
        else:
            write(frame, parquet)
            record.update(status="ok", rows=len(frame),
                          sensors=",".join(str(s) for s in sorted(frame["sensor_id"].unique())),
                          first_utc=frame["timestamp_utc"].min().isoformat(),
                          last_utc=frame["timestamp_utc"].max().isoformat(), message="")

        records.append(record)
        print(f"{year}: {record['status']} ({record.get('rows', 0)} rows)")

        # Failed/empty years get zero-coverage rows so the gap is visible.
        monthly_records.append(
            _build_monthly_manifest(frame if record["status"] == "ok" else None,
                                    year, record["status"], start, end)
        )

    new = pd.DataFrame(records)
    kept = old[~old["year"].isin(new["year"])]
    manifest = pd.concat([df for df in (kept, new) if not df.empty], ignore_index=True)
    manifest = manifest.reindex(columns=MANIFEST_COLUMNS).sort_values("year")

    kept_monthly = old_monthly[~old_monthly["year"].isin(new["year"])]
    parts = [df for df in [kept_monthly, *monthly_records] if not df.empty]
    monthly_combined = (
        pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=MONTHLY_MANIFEST_COLUMNS)
    )
    monthly_combined = monthly_combined.reindex(columns=MONTHLY_MANIFEST_COLUMNS).sort_values(
        ["year", "month", "parameter"]
    )

    year_root.mkdir(parents=True, exist_ok=True)
    manifest.to_csv(manifest_path, index=False)
    monthly_combined.to_csv(monthly_manifest_path, index=False)

    print(f"Yearly manifest: {manifest_path}")
    print(f"Monthly manifest: {monthly_manifest_path}")

    return manifest


def main() -> None:
    import sys
    manifest = fetch_years(date.fromisoformat(START_DATE), date.fromisoformat(END_DATE),
                        RAW_DIR / "location_8917", force="--force" in sys.argv)
    print(manifest.to_string(index=False))


if __name__ == "__main__":
    main()

