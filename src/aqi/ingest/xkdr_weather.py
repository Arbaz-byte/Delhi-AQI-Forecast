"""Fetch yearly raw hourly station weather for Ashok Vihar from XKDR.

Wind speed and direction, temperature, humidity, pressure, rainfall and solar
radiation measured at the CPCB station itself (site_1420). It is the reference
used to audit the Open-Meteo series; it is not a live source, because XKDR's
data ends on 8 Nov 2026.

Set AQI_API_KEY in the repository .env file (the same key as the PM ingestion), then run:
    python -m aqi.ingest.xkdr_weather
    python -m aqi.ingest.xkdr_weather --start 2026-10-01 --end 2026-10-31   # quick trial

Output goes to data/raw/XkdrWeather/location_site_1420/, separate from the PM data:
    <year>/hourly_weather_<year>.parquet, <year>/hourly_weather_<year>.meta.json,
    fetch_manifest.csv, fetch_manifest_monthly.csv, parameters_catalogue.csv

Source values, units and timestamps are preserved exactly (naive IST, start of the
hour). Units are recorded from the API response and never assumed. Nothing is
filled, filtered, converted or deduplicated. A year file is never replaced by a
narrower date range unless --allow-narrower is given.
"""


from __future__ import annotations 

import io
import json 
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd 
from aqi.ingest import aqi_xkdr as xkdr

BASE_URL = xkdr.BASE_URL 
STATION_ID = xkdr.STATION_ID
STATION_NAME = xkdr.STATION_NAME
LOCAL_TZ = xkdr.LOCAL_TZ 
LOCAL_TZ_NAME = xkdr.LOCAL_TZ_NAME
REQUEST_TIMEOUT = xkdr.REQUEST_TIMEOUT

# Codes as listed for site_1420 in XKDR's station list. VWS and TOT-RF also exist;
# add them here if they are needed.

WEATHER_PARAMETERS = ("AT", "RH", "WS", "WD", "SR", "BP", "RF")

START_DATE = "2018-01-01"
END_DATE =  "2026-11-08" # last day of the frozen PM export; XKDR has nothing later


RAW_ROOT = (
    Path(__file__).resolve().parents[3]
    / "arbaz" / "raw" / "XkdrWeather" / f"location_{STATION_ID}"
)

YEAR_MANIFEST_COLUMNS = [
    "year", "requested_start", "requested_end", "status", "rows",
    "parameter_rows", "parameters_missing", "units", "units_consistent",
    "first_ist", "last_ist", "server_row_count", "truncated",
    "fetched_at_utc", "message",
]

MONTH_MANIFEST_COLUMNS = xkdr.MONTH_MANIFEST_COLUMNS

def make_session():
    return xkdr.make_session()

# ------------------------------------- Request ------------------------------------

def fetch_weather(
    start_date: str,
    end_date: str,
    session=None,
    parameters: tuple[str, ...] = WEATHER_PARAMETERS,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fetch one inclusive IST date range of raw weather rows for the station."""
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if end < start:
        raise ValueError("end_date must be on or after start_date.")

    owns_session = session is None
    if session is None:
        session = make_session()

    params = [("station", STATION_ID)]
    params += [("parameter", code) for code in parameters]
    params += [("start", start.isoformat()), ("end", end.isoformat()),
            ("agg", "raw"), ("format", "csv")]
    url = f"{BASE_URL}/v1/measurements"
    
    try:
        print(f"  Requesting {start_date} to {end_date} ...", flush=True)
        response = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
        if not response.ok:
            raise RuntimeError(f"XKDR returned HTTP {response.status_code}: {response.text[:1500]}")
        
        truncated = str(response.headers.get("X-Truncated", "false")).strip().lower() in {"true", "1", "yes"}
        count_header = response.headers.get("X-Row-Count")
        server_count = int(count_header) if count_header not in (None, "") else None
        if truncated:
            raise RuntimeError("XKDR marked this response as truncated. Split the year into smaller date ranges.")
        
        body = response.text.lstrip("\ufeff").strip()
        if not body:
            raise LookupError(f"XKDR returned no rows for {start_date} to {end_date}.")
        
        frame = pd.read_csv(io.StringIO(body))
        required = {"station_id", "parameter_name", "unit", "collected_at", "value"}
        missing_columns = required.difference(frame.columns)
        if missing_columns:
            raise RuntimeError(f"Unexpected XKDR CSV schema; missing columns: {sorted(missing_columns)}. "
                            f"Received: {list(frame.columns)}")
        if frame.empty:
            raise LookupError(f"No measurements found for {start_date} to {end_date}.")

        if not frame["station_id"].astype(str).eq(STATION_ID).all():
            unexpected = sorted(frame.loc[frame["station_id"].astype(str) != STATION_ID, "station_id"].astype(str).unique())
            raise ValueError(f"Unexpected station IDs in response: {unexpected}")

        if "source" in frame.columns:
            sources = set(frame["source"].dropna().astype(str))
            if sources and sources != {"cpcb_caaqm"}:
                raise ValueError(f"Unexpected source network for CPCB station: {sorted(sources)}")

        found = set(frame["parameter_name"].dropna().astype(str))
        unexpected_parameters = found.difference(parameters)
        if unexpected_parameters:
            raise ValueError(f"Unexpected parameters in response: {sorted(unexpected_parameters)}")

        frame["collected_at"] = pd.to_datetime(frame["collected_at"], errors="coerce")
        invalid = int(frame["collected_at"].isna().sum())
        if invalid:
            raise ValueError(f"{invalid} rows have unparseable collected_at values.")

        frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
        frame["collected_at_utc"] = frame["collected_at"].dt.tz_localize(LOCAL_TZ_NAME).dt.tz_convert("UTC")

        returned = frame["collected_at"].dt.date
        outside = (returned < start) | (returned > end)
        if outside.any():
            raise ValueError(f"XKDR returned {int(outside.sum())} rows outside the requested "
                            "local-date range; refusing to silently trim source data.")

        frame = frame.sort_values(["parameter_name", "collected_at"], kind="stable").reset_index(drop=True)
        if server_count is not None and server_count != len(frame):
            raise RuntimeError(f"X-Row-Count says {server_count}, but CSV contains {len(frame)} rows.")

        units = {
            str(p): sorted(frame.loc[frame["parameter_name"] == p, "unit"].dropna().astype(str).unique().tolist())
            for p in sorted(found)
        }
        request_info = {
            "endpoint": url,
            "station_id": STATION_ID,
            "station_name_requested": STATION_NAME,
            "parameters_requested": list(parameters),
            "parameters_missing": sorted(set(parameters) - found),
            "start_date_inclusive_ist": start.isoformat(),
            "end_date_inclusive_ist": end.isoformat(),
            "aggregation": "raw",
            "format": "csv",
            "server_row_count": server_count,
            "truncated": truncated,
            "units_by_parameter": units,
            "units_consistent": all(len(u) <= 1 for u in units.values()),
            "response_content_type": response.headers.get("Content-Type"),
            "response_headers": {k: val for k, val in response.headers.items() if k.lower().startswith("x-")},
        }
        return frame, request_info
    finally:
        if owns_session:
            session.close()




def check_parameters(session, output_root: Path | None = None,
                     parameters: tuple[str, ...] = WEATHER_PARAMETERS) -> list[str] | None:
    """Save XKDR's parameter catalogue and warn about requested codes it does not list.

    Only a warning: the catalogue's layout was not verified, and each year's manifest
    row records any parameter that actually came back missing.
    """
    output_root = output_root or RAW_ROOT
    try:
        response = session.get(f"{BASE_URL}/v1/parameters", params=[("format", "csv")], timeout=REQUEST_TIMEOUT)
        if not response.ok:
            raise RuntimeError(f"HTTP {response.status_code}")
        text = response.text.lstrip("\ufeff")
        table = pd.read_csv(io.StringIO(text), dtype=str)
    except Exception as exc:  # noqa: BLE001 - a failed preflight must not block the fetch
        print(f"WARNING: could not read the parameter catalogue ({type(exc).__name__}: {exc}). Continuing.")
        return None

    output_root.mkdir(parents=True, exist_ok=True)
    (output_root / "parameters_catalogue.csv").write_text(text, encoding="utf-8")
    cells = {str(x).strip() for x in table.to_numpy().ravel() if isinstance(x, str)}
    missing = [p for p in parameters if p not in cells]
    if missing:
        print(f"WARNING: these codes were not found in the parameter catalogue: {missing}. "
            "Check data/raw/XkdrWeather/.../parameters_catalogue.csv and edit WEATHER_PARAMETERS if needed.")
    return missing


# --------------------------------------------------------------------------- output
def write_year(frame: pd.DataFrame, parquet_path: Path, request_info: dict[str, Any]) -> tuple[Path, Path]:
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
        "attribution": ("India Air Quality Database, XKDR Forum; source: Central Pollution "
                        "Control Board (CPCB) Continuous Ambient Air Quality Monitoring network."),
        "license": "Creative Commons Attribution 4.0 International (CC BY 4.0)",
        "documentation": "https://github.com/xKDR/Air-Quality-Database/blob/main/docs/PUBLIC_API.md",
        "timezone": LOCAL_TZ_NAME,
        "timestamp_note": ("collected_at is the source's naive IST timestamp, stamped at the start of the hour "
                        "(XKDR /v1/meta). collected_at_utc is a derived UTC equivalent."),
        "data_handling": ("No gap filling, outlier removal, calibration, unit conversion or "
                        "deduplication was performed during ingestion."),
        "row_count": int(len(frame)),
        "columns": list(frame.columns),
        "parameter_counts": {str(k): int(val) for k, val in frame["parameter_name"].value_counts().items()},
        "units_by_parameter": request_info.get("units_by_parameter", {}),
        "null_value_count": int(frame["value"].isna().sum()),
        "duplicate_station_parameter_timestamp_rows": int(
            frame.duplicated(subset=["station_id", "parameter_name", "collected_at"], keep=False).sum()),
        "first_collected_at_ist": frame["collected_at"].min().isoformat(),
        "last_collected_at_ist": frame["collected_at"].max().isoformat(),
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "request": request_info,
    }
    metadata_tmp.write_text(json.dumps(metadata, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    parquet_tmp.replace(parquet_path)
    metadata_tmp.replace(metadata_path)
    return parquet_path, metadata_path


def build_monthly_manifest(
    frame: pd.DataFrame | None,
    year: int,
    status: str,
    requested_start: date,
    requested_end: date,
    parameters: tuple[str, ...] = WEATHER_PARAMETERS,
) -> pd.DataFrame:
    """Coverage and gap statistics for each month and parameter."""
    now_ist = pd.Timestamp(datetime.now(LOCAL_TZ).replace(tzinfo=None))
    last_complete_hour = now_ist.floor("h") - pd.Timedelta(hours=1)
    rows: list[dict[str, Any]] = []

    for parameter in parameters:
        if frame is None or frame.empty:
            subset = pd.DataFrame(columns=["collected_at"])
        else:
            subset = frame[frame["parameter_name"] == parameter]
        stamps = pd.to_datetime(subset["collected_at"], errors="coerce").dropna()
        observed = pd.DatetimeIndex(stamps.unique()).sort_values()

        for month in range(1, 13):
            window = xkdr.month_window(year, month, requested_start, requested_end, last_complete_hour)
            if window is None:
                continue
            window_start, window_end, expected = window
            in_window = observed[(observed >= window_start) & (observed <= window_end)]
            raw_rows = int(((stamps >= window_start) & (stamps <= window_end)).sum())
            longest_gap, gaps_gt_24 = xkdr.gap_statistics(in_window, window_start, window_end)
            unique_hours = int(len(in_window))
            rows.append({
                "year": year, "month": month, "parameter": parameter,
                "rows": raw_rows, "unique_hours": unique_hours,
                "duplicate_rows": max(raw_rows - unique_hours, 0),
                "expected_hours": expected,
                "coverage_pct": round(100 * unique_hours / expected, 2),
                "first_ist": in_window.min().isoformat() if unique_hours else None,
                "last_ist": in_window.max().isoformat() if unique_hours else None,
                "longest_gap_h": longest_gap, "gaps_gt_24h": gaps_gt_24,
                "status": status if status != "ok" else ("ok" if unique_hours else "empty"),
            })
    return pd.DataFrame(rows, columns=MONTH_MANIFEST_COLUMNS)


# --------------------------------------------------------------------------- driver
def _previous_range(record: dict | None) -> tuple[str, str] | None:
    if record is None or str(record.get("status")) != "ok":
        return None
    return str(record.get("requested_start")), str(record.get("requested_end"))


def fetch_years(
    first_day: date,
    last_day: date,
    output_root: Path | None = None,
    force: bool = False,
    allow_narrower: bool = False,
    preflight: bool = True,
) -> pd.DataFrame:
    """Fetch one calendar year at a time and maintain both manifests."""
    if last_day < first_day:
        raise ValueError("last_day must be on or after first_day.")
    output_root = output_root or RAW_ROOT
    output_root.mkdir(parents=True, exist_ok=True)

    yearly_path = output_root / "fetch_manifest.csv"
    monthly_path = output_root / "fetch_manifest_monthly.csv"
    old_yearly = pd.read_csv(yearly_path) if yearly_path.exists() else pd.DataFrame(columns=YEAR_MANIFEST_COLUMNS)
    old_monthly = pd.read_csv(monthly_path) if monthly_path.exists() else pd.DataFrame(columns=MONTH_MANIFEST_COLUMNS)

    # Refuse, before any request, to replace a year with a narrower date range.
    if not allow_narrower:
        for year in range(first_day.year, last_day.year + 1):
            start = max(first_day, date(year, 1, 1)).isoformat()
            end = min(last_day, date(year, 12, 31)).isoformat()
            previous = old_yearly[old_yearly["year"] == year]
            prev_range = _previous_range(previous.iloc[-1].to_dict() if not previous.empty else None)
            parquet = output_root / str(year) / f"hourly_weather_{year}.parquet"
            if prev_range and parquet.exists():
                covered = start <= prev_range[0] and end >= prev_range[1]
                covers_request = prev_range[0] <= start and prev_range[1] >= end
                if (force or not covers_request) and not covered:
                    raise RuntimeError(
                        f"{year}: the existing file covers {prev_range[0]} to {prev_range[1]}, but this run would "
                        f"replace it with {start} to {end}. Use a range that contains the existing one, or pass "
                        "--allow-narrower if you really want that.")

    session = make_session()
    yearly_records: list[dict[str, Any]] = []
    monthly_frames: list[pd.DataFrame] = []

    try:
        if preflight:
            check_parameters(session, output_root)

        for year in range(first_day.year, last_day.year + 1):
            year_start = max(first_day, date(year, 1, 1))
            year_end = min(last_day, date(year, 12, 31))
            parquet_path = output_root / str(year) / f"hourly_weather_{year}.parquet"

            previous = old_yearly[old_yearly["year"] == year]
            previous_record = previous.iloc[-1].to_dict() if not previous.empty else None
            prev_range = _previous_range(previous_record)
            covers_request = (prev_range is not None
                            and prev_range[0] <= year_start.isoformat()
                            and prev_range[1] >= year_end.isoformat())

            if parquet_path.exists() and covers_request and not force:
                print(f"\n{year}: skipped (completed Parquet already exists)")
                yearly_records.append(previous_record)
                previous_months = old_monthly[old_monthly["year"] == year]
                if not previous_months.empty:
                    monthly_frames.append(previous_months)
                else:
                    monthly_frames.append(build_monthly_manifest(
                        pd.read_parquet(parquet_path), year, "ok", year_start, year_end))
                continue

            print(f"\n{'=' * 58}\nXKDR weather: fetching {year}")
            print(f"Station: {STATION_NAME} ({STATION_ID})")
            print(f"Range: {year_start} to {year_end}")
            print(f"Parameters: {', '.join(WEATHER_PARAMETERS)}")

            record: dict[str, Any] = {
                "year": year,
                "requested_start": year_start.isoformat(),
                "requested_end": year_end.isoformat(),
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            frame: pd.DataFrame | None = None
            empty = {"rows": 0, "parameter_rows": "{}", "parameters_missing": "", "units": "",
                    "units_consistent": None, "server_row_count": None, "truncated": None}
            try:
                frame, info = fetch_weather(year_start.isoformat(), year_end.isoformat(), session=session)
                write_year(frame, parquet_path, info)
                counts = frame["parameter_name"].value_counts()
                record.update({
                    "status": "ok",
                    "rows": int(len(frame)),
                    "parameter_rows": json.dumps({str(k): int(val) for k, val in counts.items()}),
                    "parameters_missing": ",".join(info["parameters_missing"]),
                    "units": "; ".join(f"{p}:{'/'.join(u) or '?'}" for p, u in info["units_by_parameter"].items()),
                    "units_consistent": info["units_consistent"],
                    "first_ist": frame["collected_at"].min().isoformat(),
                    "last_ist": frame["collected_at"].max().isoformat(),
                    "server_row_count": info["server_row_count"],
                    "truncated": info["truncated"],
                    "message": "",
                })
                print(f"SUCCESS: {len(frame):,} rows | units: {record['units']}")
                if info["parameters_missing"]:
                    print(f"NOTE: no rows for {info['parameters_missing']} in {year}")
                if not info["units_consistent"]:
                    print(f"WARNING: more than one unit within a parameter in {year}; see the metadata file.")
            except LookupError as exc:
                record.update({**empty, "status": "empty", "server_row_count": 0, "truncated": False,
                            "message": str(exc)[:500]})
                print(f"EMPTY: {exc}")
            except Exception as exc:  # noqa: BLE001 - recorded in the manifest, other years continue
                record.update({**empty, "status": "failed", "message": f"{type(exc).__name__}: {exc}"[:500]})
                print(f"FAILED: {record['message']}")

            yearly_records.append(record)
            monthly_frames.append(build_monthly_manifest(
                frame if record["status"] == "ok" else None, year, record["status"], year_start, year_end))
    finally:
        session.close()

    new_yearly = pd.DataFrame(yearly_records)
    kept = old_yearly[~old_yearly["year"].isin(new_yearly["year"])]
    yearly = pd.concat([kept, new_yearly], ignore_index=True).reindex(columns=YEAR_MANIFEST_COLUMNS).sort_values("year")
    yearly.to_csv(yearly_path, index=False)

    kept_monthly = old_monthly[~old_monthly["year"].isin(set(new_yearly["year"].tolist()))]
    parts = [p for p in [kept_monthly, *monthly_frames] if not p.empty]
    monthly = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=MONTH_MANIFEST_COLUMNS)
    monthly.reindex(columns=MONTH_MANIFEST_COLUMNS).sort_values(["year", "month", "parameter"]).to_csv(monthly_path, index=False)

    print("\n" + "=" * 58 + "\nINGESTION SUMMARY\n" + "=" * 58)
    print(f"Yearly manifest:  {yearly_path}\nMonthly manifest: {monthly_path}")
    print(yearly.drop(columns=["message"]).to_string(index=False))
    return yearly


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Fetch yearly hourly station weather from XKDR.")
    parser.add_argument("--start", default=START_DATE, help=f"First inclusive IST date (default {START_DATE}).")
    parser.add_argument("--end", default=END_DATE, help=f"Last inclusive IST date (default {END_DATE}).")
    parser.add_argument("--force", action="store_true", help="Refetch years that were already completed.")
    parser.add_argument("--allow-narrower", action="store_true",
                        help="Allow a year file to be replaced by a narrower date range.")
    args = parser.parse_args()

    first_day, last_day = date.fromisoformat(args.start), date.fromisoformat(args.end)
    print("XKDR station weather ingestion")
    print(f"Station: {STATION_NAME} ({STATION_ID})")
    print(f"Requested range: {first_day} to {last_day}")
    print(f"Output directory: {RAW_ROOT}")
    fetch_years(first_day, last_day, force=args.force, allow_narrower=args.allow_narrower)


if __name__ == "__main__":
    main()
