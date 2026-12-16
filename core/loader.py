"""F01: XES / XES.GZ parsing via PM4Py, schema validation, and deterministic normalization."""

from __future__ import annotations

import gzip
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pm4py

from core.models import (
    EmptyEventLogError,
    InvalidXESFormatError,
    MissingRequiredColumnsError,
    XESFileNotFoundError,
)

REQUIRED_COLUMNS: tuple[str, ...] = (
    "case:concept:name",
    "concept:name",
    "time:timestamp",
)
OPTIONAL_COLUMNS: tuple[str, ...] = (
    "lifecycle:transition",
    "org:resource",
)
CANONICAL_RESOURCE_NA_VALUES: frozenset[str] = frozenset({"", "nan", "none", "null", "<na>"})
_EVENT_START_RE = re.compile(r"<event\b")
_EVENT_END_RE = re.compile(r"</event>")
_GLOBAL_START_RE = re.compile(r"<global\b")
_GLOBAL_END_RE = re.compile(r"</global>")
_EVENT_BLOCK_RE = re.compile(r"<event\b[^>]*>(.*?)</event>", re.DOTALL)
_TS_ATTR_RE = re.compile(
    r"""<date\b[^>]*?(?:key=["']time:timestamp["'][^>]*?value=["']([^"']+)["']"""
    r"""|value=["']([^"']+)["'][^>]*?key=["']time:timestamp["'])"""
)
_TZ_SUFFIX_RE = re.compile(r"(Z|[+-]\d{2}:?\d{2})$", re.IGNORECASE)


def parse_iso_tz_offset_minutes(ts_str: str) -> int:
    """Parse timezone offset in minutes from an ISO-8601 timestamp string."""
    match = _TZ_SUFFIX_RE.search(ts_str.strip())
    if not match:
        return 0
    token = match.group(1).upper()
    if token == "Z":
        return 0
    sign = 1 if token[0] == "+" else -1
    digits = token[1:].replace(":", "")
    if len(digits) != 4 or not digits.isdigit():
        return 0
    hours = int(digits[:2])
    mins = int(digits[2:])
    return sign * (hours * 60 + mins)


def format_tz_offset_str(offset_min: int) -> str:
    """Format an integer minute offset as UTC or UTC±HH:MM."""
    if offset_min == 0:
        return "UTC"
    sign = "+" if offset_min > 0 else "-"
    abs_min = abs(int(offset_min))
    hh, mm = divmod(abs_min, 60)
    return f"UTC{sign}{hh:02d}:{mm:02d}"


def format_tz_offset_summary(offsets: Any) -> str:
    """Summarize unique original timezone offsets observed in an event log."""
    if offsets is None or len(offsets) == 0:
        return "UTC"
    unique_vals = sorted({int(v) for v in pd.Series(offsets).dropna().unique()})
    if not unique_vals:
        return "UTC"
    return " / ".join(format_tz_offset_str(v) for v in unique_vals[:4])


def _extract_original_tz_offsets_min(
    path: Path, expected_count: int
) -> np.ndarray[Any, np.dtype[np.int16]] | None:
    """Scan raw XES/XES.GZ XML in event order to preserve original per-event timezone offsets."""
    if expected_count <= 0 or not path.exists():
        return None

    is_gz = path.name.lower().endswith(".gz")
    offsets: list[int] = []

    try:
        opener = gzip.open if is_gz else open
        with opener(path, "rt", encoding="utf-8", errors="ignore") as handle:
            in_global = False
            in_event = False
            for line in handle:
                if in_global:
                    if _GLOBAL_END_RE.search(line):
                        in_global = False
                    continue
                if _GLOBAL_START_RE.search(line):
                    if not _GLOBAL_END_RE.search(line):
                        in_global = True
                    continue

                # Fast path for single-line / inline <event>...</event> blocks
                if "<event" in line and "</event>" in line and not in_event:
                    blocks = _EVENT_BLOCK_RE.findall(line)
                    if blocks:
                        for block in blocks:
                            ts_m = _TS_ATTR_RE.search(block)
                            raw_val = (ts_m.group(1) or ts_m.group(2)) if ts_m else ""
                            offsets.append(
                                parse_iso_tz_offset_minutes(raw_val) if raw_val else 0
                            )
                        continue

                if not in_event:
                    if _EVENT_START_RE.search(line):
                        in_event = True
                    else:
                        continue

                ts_m = _TS_ATTR_RE.search(line)
                if ts_m:
                    raw_val = ts_m.group(1) or ts_m.group(2)
                    offsets.append(parse_iso_tz_offset_minutes(raw_val))

                if _EVENT_END_RE.search(line):
                    in_event = False
    except OSError:
        return None

    if len(offsets) != expected_count:
        return None
    return np.asarray(offsets, dtype=np.int16)


def _validate_physical_file(path: Path) -> None:
    """Verify the XES/XES.GZ file exists, is non-empty, and has a supported extension."""
    if not path.exists() or not path.is_file():
        raise XESFileNotFoundError(path, detail="File tidak ditemukan.")
    if path.stat().st_size <= 0:
        raise XESFileNotFoundError(path, detail="Ukuran file 0 byte.")

    lower_name = path.name.lower()
    if not (lower_name.endswith(".xes") or lower_name.endswith(".xes.gz")):
        raise InvalidXESFormatError(
            f"Format file tidak didukung: '{path.name}'. Harap pilih file .xes atau .xes.gz."
        )


def _normalize_required_string_col(df: pd.DataFrame, col_name: str) -> pd.Series[Any]:
    """Ensure a required string column has no nulls/empty strings and is stripped."""
    series = df[col_name]
    if series.isna().any():
        raise InvalidXESFormatError(
            f"Kolom wajib '{col_name}' mengandung nilai kosong (NaN/None)."
        )
    normalized = series.astype(str).str.strip()
    if (normalized == "").any() or normalized.str.lower().isin({"nan", "none"}).any():
        raise InvalidXESFormatError(
            f"Kolom wajib '{col_name}' mengandung nilai string kosong atau tidak valid."
        )
    return normalized


def _normalize_resource_series(series: pd.Series[Any]) -> pd.Series[Any]:
    """Normalize empty, whitespace-only, or literal 'nan'/'none' resources to pd.NA."""
    is_na_mask = series.isna()
    as_str = series.astype(str).str.strip()
    empty_mask = is_na_mask | as_str.str.lower().isin(CANONICAL_RESOURCE_NA_VALUES)
    cleaned = as_str.mask(empty_mask, pd.NA)
    return cleaned.astype("string")


def load_xes_raw(
    file_path: str | Path,
) -> tuple[pd.DataFrame, bool, bool, tuple[str, ...]]:
    """Parse .xes/.xes.gz via PM4Py, validate columns, normalize UTC, and stable-sort.

    Returns:
        (raw_df, has_lifecycle, has_resource, detected_columns)
    """
    path = Path(file_path)
    _validate_physical_file(path)

    try:
        log = pm4py.read_xes(str(path))
        if isinstance(log, pd.DataFrame):
            df = log.copy()
        else:
            df = pm4py.convert_to_dataframe(log)
    except Exception as exc:
        raise InvalidXESFormatError(
            f"Gagal membaca file XES '{path.name}'. "
            "File mungkin rusak atau bukan format XES valid.",
            detail=str(exc),
        ) from exc

    if df.empty:
        raise EmptyEventLogError()

    detected_cols = tuple(str(col) for col in df.columns)

    # Embed _orig_idx and original per-event timezone offset before sorting
    df["_orig_idx"] = np.arange(len(df), dtype=np.int64)
    orig_offsets = _extract_original_tz_offsets_min(path, len(df))
    df["_orig_tz_offset_min"] = (
        orig_offsets if orig_offsets is not None else np.zeros(len(df), dtype=np.int16)
    )

    missing_required = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_required:
        raise MissingRequiredColumnsError(missing_required)

    has_lifecycle = "lifecycle:transition" in df.columns
    has_resource = "org:resource" in df.columns

    df["case:concept:name"] = _normalize_required_string_col(df, "case:concept:name")
    df["concept:name"] = _normalize_required_string_col(df, "concept:name")

    try:
        df["time:timestamp"] = pd.to_datetime(
            df["time:timestamp"], utc=True, errors="raise"
        ).dt.as_unit("ns")
    except Exception as exc:
        raise InvalidXESFormatError(
            "Kolom 'time:timestamp' mengandung format waktu yang tidak dapat dikonversi ke UTC.",
            detail=str(exc),
        ) from exc

    if df["time:timestamp"].isna().any():
        raise InvalidXESFormatError("Kolom 'time:timestamp' mengandung nilai NaT (waktu kosong).")

    if has_lifecycle:
        lifecycle_na = df["lifecycle:transition"].isna()
        lifecycle_str = df["lifecycle:transition"].astype(str).str.strip()
        df["lifecycle:transition"] = lifecycle_str.mask(
            lifecycle_na | (lifecycle_str == ""), pd.NA
        ).astype("string")
    else:
        df["lifecycle:transition"] = pd.Series(pd.NA, index=df.index, dtype="string")

    if has_resource:
        df["org:resource"] = _normalize_resource_series(df["org:resource"])
    else:
        df["org:resource"] = pd.Series(pd.NA, index=df.index, dtype="string")

    # Deterministic stable sort: preserves _orig_idx order for identical timestamps
    df = df.sort_values(
        by=["case:concept:name", "time:timestamp", "_orig_idx"],
        ascending=[True, True, True],
        kind="mergesort",
    ).reset_index(drop=True)

    return df, has_lifecycle, has_resource, detected_cols
