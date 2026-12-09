""" 
An adapter is a small translation layer between a data source’s own format and the format the rest of the project expects.
OpenAQ and XKDR label and structure their data differently, so the adapters give downstream code a consistent set of fields to work with.

1. OpenAQ adapter (openaq_adapter.py) reads an existing Parquet file, checks that required columns are present, 
   and adds common fields such as timestamp_source, pollutant, measurement_value, and source IDs.

2. XKDR adapter (xkdr_adapter.py) reads CSV, text, or Parquet files. Since XKDR column names can vary, 
it supports explicit column mappings or unambiguous aliases, then adds the same kind of common fields.

We call an adapter when we want to bring a source file into the project’s shared data shape without each downstream step needing to know that source’s schema. 
The adapters preserve the original columns and add provenance; they don’t call the sources’ APIs, deduplicate, fill gaps, or convert time zones.

There are also *_tree helpers to read several supplied files and concatenate them.
From the call-site search, these are currently used by tests and by those helpers—not yet by another production pipeline entry point.
"""

import warnings
from pathlib import Path
import pandas as pd
import pytest

from aqi.ingest.openaq_adapter import read_openaq_file
from aqi.ingest.xkdr_adapter import read_xkdr_file

def test_openaq_adapter_preserves_rows_and_adds_common_fields(tmp_path, monkeypatch):
    frame = pd.DataFrame({
        "timestamp_utc": ["2025-01-01T00:00:00Z"],
        "parameter": ["pm25"], "value": [42.0], "unit": ["µg/m³"],
        "sensor_id": [26032], "location_id": [8917],
    })
    path = tmp_path / "openaq.parquet"
    monkeypatch.setattr(pd, "read_parquet", lambda _path: frame.copy())
    out = read_openaq_file(path)
    assert len(out) == 1
    assert out.loc[0, "measurement_value"] == 42
    assert out.loc[0, "source"] == "OpenAQ"
    assert out.loc[0, "timestamp_source"] == frame.loc[0, "timestamp_utc"]

def test_openaq_adapter_fails_on_missing_required_columns(tmp_path, monkeypatch):
    path = tmp_path / "bad.parquet"
    monkeypatch.setattr(pd, "read_parquet", lambda _path: pd.DataFrame({"value": [1]}))
    with pytest.raises(ValueError, match="missing OpenAQ columns"):
        read_openaq_file(path)

def test_xkdr_adapter_reads_explicit_mapping_and_preserves_source_values(tmp_path):
    frame = pd.DataFrame({
        "observation_time": ["2026-11-01 00:00:00", "2026-11-01 01:00:00"],
        "pollutant_name": ["PM2.5", "PM10"], "concentration_value": [73, 138],
        "unit_label": ["µg/m³", "µg/m³"], "site_id": ["site_1420"] * 2,
    })
    path = tmp_path / "xkdr.csv"
    frame.to_csv(path, index=False)
    out = read_xkdr_file(path, {
        "timestamp": "observation_time", "pollutant": "pollutant_name",
        "value": "concentration_value", "unit": "unit_label", "station": "site_id",
    })
    assert len(out) == 2
    assert out["pollutant"].tolist() == ["pm2.5", "pm10"]
    assert out["measurement_value"].tolist() == [73, 138]
    assert out["source_location_id"].eq("site_1420").all()

def test_xkdr_adapter_rejects_ambiguous_schema(tmp_path):
    path = tmp_path / "ambiguous.csv"
    pd.DataFrame({
        "timestamp": ["2026-01-01"], "datetime": ["2026-01-01"],
        "pollutant": ["PM2.5"], "value": [10],
    }).to_csv(path, index=False)
    with pytest.raises(ValueError, match="uniquely"):
        read_xkdr_file(path)

def test_xkdr_adapter_does_not_drop_unparseable_timestamps(tmp_path):
    path = tmp_path / "xkdr.csv"
    pd.DataFrame({
        "timestamp": ["bad", "2026-01-01 01:00"],
        "pollutant": ["PM2.5", "PM2.5"], "value": [5, 6],
    }).to_csv(path, index=False)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = read_xkdr_file(path)

    assert len(out) == 2
    assert out["timestamp_parsed"].isna().sum() == 1
    assert not any("Could not infer format" in str(warning.message) for warning in caught)
