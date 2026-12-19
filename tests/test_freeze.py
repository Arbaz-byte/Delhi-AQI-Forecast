"""Offline tests for aqi.freeze. Synthetic data, plus one check on the real export if present."""
import json
import os
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aqi import freeze as fz  # noqa: E402
from aqi import validation as v  # noqa: E402


def make(start="2025-09-29", periods=24 * 5):
    t = pd.date_range(start, periods=periods, freq="h")
    rng = np.random.default_rng(0)
    pm10 = rng.uniform(100, 300, periods).round(1)
    return pd.DataFrame({v.TIME: t, "pm10": pm10, "pm25": (pm10 / 2).round(1),
                         "available_from_ist": t + pd.Timedelta(hours=1), "source": "XKDR"})


@pytest.fixture
def interim(tmp_path):
    path = tmp_path / "interim.parquet"
    make().to_parquet(path, index=False)
    return path


def run(interim, tmp_path, **kw):
    return fz.freeze(interim, processed_root=tmp_path / "processed", root=tmp_path, **kw)


# ----------------------------------------------------------------------- flags
def test_flat_run_flags_every_hour_of_a_long_run():
    s = pd.Series([1, 5, 5, 5, 5, 5, 5, 2, 3.0])
    assert s.index[fz.flat_run_flags(s, 6)].tolist() == [1, 2, 3, 4, 5, 6]


def test_run_shorter_than_threshold_is_not_flagged():
    assert not fz.flat_run_flags(pd.Series([5, 5, 5, 5, 5, 1.0]), 6).any()


def test_missing_value_breaks_a_run_and_is_never_flagged():
    s = pd.Series([5, 5, 5, np.nan, 5, 5, 5.0])
    assert not fz.flat_run_flags(s, 4).any()
    assert not fz.flat_run_flags(pd.Series([np.nan] * 10), 3).any()


def test_flat_run_threshold_must_be_at_least_two():
    with pytest.raises(ValueError):
        fz.flat_run_flags(pd.Series([1.0, 1.0]), 1)


def test_high_value_flag_includes_985_and_ignores_missing():
    df = make(periods=4)
    df["pm25"] = [984.9, 985.0, np.nan, 1200.0]
    assert fz.add_flags(df).pm25_ge985.tolist() == [False, True, False, True]


def test_pm25_greater_than_pm10_needs_both_values():
    df = make(periods=4)
    df["pm25"] = [50, 80, np.nan, 90.0]
    df["pm10"] = [60, 70, 70, np.nan]
    assert fz.add_flags(df).pm25_gt_pm10.tolist() == [False, True, False, False]


def test_add_flags_keeps_values_and_does_not_modify_input():
    df = make()
    df.loc[3, "pm25"] = np.nan
    before = df.copy()
    out = fz.add_flags(df)
    pd.testing.assert_frame_equal(df, before)
    pd.testing.assert_frame_equal(out[list(df.columns)], df)
    assert list(out.columns[-5:]) == fz.FLAG_COLUMNS
    assert all(out[c].dtype == bool for c in fz.FLAG_COLUMNS)


# ----------------------------------------------------------------------- hashes
def test_content_hash_survives_a_parquet_round_trip(tmp_path):
    df = fz.add_flags(make())
    df.loc[2, "pm25"] = np.nan
    df.to_parquet(tmp_path / "a.parquet", index=False)
    assert fz.content_hash(pd.read_parquet(tmp_path / "a.parquet")) == fz.content_hash(df)


def test_content_hash_detects_changes():
    df = make()
    base = fz.content_hash(df)
    changed = df.copy(); changed.loc[5, "pm10"] += 0.1
    nan = df.copy(); nan.loc[5, "pm10"] = np.nan
    relabel = df.copy(); relabel.loc[0, "source"] = "OpenAQ"
    assert len({base, fz.content_hash(changed), fz.content_hash(nan), fz.content_hash(relabel)}) == 4


# ----------------------------------------------------------------------- freeze
def test_freeze_writes_data_and_manifest(interim, tmp_path):
    m = run(interim, tmp_path)
    folder = tmp_path / "processed" / "v1"
    frozen = pd.read_parquet(folder / "ashok_vihar_hourly_xkdr_v1.parquet")
    assert m["rows"] == len(frozen) == 120
    assert m["first_period_start_ist"] == "2025-09-29T00:00:00"
    assert m["last_period_start_ist"] == "2025-10-03T23:00:00"
    assert json.loads((folder / "manifest_v1.json").read_text())["content_hash"] == m["content_hash"]
    assert not list(folder.glob("*.tmp"))
    pd.testing.assert_frame_equal(frozen[list(make().columns)], make())


def test_manifest_splits_rows_into_roles(interim, tmp_path):
    roles = run(interim, tmp_path)["roles_by_time"]
    assert roles["development"]["rows"] == 48          # 29 and 30 Sep
    assert roles["final_test_winter"]["rows"] == 72    # 1 to 3 Oct
    assert roles["after_test_winter"]["rows"] == 0
    assert sum(r["rows"] for r in roles.values()) == 120


def test_manifest_counts_flags_and_records_threshold(tmp_path):
    df = make()
    df.loc[10:17, "pm10"] = 150.0                      # 8 identical hours
    df.loc[20, "pm25"] = 1000.0
    df.to_parquet(tmp_path / "i.parquet", index=False)
    flags = run(tmp_path / "i.parquet", tmp_path, min_hours=6)["flags"]
    assert flags["flat_run_min_hours"] == 6
    assert flags["pm10_flat_run"] == {"hours_flagged": 8, "runs": 1, "longest_run_hours": 8}
    assert flags["pm25_ge985"] == 1


def test_files_are_read_only(interim, tmp_path):
    run(interim, tmp_path)
    if os.name == "nt":
        pytest.skip("permission bits differ on Windows")
    for p in (tmp_path / "processed" / "v1").iterdir():
        assert not os.access(p, os.W_OK) or os.geteuid() == 0


def test_existing_version_is_never_overwritten(interim, tmp_path):
    run(interim, tmp_path)
    with pytest.raises(fz.FreezeError, match="never overwritten"):
        run(interim, tmp_path)


def test_bad_export_is_refused_and_nothing_is_written(tmp_path):
    make().drop(index=7).to_parquet(tmp_path / "bad.parquet", index=False)
    with pytest.raises(fz.FreezeError, match="structural checks"):
        run(tmp_path / "bad.parquet", tmp_path)
    assert not (tmp_path / "processed").exists()


def test_missing_interim_file_is_refused(tmp_path):
    with pytest.raises(fz.FreezeError, match="not found"):
        run(tmp_path / "nope.parquet", tmp_path)


def test_failed_write_leaves_no_partial_folder(interim, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(fz, "build_manifest", boom)
    with pytest.raises(OSError):
        run(interim, tmp_path)
    assert not (tmp_path / "processed" / "v1").exists()


# ----------------------------------------------------------------------- verify and load
def test_verify_and_load_return_the_frozen_data(interim, tmp_path):
    run(interim, tmp_path)
    df = fz.load_frozen("v1", tmp_path / "processed")
    assert len(df) == 120 and set(fz.FLAG_COLUMNS) <= set(df.columns)


def test_verify_fails_when_a_value_is_changed(interim, tmp_path):
    run(interim, tmp_path)
    path = tmp_path / "processed" / "v1" / "ashok_vihar_hourly_xkdr_v1.parquet"
    os.chmod(path, 0o644)
    df = pd.read_parquet(path)
    df.loc[0, "pm25"] += 1
    df.to_parquet(path, index=False)
    with pytest.raises(fz.FreezeError, match="values differ"):
        fz.verify_freeze("v1", tmp_path / "processed")


def test_verify_fails_when_rows_are_removed(interim, tmp_path):
    run(interim, tmp_path)
    path = tmp_path / "processed" / "v1" / "ashok_vihar_hourly_xkdr_v1.parquet"
    os.chmod(path, 0o644)
    pd.read_parquet(path).iloc[:-1].to_parquet(path, index=False)
    with pytest.raises(fz.FreezeError, match="row count"):
        fz.verify_freeze("v1", tmp_path / "processed")


def test_rewritten_file_with_same_values_only_warns(interim, tmp_path):
    run(interim, tmp_path)
    path = tmp_path / "processed" / "v1" / "ashok_vihar_hourly_xkdr_v1.parquet"
    os.chmod(path, 0o644)
    pd.read_parquet(path).to_parquet(path, index=False, compression="gzip")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert len(fz.verify_freeze("v1", tmp_path / "processed")) == 120
    assert any("re-written" in str(w.message) for w in caught)


def test_missing_freeze_is_reported(tmp_path):
    with pytest.raises(fz.FreezeError, match="incomplete or missing"):
        fz.verify_freeze("v9", tmp_path)


def test_command_line_freeze_then_verify(interim, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fz, "INTERIM_PATH", interim)
    monkeypatch.setattr(fz, "PROCESSED_ROOT", tmp_path / "processed")
    monkeypatch.setattr(fz, "ROOT", tmp_path)
    assert fz.main([]) == 0
    assert fz.main(["--verify"]) == 0
    assert fz.main([]) == 1                      # second freeze is refused
    assert "STOPPED" in capsys.readouterr().err


# ----------------------------------------------------------------------- real export
REAL = ROOT / "data" / "interim" / "ashok_vihar_hourly_xkdr.parquet"


@pytest.mark.skipif(not REAL.exists(), reason="real export not present")
def test_real_export_matches_notebook_findings(tmp_path):
    m = fz.freeze(REAL, processed_root=tmp_path / "processed", root=ROOT)
    assert m["rows"] == 76_863
    assert m["first_period_start_ist"] == "2018-02-01T08:00:00"
    assert m["last_period_start_ist"] == "2026-11-08T22:00:00"
    assert m["present_values"] == {"pm25": 73_419, "pm10": 74_005}
    assert m["flags"]["pm25_ge985"] == 1 and m["flags"]["pm10_ge985"] == 14   # notebook 03 section 2
    assert m["flags"]["pm25_gt_pm10"] == 44                                   # notebook 03 section 2
    assert sum(r["rows"] for r in m["roles_by_time"].values()) == 76_863
    assert len(fz.verify_freeze("v1", tmp_path / "processed")) == 76_863
