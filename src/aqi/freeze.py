"""Freeze the interim hourly export as an immutable, versioned dataset.

Run from the repository root:
    python -m aqi.freeze              # create data/processed/v1/
    python -m aqi.freeze --verify     # check an existing freeze

Reads  data/interim/ashok_vihar_hourly_xkdr.parquet
Writes data/processed/<version>/ashok_vihar_hourly_xkdr_<version>.parquet
    data/processed/<version>/manifest_<version>.json

Rules:
- Observed values are never changed, dropped or filled. Quality flags are added
  as separate boolean columns.
- An existing version is never overwritten. A new XKDR export is a new version.
- Downstream code loads the data only through ``load_frozen``, which refuses to
  return data whose content no longer matches the manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from aqi import validation as v

ROOT = Path(__file__).resolve().parents[2]
INTERIM_PATH = ROOT / "data" / "interim" / "ashok_vihar_hourly_xkdr.parquet"
PROCESSED_ROOT = ROOT / "data" / "processed"

VERSION = "v1"
HIGH_VALUE = 985.0            # µg/m³, possible reporting ceiling (notebook 03)
FLAT_RUN_MIN_HOURS = 6        # identical consecutive readings that count as a flat run

DEV_END = pd.Timestamp("2025-09-30 23:00")
TEST_WINTER = ("2025-26", pd.Timestamp("2025-10-01 00:00"), pd.Timestamp("2026-02-28 23:00"))

FLAG_COLUMNS = ["pm25_ge985", "pm10_ge985", "pm25_flat_run", "pm10_flat_run", "pm25_gt_pm10"]


class FreezeError(RuntimeError):
    """The export cannot be frozen, or a frozen dataset fails verification."""


# --------------------------------------------------------------------------- flags
def _run_sizes(s: pd.Series) -> pd.Series:
    """Length of the run of identical consecutive values each row belongs to.

    Missing values break a run: NaN never equals the previous value.
    """
    run_id = s.ne(s.shift()).cumsum()
    return s.groupby(run_id).transform("size")


def flat_run_flags(s: pd.Series, min_hours: int = FLAT_RUN_MIN_HOURS) -> pd.Series:
    """True for every hour inside a run of at least ``min_hours`` identical readings."""
    if min_hours < 2:
        raise ValueError("min_hours must be at least 2.")
    return s.notna() & (_run_sizes(s) >= min_hours)


def add_flags(df: pd.DataFrame, min_hours: int = FLAT_RUN_MIN_HOURS) -> pd.DataFrame:
    """Return a copy with the five boolean flag columns appended. Values are untouched."""
    out = df.copy()
    out["pm25_ge985"] = out["pm25"].ge(HIGH_VALUE)
    out["pm10_ge985"] = out["pm10"].ge(HIGH_VALUE)
    out["pm25_flat_run"] = flat_run_flags(out["pm25"], min_hours)
    out["pm10_flat_run"] = flat_run_flags(out["pm10"], min_hours)
    out["pm25_gt_pm10"] = out["pm25"].notna() & out["pm10"].notna() & (out["pm25"] > out["pm10"])
    return out


# --------------------------------------------------------------------------- hashes
def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def content_hash(df: pd.DataFrame) -> str:
    """Hash of the values, independent of how the Parquet file happens to be encoded."""
    digest = hashlib.sha256()
    for name in df.columns:
        col = df[name]
        if pd.api.types.is_datetime64_any_dtype(col):
            kind, data = "t", col.to_numpy(dtype="datetime64[ns]").astype("int64").tobytes()
        elif pd.api.types.is_bool_dtype(col):
            kind, data = "b", col.to_numpy(dtype="uint8").tobytes()
        elif pd.api.types.is_float_dtype(col):
            arr = col.to_numpy(dtype="float64")
            missing = np.isnan(arr)
            kind, data = "f", missing.tobytes() + np.where(missing, 0.0, arr).tobytes()
        elif pd.api.types.is_integer_dtype(col):
            kind, data = "i", col.to_numpy(dtype="int64").tobytes()
        else:
            kind, data = "s", "\x1f".join(col.astype(str)).encode("utf-8")
        digest.update(f"{name}|{kind}|{len(df)}|".encode())
        digest.update(data)
    return digest.hexdigest()


# --------------------------------------------------------------------------- manifest
def _git_commit(root: Path) -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _flat_run_stats(s: pd.Series, min_hours: int) -> dict:
    sizes = _run_sizes(s)
    flagged = s.notna() & (sizes >= min_hours)
    run_id = s.ne(s.shift()).cumsum()
    runs = sizes[flagged].groupby(run_id[flagged]).first()
    return {"hours_flagged": int(flagged.sum()), "runs": int(len(runs)),
            "longest_run_hours": int(runs.max()) if len(runs) else 0}


def build_manifest(df: pd.DataFrame, frozen: pd.DataFrame, *, version: str, interim_path: Path,
                   parquet_path: Path, min_hours: int, root: Path) -> dict:
    t = df[v.TIME]
    test_rows = t.between(TEST_WINTER[1], TEST_WINTER[2])
    dev_rows = t <= DEV_END
    after_rows = t > TEST_WINTER[2]
    return {
        "version": version,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_commit(root),
        "station": {"name": "Ashok Vihar, Delhi - DPCC", "xkdr_site": "site_1420"},
        "source": {
            "dataset": "India Air Quality Database, XKDR Forum",
            "network": "CPCB CAAQM",
            "licence": "CC BY 4.0",
            "attribution": "India Air Quality Database, XKDR Forum; source: Central Pollution Control Board (CPCB) CAAQM network",
            "role": "historical source for training, validation and evaluation only; not a live feed",
            "provider_data_ends": "2026-11-08 (all 59 Delhi stations)",
        },
        "interim_file": {"path": str(interim_path.relative_to(root)) if interim_path.is_relative_to(root) else str(interim_path),
                         "sha256": file_sha256(interim_path)},
        "frozen_file": {"path": parquet_path.name, "sha256": file_sha256(parquet_path)},
        "content_hash": content_hash(frozen),
        "rows": int(len(frozen)),
        "columns": {c: str(frozen[c].dtype) for c in frozen.columns},
        "first_period_start_ist": t.min().isoformat(),
        "last_period_start_ist": t.max().isoformat(),
        "timestamp_convention": "naive IST, start of the hour (XKDR /v1/meta)",
        "availability_rule": "available_from_ist = period_start_ist + 1 hour",
        "present_values": {p: int(df[p].notna().sum()) for p in v.POLLUTANTS},
        "missing_values": {p: int(df[p].isna().sum()) for p in v.POLLUTANTS},
        "roles_by_time": {
            "development": {"rows": int(dev_rows.sum()), "end": DEV_END.isoformat()},
            "final_test_winter": {"name": TEST_WINTER[0], "rows": int(test_rows.sum()),
                                  "start": TEST_WINTER[1].isoformat(), "end": TEST_WINTER[2].isoformat(),
                                  "use": "run once, after the model is fixed"},
            "after_test_winter": {"rows": int(after_rows.sum()), "role": "unassigned"},
        },
        "flags": {
            "note": "Flags mark hours to inspect. No value was changed, dropped or filled.",
            "high_value_threshold": HIGH_VALUE,
            "flat_run_min_hours": min_hours,
            "pm25_ge985": int(frozen["pm25_ge985"].sum()),
            "pm10_ge985": int(frozen["pm10_ge985"].sum()),
            "pm25_flat_run": _flat_run_stats(df["pm25"], min_hours),
            "pm10_flat_run": _flat_run_stats(df["pm10"], min_hours),
            "pm25_gt_pm10": int(frozen["pm25_gt_pm10"].sum()),
        },
    }


# --------------------------------------------------------------------------- freeze
def _paths(version: str, processed_root: Path) -> tuple[Path, Path, Path]:
    folder = processed_root / version
    return folder, folder / f"ashok_vihar_hourly_xkdr_{version}.parquet", folder / f"manifest_{version}.json"


def _read_only(path: Path) -> None:
    try:
        os.chmod(path, 0o444)
    except OSError:
        pass


def freeze(interim_path: Path | None = None, version: str = VERSION, processed_root: Path | None = None,
           min_hours: int = FLAT_RUN_MIN_HOURS, root: Path | None = None) -> dict:
    """Create a frozen version. Raises FreezeError rather than overwrite or accept a bad export."""
    interim_path = interim_path or INTERIM_PATH
    processed_root = processed_root or PROCESSED_ROOT
    root = root or ROOT
    folder, parquet_path, manifest_path = _paths(version, processed_root)
    if folder.exists():
        raise FreezeError(f"{folder} already exists. A frozen version is never overwritten; "
                          f"use a new version name (for example v2) if the source data changed.")
    if not interim_path.exists():
        raise FreezeError(f"Interim file not found: {interim_path}")

    df = pd.read_parquet(interim_path)
    checks = v.check_export(df)
    failed = checks[checks.result != "PASS"].rule.tolist()
    if failed:
        raise FreezeError(f"The export fails structural checks, so it was not frozen: {failed}")

    frozen = add_flags(df, min_hours)
    folder.mkdir(parents=True)
    parquet_tmp = parquet_path.with_name(parquet_path.name + ".tmp")
    manifest_tmp = manifest_path.with_name(manifest_path.name + ".tmp")
    try:
        frozen.to_parquet(parquet_tmp, index=False)
        parquet_tmp.replace(parquet_path)
        manifest = build_manifest(df, frozen, version=version, interim_path=interim_path,
                                  parquet_path=parquet_path, min_hours=min_hours, root=root)
        manifest_tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        manifest_tmp.replace(manifest_path)
    except Exception:
        for leftover in (parquet_tmp, manifest_tmp, parquet_path, manifest_path):
            leftover.unlink(missing_ok=True)
        folder.rmdir()
        raise
    _read_only(parquet_path)
    _read_only(manifest_path)
    return manifest


# --------------------------------------------------------------------------- verify and load
def verify_freeze(version: str = VERSION, processed_root: Path | None = None) -> pd.DataFrame:
    """Return the frozen data if it matches its manifest; otherwise raise FreezeError."""
    processed_root = processed_root or PROCESSED_ROOT
    folder, parquet_path, manifest_path = _paths(version, processed_root)
    if not manifest_path.exists() or not parquet_path.exists():
        raise FreezeError(f"Frozen dataset {version} is incomplete or missing in {folder}.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    df = pd.read_parquet(parquet_path)

    problems = []
    if len(df) != manifest["rows"]:
        problems.append(f"row count {len(df):,} differs from the manifest ({manifest['rows']:,})")
    if content_hash(df) != manifest["content_hash"]:
        problems.append("the values differ from the frozen version")
    if problems:
        raise FreezeError(f"{version} failed verification: " + "; ".join(problems))
    if file_sha256(parquet_path) != manifest["frozen_file"]["sha256"]:
        warnings.warn(f"{version}: the Parquet file was re-written but its values are identical to the freeze.")
    return df


def load_frozen(version: str = VERSION, processed_root: Path | None = None) -> pd.DataFrame:
    """The only supported way for later stages to read the hourly series."""
    return verify_freeze(version, processed_root)


# --------------------------------------------------------------------------- command line
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Freeze or verify the hourly XKDR export.")
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--flat-hours", type=int, default=FLAT_RUN_MIN_HOURS,
                        help="identical consecutive readings that count as a flat run")
    parser.add_argument("--verify", action="store_true", help="verify an existing freeze instead of creating one")
    args = parser.parse_args(argv)
    try:
        if args.verify:
            df = verify_freeze(args.version)
            print(f"OK: {args.version} matches its manifest ({len(df):,} rows).")
            return 0
        m = freeze(version=args.version, min_hours=args.flat_hours)
    except FreezeError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return 1
    print(f"Frozen {m['version']}: {m['rows']:,} rows, {m['first_period_start_ist']} to {m['last_period_start_ist']}")
    print(f"  content hash {m['content_hash'][:16]}...  file sha256 {m['frozen_file']['sha256'][:16]}...")
    print(f"  flags: {json.dumps(m['flags'])}")
    print(f"  folder: {PROCESSED_ROOT / args.version}  (read-only; commit the manifest)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
