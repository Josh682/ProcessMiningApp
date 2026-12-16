"""Directly-Follows Graph (DFG) discovery and Disco-style filtering engine.

Pure Python domain layer — Zero Qt / GUI imports!
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from pm4py.algo.filtering.dfg.dfg_filtering import (
    filter_dfg_on_activities_percentage,
    filter_dfg_on_paths_percentage,
)

from core.models import (
    DfgActivityStats,
    DfgEdgeStats,
    DfgLayoutDirection,
    DfgMetricMode,
    DfgModel,
    FilteredDfgView,
    LoadedDataset,
)


def _ensure_sorted_df(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Return deterministically trace-sorted view of raw_df without mutating input."""
    if "_orig_idx" in raw_df.columns:
        return raw_df.sort_values(
            by=["case:concept:name", "time:timestamp", "_orig_idx"],
            ascending=[True, True, True],
            kind="mergesort",
        )
    return raw_df.sort_values(
        by=["case:concept:name", "time:timestamp"],
        ascending=[True, True],
        kind="mergesort",
    )


def build_dfg_model(dataset: LoadedDataset) -> DfgModel:
    """Build complete frequency & performance DFG statistics from a LoadedDataset."""
    raw_df = dataset.raw_df
    if raw_df.empty:
        return DfgModel(
            dataset_filename=dataset.overview.dataset_filename,
            total_cases=0,
            total_events=0,
            activities={},
            edges={},
            start_activities={},
            end_activities={},
        )

    ordered = _ensure_sorted_df(raw_df)
    cases = ordered["case:concept:name"].astype(str).to_numpy()
    acts = ordered["concept:name"].astype(str).to_numpy()
    ts_utc = pd.to_datetime(ordered["time:timestamp"], utc=True)
    ts_ns = ts_utc.dt.as_unit("ns").astype("int64").to_numpy()

    case_codes, _ = pd.factorize(cases, sort=False)
    act_codes, act_uniques = pd.factorize(acts, sort=False)
    act_names = [str(a) for a in act_uniques]

    total_events = int(len(ordered))
    is_boundary = np.empty(total_events, dtype=bool)
    is_boundary[0] = True
    if total_events > 1:
        is_boundary[1:] = case_codes[1:] != case_codes[:-1]

    is_end = np.empty(total_events, dtype=bool)
    is_end[-1] = True
    if total_events > 1:
        is_end[:-1] = is_boundary[1:]

    total_cases = int(is_boundary.sum())

    # Start & end activity counts (one per case)
    start_codes, start_counts = np.unique(act_codes[is_boundary], return_counts=True)
    start_activities: dict[str, int] = {
        act_names[int(code)]: int(cnt) for code, cnt in zip(start_codes, start_counts, strict=True)
    }

    end_codes, end_counts = np.unique(act_codes[is_end], return_counts=True)
    end_activities: dict[str, int] = {
        act_names[int(code)]: int(cnt) for code, cnt in zip(end_codes, end_counts, strict=True)
    }

    # Activity event & case counts via integer codes
    ev_codes, ev_counts = np.unique(act_codes, return_counts=True)
    act_abs_map = {act_names[int(c)]: int(cnt) for c, cnt in zip(ev_codes, ev_counts, strict=True)}

    act_case_df = pd.DataFrame({"case_code": case_codes, "act_code": act_codes}).drop_duplicates()
    case_grp = act_case_df.groupby("act_code", sort=False).size()
    act_case_map = {act_names[int(c)]: int(cnt) for c, cnt in case_grp.items()}

    activities: dict[str, DfgActivityStats] = {}
    for act in sorted(act_abs_map.keys()):
        abs_cnt = act_abs_map[act]
        case_cnt = act_case_map.get(act, 0)
        cov_pct = (case_cnt / float(total_cases) * 100.0) if total_cases > 0 else 0.0
        activities[act] = DfgActivityStats(
            activity=act,
            abs_count=abs_cnt,
            case_count=case_cnt,
            case_coverage_pct=cov_pct,
            start_count=start_activities.get(act, 0),
            end_count=end_activities.get(act, 0),
        )

    # Directly-follows transitions inside each case
    edges: dict[tuple[str, str], DfgEdgeStats] = {}
    if total_events > 1:
        same_case = ~is_boundary[1:]
        if np.any(same_case):
            dt_sec = np.maximum(0.0, (ts_ns[1:] - ts_ns[:-1])[same_case] / 1_000_000_000.0)
            edges_df = pd.DataFrame(
                {
                    "case_code": case_codes[1:][same_case],
                    "src": act_codes[:-1][same_case],
                    "dst": act_codes[1:][same_case],
                    "dt_sec": dt_sec,
                }
            )
            agg = edges_df.groupby(["src", "dst"], sort=False)["dt_sec"].agg(
                abs_count="size",
                mean_sec="mean",
                median_sec="median",
            )
            edge_cases = (
                edges_df[["src", "dst", "case_code"]]
                .drop_duplicates()
                .groupby(["src", "dst"], sort=False)
                .size()
            )
            agg["case_count"] = edge_cases

            for (src_code, dst_code), row in agg.iterrows():
                src_name = act_names[int(src_code)]
                dst_name = act_names[int(dst_code)]
                edges[(src_name, dst_name)] = DfgEdgeStats(
                    source=src_name,
                    target=dst_name,
                    abs_count=int(row["abs_count"]),
                    case_count=int(row["case_count"]),
                    mean_sec=float(row["mean_sec"]),
                    median_sec=float(row["median_sec"]),
                )

    return DfgModel(
        dataset_filename=dataset.overview.dataset_filename,
        total_cases=total_cases,
        total_events=total_events,
        activities=activities,
        edges=edges,
        start_activities=start_activities,
        end_activities=end_activities,
    )


def _metric_weight_for_activity(stat: DfgActivityStats, metric_mode: DfgMetricMode) -> int:
    """Return frequency weight used for Disco ranking of activities."""
    if metric_mode == DfgMetricMode.CASE_FREQUENCY:
        return stat.case_count
    return stat.abs_count


def _metric_weight_for_edge(stat: DfgEdgeStats, metric_mode: DfgMetricMode) -> int:
    """Return frequency weight used for Disco ranking of paths."""
    if metric_mode == DfgMetricMode.CASE_FREQUENCY:
        return stat.case_count
    return stat.abs_count


def filter_dfg_model(
    model: DfgModel,
    activities_pct: int = 100,
    paths_pct: int = 0,
    metric_mode: DfgMetricMode = DfgMetricMode.ABSOLUTE_FREQUENCY,
    rankdir: DfgLayoutDirection = DfgLayoutDirection.TOP_BOTTOM,
) -> FilteredDfgView:
    """Apply Disco-style Activities % and Paths % filtering to a DfgModel."""
    clamped_act_pct = max(0, min(100, int(activities_pct)))
    clamped_path_pct = max(0, min(100, int(paths_pct)))

    total_acts = len(model.activities)
    total_edges = len(model.edges)

    if total_acts == 0:
        return FilteredDfgView(
            activities_pct=clamped_act_pct,
            paths_pct=clamped_path_pct,
            metric_mode=metric_mode,
            rankdir=rankdir,
            visible_activities={},
            visible_edges={},
            visible_start_activities={},
            visible_end_activities={},
            total_activities_count=0,
            total_edges_count=0,
        )

    act_weights: dict[str, int] = {
        act: _metric_weight_for_activity(stat, metric_mode)
        for act, stat in model.activities.items()
    }
    edge_weights: dict[tuple[str, str], int] = {
        edge: _metric_weight_for_edge(stat, metric_mode)
        for edge, stat in model.edges.items()
    }
    sa_weights: dict[str, int] = dict(model.start_activities)
    ea_weights: dict[str, int] = dict(model.end_activities)

    if not edge_weights:
        # Single-event-per-case log (no direct transitions): filter activities cleanly
        if clamped_act_pct < 100 and len(act_weights) > 1:
            sorted_acts = sorted(act_weights.items(), key=lambda x: (x[1], x[0]), reverse=True)
            cut_idx = math.ceil((len(sorted_acts) - 1) * (clamped_act_pct / 100.0)) + 1
            kept_acts = {act for act, _ in sorted_acts[:cut_idx]}
        else:
            kept_acts = set(act_weights.keys())

        vis_acts = {a: model.activities[a] for a in sorted(kept_acts) if a in model.activities}
        vis_sa = {a: cnt for a, cnt in sa_weights.items() if a in vis_acts}
        vis_ea = {a: cnt for a, cnt in ea_weights.items() if a in vis_acts}
        return FilteredDfgView(
            activities_pct=clamped_act_pct,
            paths_pct=clamped_path_pct,
            metric_mode=metric_mode,
            rankdir=rankdir,
            visible_activities=vis_acts,
            visible_edges={},
            visible_start_activities=vis_sa,
            visible_end_activities=vis_ea,
            total_activities_count=total_acts,
            total_edges_count=0,
        )

    f_dfg: dict[Any, Any] = dict(edge_weights)
    f_sa: dict[Any, Any] = dict(sa_weights)
    f_ea: dict[Any, Any] = dict(ea_weights)
    f_acts: dict[Any, Any] = dict(act_weights)

    if clamped_act_pct < 100:
        f_dfg, f_sa, f_ea, f_acts = filter_dfg_on_activities_percentage(
            f_dfg,
            f_sa,
            f_ea,
            f_acts,
            percentage=clamped_act_pct / 100.0,
        )

    if clamped_path_pct < 100:
        f_dfg, f_sa, f_ea, f_acts = filter_dfg_on_paths_percentage(
            f_dfg,
            f_sa,
            f_ea,
            f_acts,
            percentage=clamped_path_pct / 100.0,
            keep_all_activities=True,
        )

    kept_act_names: set[str] = (
        {str(a) for a in f_acts}
        | {str(a) for a in f_sa}
        | {str(a) for a in f_ea}
        | {str(u) for (u, _) in f_dfg}
        | {str(v) for (_, v) in f_dfg}
    )

    visible_activities = {
        a: model.activities[a] for a in sorted(kept_act_names) if a in model.activities
    }
    visible_edges = {
        (str(u), str(v)): model.edges[(str(u), str(v))]
        for (u, v) in f_dfg
        if (str(u), str(v)) in model.edges
        and str(u) in visible_activities
        and str(v) in visible_activities
    }
    visible_sa = {
        str(a): int(cnt) for a, cnt in f_sa.items() if str(a) in visible_activities
    }
    visible_ea = {
        str(a): int(cnt) for a, cnt in f_ea.items() if str(a) in visible_activities
    }

    return FilteredDfgView(
        activities_pct=clamped_act_pct,
        paths_pct=clamped_path_pct,
        metric_mode=metric_mode,
        rankdir=rankdir,
        visible_activities=visible_activities,
        visible_edges=visible_edges,
        visible_start_activities=visible_sa,
        visible_end_activities=visible_ea,
        total_activities_count=total_acts,
        total_edges_count=total_edges,
    )
