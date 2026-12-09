"""OpenAQ raw-data adapter used by the dual-source ingestion audit.

This module reads already-ingested OpenAQ Parquet partitions. It does not call
the OpenAQ API, alter raw files, infer missing observations, or deduplicate rows.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable
import pandas as pd

REQUIRED = {"timestamp_utc", "parameter", "value", "unit", "sensor_id", "location_id"}

def read_openaq_file(path: str | Path) -> pd.DataFrame:
    """Read one OpenAQ Parquet file without changing source values.

    Parameters
    ----------
    path : str or Path
        Path to an existing OpenAQ Parquet partition.

    Returns
    -------
    pandas.DataFrame
        Source columns plus adapter provenance columns. Original columns are
        retained. `timestamp_source` is copied from timestamp_utc; it is not
        converted to IST or interpreted as period-end.
    """
    path = Path(path)
    frame = pd.read_parquet(path)
    missing = REQUIRED.difference(frame.columns)
    if missing:
        raise ValueError(f"{path}: missing OpenAQ columns: {sorted(missing)}")
    out = frame.copy()
    out["source"] = "OpenAQ"
    out["source_file"] = str(path)
    out["timestamp_source"] = out["timestamp_utc"]
    out["pollutant"] = out["parameter"].astype("string").str.lower()
    out["measurement_value"] = pd.to_numeric(out["value"], errors="coerce")
    out["measurement_unit"] = out["unit"].astype("string")
    out["source_sensor_id"] = out["sensor_id"].astype("string")
    out["source_location_id"] = out["location_id"].astype("string")
    return out

def read_openaq_tree(paths: Iterable[str | Path]) -> pd.DataFrame:
    """Read and concatenate a supplied collection of OpenAQ Parquet paths.

    Parameters
    ----------
    paths : iterable of str or Path
        Explicit file paths, usually discovered under the location/year tree.

    Returns
    -------
    pandas.DataFrame
        Concatenated source rows in input order. No sorting, filtering,
        deduplication, timezone conversion or gap filling is performed.
    """
    frames = [read_openaq_file(path) for path in paths]
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True, sort=False)