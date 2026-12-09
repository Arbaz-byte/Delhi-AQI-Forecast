"""XKDR / India Air Quality Database raw-data adapter.

The adapter intentionally supports explicit column mapping because the exact
XKDR response/export schema must be confirmed from the saved raw file. It does
not silently guess ambiguous timestamp, pollutant, value, unit or station fields.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Mapping
import pandas as pd

DEFAULT_CANDIDATES = {
    "timestamp": ("timestamp", "datetime", "date_time", "date", "time", "observed_at"),
    "pollutant": ("pollutant", "parameter", "pollutant_id", "species"),
    "value": ("value", "concentration", "measurement", "avg", "mean"),
    "unit": ("unit", "units", "measurement_unit"),
    "station": ("station_id", "site_id", "site", "station", "location_id"),
}

def _resolve_column(columns, logical_name: str, mapping: Mapping[str, str] | None = None) -> str:
    """Resolve one logical field using an explicit mapping or unambiguous aliases.

    Parameters
    ----------
    columns : iterable of str
        Actual source column names.
    logical_name : str
        One of timestamp, pollutant, value, unit or station.
    mapping : mapping, optional
        Explicit logical-name to actual-column mapping.

    Returns
    -------
    str
        The selected source column name.

    Raises
    ------
    ValueError
        If no candidate or multiple candidates match.
    """
    cols = list(columns)
    if mapping and logical_name in mapping:
        selected = mapping[logical_name]
        if selected not in cols:
            raise ValueError(f"Configured {logical_name} column {selected!r} not found")
        return selected
    matches = [c for c in DEFAULT_CANDIDATES[logical_name] if c in cols]
    if len(matches) != 1:
        raise ValueError(
            f"Cannot resolve XKDR {logical_name!r} column uniquely; "
            f"matches={matches}. Supply column_map explicitly. Available={cols}"
        )
    return matches[0]

def read_xkdr_file(
    path: str | Path,
    column_map: Mapping[str, str] | None = None,
    *,
    timestamp_format: str | None = None,
) -> pd.DataFrame:
    """Read one XKDR CSV or Parquet file and expose a common audit schema.

    Parameters
    ----------
    path : str or Path
        Existing XKDR raw CSV or Parquet file.
    column_map : mapping, optional
        Explicit logical-to-source names for timestamp, pollutant, value,
        unit and station. Required when automatic aliases are ambiguous.
    timestamp_format : str, optional
        Optional strptime format. When omitted, pandas infers each value's
        format; unparseable values become NaT and remain in the raw column.

    Returns
    -------
    pandas.DataFrame
        Original columns plus source, source_file, timestamp_source,
        timestamp_parsed, pollutant, measurement_value, measurement_unit,
        source_sensor_id and source_location_id. No rows are dropped,
        converted to another timezone, deduplicated or imputed.

    Notes
    -----
    XKDR sensor identifiers may not be present in the export. In that case
    source_sensor_id is NA; the adapter does not substitute station_id for it.
    """
    path = Path(path)
    if path.suffix.lower() == ".parquet":
        frame = pd.read_parquet(path)
    elif path.suffix.lower() in {".csv", ".txt"}:
        frame = pd.read_csv(path)
    else:
        raise ValueError(f"Unsupported XKDR file format: {path.suffix}")

    mapping = column_map or {}
    selected = {name: _resolve_column(frame.columns, name, mapping)
                for name in ("timestamp", "pollutant", "value")}
    unit_col = _resolve_column(frame.columns, "unit", mapping) if (
        "unit" in mapping or any(c in frame.columns for c in DEFAULT_CANDIDATES["unit"])
    ) else None
    station_col = _resolve_column(frame.columns, "station", mapping) if (
        "station" in mapping or any(c in frame.columns for c in DEFAULT_CANDIDATES["station"])
    ) else None

    out = frame.copy()
    out["source"] = "XKDR"
    out["source_file"] = str(path)
    out["timestamp_source"] = out[selected["timestamp"]]
    out["timestamp_parsed"] = pd.to_datetime(
        out[selected["timestamp"]],
        format=timestamp_format if timestamp_format is not None else "mixed",
        errors="coerce",
    )
    out["pollutant"] = out[selected["pollutant"]].astype("string").str.strip().str.lower()
    out["measurement_value"] = pd.to_numeric(out[selected["value"]], errors="coerce")
    out["measurement_unit"] = out[unit_col].astype("string") if unit_col else pd.NA
    out["source_sensor_id"] = pd.NA
    out["source_location_id"] = out[station_col].astype("string") if station_col else pd.NA
    out["adapter_timestamp_column"] = selected["timestamp"]
    out["adapter_pollutant_column"] = selected["pollutant"]
    out["adapter_value_column"] = selected["value"]
    return out

def read_xkdr_tree(
    paths: Iterable[str | Path],
    column_map: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """Read and concatenate explicitly supplied XKDR raw partitions.

    Parameters
    ----------
    paths : iterable of str or Path
        Existing source files to read.
    column_map : mapping, optional
        Explicit logical-to-source column mapping passed to each file reader.

    Returns
    -------
    pandas.DataFrame
        Concatenated rows preserving source columns and provenance.
    """
    frames = [read_xkdr_file(path, column_map=column_map) for path in paths]
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True, sort=False)
