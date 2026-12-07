"""Fetch yearly raw hourly PM2.5 and PM10 measurements from XKDR.

Set AQI_API_KEY in the repository .env file, then run:
    python -m aqi.ingest.aqi_xkdr

Use --force to refetch years that were previously completed.

The source timestamps (collected_at) are naive Indian Standard Time (IST).
The original source columns and values are preserved. A derived
collected_at_utc column is added for convenience; no observations are
filled, filtered, calibrated, or deduplicated during ingestion.
"""

from __future__ import annotations

import calendar
import io
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from dotenv import load_dotenv


BASE_URL = "https://airquality.xkdr.org"
STATION_ID = "site_1420"
STATION_NAME = "Ashok Vihar, Delhi - DPCC"
LOCAL_TZ_NAME = "Asia/Kolkata"
LOCAL_TZ = ZoneInfo(LOCAL_TZ_NAME)

START_DATE = "2018-01-01"
END_DATE = datetime.now(LOCAL_TZ).date().isoformat()

PARAMETERS = ("PM2.5", "PM10")
REQUEST_TIMEOUT = (15, 90)

# Repository root / data / raw / Xkdr / location_site_1420
RAW_ROOT = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "raw"
    / "Xkdr"
    / f"location_{STATION_ID}"
)

YEAR_MANIFEST_COLUMNS = [
    "year",
    "requested_start",
    "requested_end",
    "status",
    "rows",
    "pm25_rows",
    "pm10_rows",
    "first_ist",
    "last_ist",
    "server_row_count",
    "truncated",
    "fetched_at_utc",
    "message",
]

MONTH_MANIFEST_COLUMNS = [
    "year",
    "month",
    "parameter",
    "rows",
    "unique_hours",
    "duplicate_rows",
    "expected_hours",
    "coverage_pct",
    "first_ist",
    "last_ist",
    "longest_gap_h",
    "gaps_gt_24h",
    "status",
]


def today_local() -> date:
    """Return today's date in the station's local timezone."""
    return datetime.now(LOCAL_TZ).date()


def load_api_key() -> str:
    load_dotenv()
    key = os.getenv("AQI_API_KEY")
    if not key:
        raise RuntimeError(
            "AQI_API_KEY is missing. Add it to the repository .env file."
        )
    return key


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "Authorization": f"Bearer {load_api_key()}",
            "Accept": "text/csv",
            "User-Agent": "Delhi-AQI-Forecast-XKDR-Ingestion/1.0",
        }
    )
    return session


def fetch_measurements(
    start_date: str,
    end_date: str,
    session: requests.Session | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fetch one inclusive calendar-date range from the XKDR measurements API."""
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if end < start:
        raise ValueError("end_date must be on or after start_date.")

    owns_session = session is None
    if session is None:
        session = make_session()

    params = [
        ("station", STATION_ID),
        ("parameter", PARAMETERS[0]),
        ("parameter", PARAMETERS[1]),
        ("start", start.isoformat()),
        ("end", end.isoformat()),
        ("agg", "raw"),
        ("format", "csv"),
    ]

    url = f"{BASE_URL}/v1/measurements"

    try:
        print(f"  Requesting {start_date} to {end_date} ...", flush=True)
        response = session.get(
            url,
            params=params,
            timeout=REQUEST_TIMEOUT,
        )

        if not response.ok:
            detail = response.text[:1500]
            raise RuntimeError(
                f"XKDR returned HTTP {response.status_code}: {detail}"
            )

        truncated_header = response.headers.get("X-Truncated", "false")
        truncated = truncated_header.strip().lower() in {"true", "1", "yes"}
        server_count_header = response.headers.get("X-Row-Count")
        server_count = (
            int(server_count_header) if server_count_header not in (None, "") else None
        )

        if truncated:
            raise RuntimeError(
                "XKDR marked this response as truncated. "
                "The year must be split into smaller date ranges."
            )

        body = response.text.lstrip("\ufeff").strip()
        if not body:
            raise LookupError(
                f"XKDR returned no rows for {start_date} to {end_date}."
            )

        frame = pd.read_csv(io.StringIO(body))
        required = {
            "station_id",
            "parameter_name",
            "unit",
            "collected_at",
            "value",
        }
        missing = required.difference(frame.columns)
        if missing:
            raise RuntimeError(
                f"Unexpected XKDR CSV schema; missing columns: {sorted(missing)}. "
                f"Received: {list(frame.columns)}"
            )

        if frame.empty:
            raise LookupError(
                f"No measurements found for {start_date} to {end_date}."
            )

        if not frame["station_id"].astype(str).eq(STATION_ID).all():
            unexpected = sorted(
                frame.loc[
                    frame["station_id"].astype(str) != STATION_ID, "station_id"
                ].astype(str).unique()
            )
            raise ValueError(f"Unexpected station IDs in response: {unexpected}")

        if "source" in frame.columns:
            sources = set(frame["source"].dropna().astype(str))
            if sources and sources != {"cpcb_caaqm"}:
                raise ValueError(
                    f"Unexpected source network for CPCB station: {sorted(sources)}"
                )

        found_parameters = set(frame["parameter_name"].dropna().astype(str))
        unexpected_parameters = found_parameters.difference(PARAMETERS)
        if unexpected_parameters:
            raise ValueError(
                f"Unexpected parameters in response: {sorted(unexpected_parameters)}"
            )

        # Preserve the source timestamp as naive IST. Add UTC as a derived field.
        frame["collected_at"] = pd.to_datetime(
            frame["collected_at"], errors="coerce"
        )
        invalid_timestamps = int(frame["collected_at"].isna().sum())
        if invalid_timestamps:
            raise ValueError(
                f"{invalid_timestamps} rows have unparseable collected_at values."
            )

        frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
        frame["collected_at_utc"] = (
            frame["collected_at"]
            .dt.tz_localize(LOCAL_TZ_NAME)
            .dt.tz_convert("UTC")
        )

        # The API's date filters are inclusive and in IST. Verify the returned
        # timestamps stay within the requested local date range.
        returned_dates = frame["collected_at"].dt.date
        outside = (returned_dates < start) | (returned_dates > end)
        if outside.any():
            raise ValueError(
                f"XKDR returned {int(outside.sum())} rows outside the requested "
                "local-date range; refusing to silently trim source data."
            )

        frame = frame.sort_values(
            ["parameter_name", "collected_at"], kind="stable"
        ).reset_index(drop=True)

        request_info = {
            "endpoint": url,
            "station_id": STATION_ID,
            "station_name_requested": STATION_NAME,
            "parameters": list(PARAMETERS),
            "start_date_inclusive_ist": start.isoformat(),
            "end_date_inclusive_ist": end.isoformat(),
            "aggregation": "raw",
            "format": "csv",
            "server_row_count": server_count,
            "truncated": truncated,
            "response_content_type": response.headers.get("Content-Type"),
            "response_headers": {
                key: value
                for key, value in response.headers.items()
                if key.lower().startswith("x-")
            },
        }

        if server_count is not None and server_count != len(frame):
            raise RuntimeError(
                f"X-Row-Count says {server_count}, but CSV contains {len(frame)} rows."
            )

        return frame, request_info

    finally:
        if owns_session:
            session.close()


def write_year(
    frame: pd.DataFrame,
    parquet_path: Path,
    request_info: dict[str, Any],
) -> tuple[Path, Path]:
    """Atomically write a year's Parquet file and its metadata sidecar."""
    parquet_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path = parquet_path.with_suffix(".meta.json")

    parquet_tmp = parquet_path.with_name(parquet_path.name + ".tmp")
    metadata_tmp = metadata_path.with_name(metadata_path.name + ".tmp")

    frame.to_parquet(parquet_tmp, index=False)

    metadata = {
        "source": "India Air Quality Database",
        "provider": "XKDR Forum",
        "source_network": "CPCB Continuous Ambient Air Quality Monitoring (CAAQM)",
        "source_station_id": STATION_ID,
        "requested_station_name": STATION_NAME,
        "attribution": (
            "India Air Quality Database, XKDR Forum; source: Central Pollution "
            "Control Board (CPCB) Continuous Ambient Air Quality Monitoring network."
        ),
        "license": "Creative Commons Attribution 4.0 International (CC BY 4.0)",
        "documentation": "https://github.com/xKDR/Air-Quality-Database/blob/main/docs/PUBLIC_API.md",
        "timezone": LOCAL_TZ_NAME,
        "timestamp_note": (
            "collected_at is preserved as the source's naive IST timestamp. "
            "collected_at_utc is a derived UTC equivalent."
        ),
        "data_handling": (
            "No gap filling, outlier removal, calibration, or deduplication "
            "was performed during ingestion."
        ),
        "row_count": int(len(frame)),
        "columns": list(frame.columns),
        "parameter_counts": {
            str(key): int(value)
            for key, value in frame["parameter_name"].value_counts().items()
        },
        "units_by_parameter": {
            str(parameter): sorted(
                frame.loc[
                    frame["parameter_name"] == parameter, "unit"
                ].dropna().astype(str).unique().tolist()
            )
            for parameter in sorted(frame["parameter_name"].dropna().unique())
        },
        "null_value_count": int(frame["value"].isna().sum()),
        "duplicate_station_parameter_timestamp_rows": int(
            frame.duplicated(
                subset=["station_id", "parameter_name", "collected_at"],
                keep=False,
            ).sum()
        ),
        "first_collected_at_ist": frame["collected_at"].min().isoformat(),
        "last_collected_at_ist": frame["collected_at"].max().isoformat(),
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "request": request_info,
    }

    metadata_tmp.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )

    parquet_tmp.replace(parquet_path)
    metadata_tmp.replace(metadata_path)

    return parquet_path, metadata_path


def month_window(
    year: int,
    month: int,
    requested_start: date,
    requested_end: date,
    last_complete_hour: pd.Timestamp,
) -> tuple[pd.Timestamp, pd.Timestamp, int] | None:
    """Return the requested, elapsed hourly window for a month."""
    month_start = date(year, month, 1)
    month_end = date(year, month, calendar.monthrange(year, month)[1])

    first = max(month_start, requested_start)
    last = min(month_end, requested_end)
    if last < first:
        return None

    window_start = pd.Timestamp(first)
    window_end = min(
        pd.Timestamp(last) + pd.Timedelta(hours=23),
        last_complete_hour,
    )
    if window_end < window_start:
        return None

    expected = int((window_end - window_start) / pd.Timedelta(hours=1)) + 1
    return window_start, window_end, expected


def gap_statistics(
    observed: pd.DatetimeIndex,
    window_start: pd.Timestamp,
    window_end: pd.Timestamp,
) -> tuple[int, int]:
    """Return longest missing-hour run and number of runs longer than 24 hours."""
    points = (
        pd.DatetimeIndex([window_start - pd.Timedelta(hours=1)])
        .append(observed)
        .append(pd.DatetimeIndex([window_end + pd.Timedelta(hours=1)]))
    )
    missing_runs = []
    for left, right in zip(points[:-1], points[1:]):
        missing = int((right - left) / pd.Timedelta(hours=1)) - 1
        if missing > 0:
            missing_runs.append(missing)

    return (
        max(missing_runs, default=0),
        sum(run > 24 for run in missing_runs),
    )


def build_monthly_manifest(
    frame: pd.DataFrame | None,
    year: int,
    status: str,
    requested_start: date,
    requested_end: date,
) -> pd.DataFrame:
    """Build coverage and gap statistics for each month and pollutant."""
    now_ist = pd.Timestamp(datetime.now(LOCAL_TZ).replace(tzinfo=None))
    last_complete_hour = now_ist.floor("h") - pd.Timedelta(hours=1)

    rows: list[dict[str, Any]] = []

    for parameter in PARAMETERS:
        if frame is None or frame.empty:
            subset = pd.DataFrame(columns=["collected_at"])
        else:
            subset = frame[frame["parameter_name"] == parameter]

        observed = pd.DatetimeIndex(
            pd.to_datetime(subset["collected_at"], errors="coerce").dropna().unique()
        ).sort_values()

        for month in range(1, 13):
            window = month_window(
                year,
                month,
                requested_start,
                requested_end,
                last_complete_hour,
            )
            if window is None:
                continue

            window_start, window_end, expected = window
            in_window = observed[
                (observed >= window_start) & (observed <= window_end)
            ]

            raw_rows = len(subset)
            if len(subset):
                subset_dates = pd.to_datetime(subset["collected_at"], errors="coerce")
                raw_rows = int(
                    (
                        (subset_dates >= window_start)
                        & (subset_dates <= window_end)
                    ).sum()
                )

            longest_gap, gaps_gt_24 = gap_statistics(
                in_window, window_start, window_end
            )

            first = in_window.min().isoformat() if len(in_window) else None
            last = in_window.max().isoformat() if len(in_window) else None
            unique_hours = int(len(in_window))

            rows.append(
                {
                    "year": year,
                    "month": month,
                    "parameter": parameter,
                    "rows": raw_rows,
                    "unique_hours": unique_hours,
                    "duplicate_rows": max(raw_rows - unique_hours, 0),
                    "expected_hours": expected,
                    "coverage_pct": round(100 * unique_hours / expected, 2),
                    "first_ist": first,
                    "last_ist": last,
                    "longest_gap_h": longest_gap,
                    "gaps_gt_24h": gaps_gt_24,
                    "status": (
                        status
                        if status != "ok"
                        else ("ok" if unique_hours else "empty")
                    ),
                }
            )

    return pd.DataFrame(rows, columns=MONTH_MANIFEST_COLUMNS)


def fetch_years(
    first_day: date,
    last_day: date,
    output_root: Path = RAW_ROOT,
    force: bool = False,
) -> pd.DataFrame:
    """Fetch one calendar year at a time and maintain both manifests."""
    if last_day < first_day:
        raise ValueError("last_day must be on or after first_day.")

    output_root.mkdir(parents=True, exist_ok=True)

    yearly_manifest_path = output_root / "fetch_manifest.csv"
    monthly_manifest_path = output_root / "fetch_manifest_monthly.csv"

    old_yearly = (
        pd.read_csv(yearly_manifest_path)
        if yearly_manifest_path.exists()
        else pd.DataFrame(columns=YEAR_MANIFEST_COLUMNS)
    )
    old_monthly = (
        pd.read_csv(monthly_manifest_path)
        if monthly_manifest_path.exists()
        else pd.DataFrame(columns=MONTH_MANIFEST_COLUMNS)
    )

    session = make_session()
    yearly_records: list[dict[str, Any]] = []
    monthly_frames: list[pd.DataFrame] = []
    today = today_local()

    try:
        for year in range(first_day.year, last_day.year + 1):
            year_start = max(first_day, date(year, 1, 1))
            year_end = min(last_day, date(year, 12, 31))

            year_dir = output_root / str(year)
            parquet_path = year_dir / f"hourly_{year}.parquet"

            previous = old_yearly[old_yearly["year"] == year]
            previous_record = (
                previous.iloc[-1].to_dict() if not previous.empty else None
            )

            previous_covers_request = (
                previous_record is not None
                and str(previous_record.get("status")) == "ok"
                and str(previous_record.get("requested_start")) <= year_start.isoformat()
                and str(previous_record.get("requested_end")) >= year_end.isoformat()
            )

            if (
                parquet_path.exists()
                and previous_covers_request
                and year < today.year
                and not force
            ):
                print(f"\n{year}: skipped (completed Parquet already exists)")
                yearly_records.append(previous_record)

                previous_months = old_monthly[old_monthly["year"] == year]
                if not previous_months.empty:
                    monthly_frames.append(previous_months)
                else:
                    cached = pd.read_parquet(parquet_path)
                    monthly_frames.append(
                        build_monthly_manifest(
                            cached, year, "ok", year_start, year_end
                        )
                    )
                continue

            print(f"\n{'=' * 58}")
            print(f"XKDR: fetching {year}")
            print(f"Station: {STATION_NAME} ({STATION_ID})")
            print(f"Range: {year_start} to {year_end}")
            print(f"Parameters: {', '.join(PARAMETERS)}")

            fetched_at = datetime.now(timezone.utc).isoformat()
            record: dict[str, Any] = {
                "year": year,
                "requested_start": year_start.isoformat(),
                "requested_end": year_end.isoformat(),
                "fetched_at_utc": fetched_at,
            }

            frame: pd.DataFrame | None = None

            try:
                frame, request_info = fetch_measurements(
                    year_start.isoformat(),
                    year_end.isoformat(),
                    session=session,
                )

                write_year(frame, parquet_path, request_info)

                counts = frame["parameter_name"].value_counts()
                record.update(
                    {
                        "status": "ok",
                        "rows": int(len(frame)),
                        "pm25_rows": int(counts.get("PM2.5", 0)),
                        "pm10_rows": int(counts.get("PM10", 0)),
                        "first_ist": frame["collected_at"].min().isoformat(),
                        "last_ist": frame["collected_at"].max().isoformat(),
                        "server_row_count": request_info["server_row_count"],
                        "truncated": request_info["truncated"],
                        "message": "",
                    }
                )

                print(f"SUCCESS: {len(frame):,} rows")
                print(f"Saved: {parquet_path}")

            except LookupError as exc:
                record.update(
                    {
                        "status": "empty",
                        "rows": 0,
                        "pm25_rows": 0,
                        "pm10_rows": 0,
                        "server_row_count": 0,
                        "truncated": False,
                        "message": str(exc)[:500],
                    }
                )
                print(f"EMPTY: {exc}")

            except Exception as exc:
                record.update(
                    {
                        "status": "failed",
                        "rows": 0,
                        "pm25_rows": 0,
                        "pm10_rows": 0,
                        "truncated": None,
                        "message": f"{type(exc).__name__}: {exc}"[:500],
                    }
                )
                print(f"FAILED: {record['message']}")

            yearly_records.append(record)
            monthly_frames.append(
                build_monthly_manifest(
                    frame if record["status"] == "ok" else None,
                    year,
                    record["status"],
                    year_start,
                    year_end,
                )
            )

    finally:
        session.close()

    new_yearly = pd.DataFrame(yearly_records)
    kept_yearly = old_yearly[~old_yearly["year"].isin(new_yearly["year"])]
    yearly_manifest = pd.concat(
        [kept_yearly, new_yearly], ignore_index=True
    )
    yearly_manifest = yearly_manifest.reindex(
        columns=YEAR_MANIFEST_COLUMNS
    ).sort_values("year")
    yearly_manifest.to_csv(yearly_manifest_path, index=False)

    replaced_years = set(new_yearly["year"].tolist())
    kept_monthly = old_monthly[~old_monthly["year"].isin(replaced_years)]
    monthly_parts = [kept_monthly, *monthly_frames]
    monthly_parts = [part for part in monthly_parts if not part.empty]

    monthly_manifest = (
        pd.concat(monthly_parts, ignore_index=True)
        if monthly_parts
        else pd.DataFrame(columns=MONTH_MANIFEST_COLUMNS)
    )
    monthly_manifest = monthly_manifest.reindex(
        columns=MONTH_MANIFEST_COLUMNS
    ).sort_values(["year", "month", "parameter"])
    monthly_manifest.to_csv(monthly_manifest_path, index=False)

    print("\n" + "=" * 58)
    print("INGESTION SUMMARY")
    print("=" * 58)
    print(f"Yearly manifest:  {yearly_manifest_path}")
    print(f"Monthly manifest: {monthly_manifest_path}")
    print(yearly_manifest.to_string(index=False))

    return yearly_manifest


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Fetch yearly hourly PM2.5 and PM10 data from XKDR."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Refetch years that were previously completed.",
    )
    parser.add_argument(
        "--start",
        default=START_DATE,
        help=f"First inclusive IST date (default: {START_DATE}).",
    )
    parser.add_argument(
        "--end",
        default=END_DATE,
        help=f"Last inclusive IST date (default: {END_DATE}).",
    )
    args = parser.parse_args()

    first_day = date.fromisoformat(args.start)
    last_day = date.fromisoformat(args.end)

    print("XKDR India Air Quality Database ingestion")
    print(f"Station: {STATION_NAME} ({STATION_ID})")
    print(f"Requested range: {first_day} to {last_day}")
    print(f"Output directory: {RAW_ROOT}")

    fetch_years(first_day, last_day, force=args.force)


if __name__ == "__main__":
    main()
