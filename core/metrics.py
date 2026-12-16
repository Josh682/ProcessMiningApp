"""F02: Pre-computation of CaseSummaryTable, ActivityFrequencyTable, and LogOverview."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from core.loader import format_tz_offset_summary, load_xes_raw
from core.models import LoadedDataset, LogOverview


def compute_case_summary(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Compute CaseSummaryTable from complete, deterministically sorted traces.

    Assumes raw_df is sorted by (case:concept:name, time:timestamp, _orig_idx).
    If called directly in tests with unsorted raw_df, sorts a local view first
    without mutating the caller's DataFrame.
    """
    if raw_df.empty:
        return pd.DataFrame(
            columns=[
                "case_id",
                "event_count",
                "start_time",
                "end_time",
                "cycle_time_days",
                "first_activity",
                "last_activity",
            ]
        )

    ordered = raw_df.sort_values(
        by=["case:concept:name", "time:timestamp", "_orig_idx"],
        ascending=[True, True, True],
        kind="mergesort",
    )

    grouped = ordered.groupby("case:concept:name", sort=True, observed=True)
    summary = grouped.agg(
        event_count=("concept:name", "size"),
        start_time=("time:timestamp", "first"),
        end_time=("time:timestamp", "last"),
        first_activity=("concept:name", "first"),
        last_activity=("concept:name", "last"),
    ).reset_index()

    summary = summary.rename(columns={"case:concept:name": "case_id"})
    summary["event_count"] = summary["event_count"].astype("int32")
    summary["cycle_time_days"] = (
        (summary["end_time"] - summary["start_time"]).dt.total_seconds() / 86400.0
    ).astype("float64")

    return summary[
        [
            "case_id",
            "event_count",
            "start_time",
            "end_time",
            "cycle_time_days",
            "first_activity",
            "last_activity",
        ]
    ]


def compute_activity_frequency(raw_df: pd.DataFrame, total_cases: int) -> pd.DataFrame:
    """Compute ActivityFrequencyTable ordered descending by event_count."""
    if raw_df.empty:
        return pd.DataFrame(
            columns=["activity_name", "event_count", "case_count", "case_coverage_pct"]
        )

    freq = (
        raw_df.groupby("concept:name", sort=False, observed=True)
        .agg(
            event_count=("concept:name", "size"),
            case_count=("case:concept:name", "nunique"),
        )
        .reset_index()
        .rename(columns={"concept:name": "activity_name"})
    )

    freq["event_count"] = freq["event_count"].astype("int64")
    freq["case_count"] = freq["case_count"].astype("int64")
    if total_cases > 0:
        freq["case_coverage_pct"] = (freq["case_count"] / float(total_cases) * 100.0).astype(
            "float64"
        )
    else:
        freq["case_coverage_pct"] = 0.0

    freq = freq.sort_values(
        by=["event_count", "activity_name"],
        ascending=[False, True],
        kind="mergesort",
    ).reset_index(drop=True)

    return freq[["activity_name", "event_count", "case_count", "case_coverage_pct"]]


def build_loaded_dataset(file_path: str | Path) -> LoadedDataset:
    """Facade: parse XES once, pre-compute case & activity summaries, and assemble LoadedDataset."""
    path = Path(file_path)
    raw_df, has_lifecycle, has_resource, detected_cols = load_xes_raw(path)
    case_summary_df = compute_case_summary(raw_df)

    total_cases = int(len(case_summary_df))
    total_events = int(len(raw_df))
    activity_freq_df = compute_activity_frequency(raw_df, total_cases=total_cases)

    tz_label = (
        format_tz_offset_summary(raw_df["_orig_tz_offset_min"])
        if "_orig_tz_offset_min" in raw_df.columns
        else "UTC"
    )

    overview = LogOverview(
        dataset_filename=path.name,
        total_cases=total_cases,
        total_events=total_events,
        start_time_utc=raw_df["time:timestamp"].min().to_pydatetime(),
        end_time_utc=raw_df["time:timestamp"].max().to_pydatetime(),
        mean_cycle_time_days=float(case_summary_df["cycle_time_days"].mean()),
        median_cycle_time_days=float(case_summary_df["cycle_time_days"].median()),
        detected_attributes=detected_cols,
        has_lifecycle=has_lifecycle,
        has_resource=has_resource,
        warnings=(),
        unique_activities=int(len(activity_freq_df)),
        original_tz_label=tz_label,
    )

    return LoadedDataset(
        file_path=path,
        overview=overview,
        raw_df=raw_df,
        case_summary_df=case_summary_df,
        activity_freq_df=activity_freq_df,
    )


def extract_case_trace(
    dataset: LoadedDataset,
    case_id: str,
    highlight_indices: set[int] | None = None,
) -> pd.DataFrame:
    """Extract complete chronological trace for a case with optional highlight badges."""
    cid_clean = str(case_id).strip()
    raw_df = dataset.raw_df

    trace = raw_df[raw_df["case:concept:name"] == cid_clean]
    if trace.empty:
        empty_df = pd.DataFrame(
            columns=[
                "step_no",
                "_orig_idx",
                "time:timestamp",
                "concept:name",
                "lifecycle:transition",
                "org:resource",
                "is_evidence",
                "evidence_badge",
            ]
        )
        empty_df["step_no"] = empty_df["step_no"].astype("int32")
        empty_df["_orig_idx"] = empty_df["_orig_idx"].astype("int64")
        empty_df["is_evidence"] = empty_df["is_evidence"].astype("bool")
        return empty_df

    sorted_trace = trace.sort_values(
        by=["time:timestamp", "_orig_idx"],
        ascending=[True, True],
        kind="mergesort",
    ).reset_index(drop=True)

    k = len(sorted_trace)
    step_nos = np.arange(1, k + 1, dtype=np.int32)
    time_strs = (
        sorted_trace["time:timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S.%f").str[:-3] + " UTC"
    )

    life_strs = sorted_trace["lifecycle:transition"].fillna("-").astype(str)
    res_strs = sorted_trace["org:resource"].fillna("-").astype(str)

    hl = highlight_indices or set()
    is_ev = sorted_trace["_orig_idx"].isin(hl)
    badges = np.where(is_ev, "[EVIDENCE]", "")

    return pd.DataFrame(
        {
            "step_no": step_nos,
            "_orig_idx": sorted_trace["_orig_idx"].astype("int64"),
            "time:timestamp": time_strs.astype("string"),
            "concept:name": sorted_trace["concept:name"].astype("string"),
            "lifecycle:transition": life_strs.astype("string"),
            "org:resource": res_strs.astype("string"),
            "is_evidence": is_ev.astype("bool"),
            "evidence_badge": pd.Series(badges, dtype="string"),
        }
    )
