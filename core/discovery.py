"""F09: Process discovery via PM4Py (Alpha Miner & Inductive Miner) on consistent event logs.

Pure Python domain layer — Zero Qt / GUI imports!
"""

from __future__ import annotations

import time
from typing import Any

import pandas as pd
import pm4py

from core.models import (
    DiscoveryAlgorithm,
    DiscoveryConfig,
    DiscoveryError,
    DiscoveryResult,
    EmptyEventLogError,
    LoadedDataset,
    PetriNetSummary,
)
from core.petri_net_renderer import render_petri_net_assets


def prepare_pm4py_event_dataframe(
    dataset: LoadedDataset,
    config: DiscoveryConfig,
) -> tuple[pd.DataFrame, int, int, int, bool, str]:
    """Prepare a deterministic, consistent DataFrame for PM4Py discovery & evaluation.

    Uses identical ordering and preprocessing regardless of selected discovery algorithm.
    """
    if dataset.raw_df.empty:
        raise EmptyEventLogError(
            "Dataset kosong; tidak dapat menjalankan process discovery."
        )

    raw_df = dataset.raw_df
    total_cases = int(dataset.overview.total_cases)

    is_subset = False
    subset_label = f"Full Event Log ({total_cases:,} cases)"

    if (
        config.use_subset
        and config.subset_case_limit is not None
        and 0 < config.subset_case_limit < total_cases
    ):
        selected_cases = sorted(raw_df["case:concept:name"].astype(str).unique())[
            : config.subset_case_limit
        ]
        selected_set = set(selected_cases)
        working_df = raw_df[raw_df["case:concept:name"].isin(selected_set)].copy()
        is_subset = True
        subset_label = (
            f"Subset deterministik: {len(selected_cases):,} dari {total_cases:,} cases"
        )
    else:
        working_df = raw_df.copy()

    # Maintain exact deterministic trace/event order via (case_id, timestamp, _orig_idx)
    if "_orig_idx" in working_df.columns:
        working_df = working_df.sort_values(
            by=["case:concept:name", "time:timestamp", "_orig_idx"],
            ascending=[True, True, True],
            kind="mergesort",
        )
    else:
        working_df = working_df.sort_values(
            by=["case:concept:name", "time:timestamp"],
            ascending=[True, True],
            kind="mergesort",
        )

    eval_df = working_df.drop(
        columns=["_orig_idx", "_orig_tz_offset_min"], errors="ignore"
    ).reset_index(drop=True)
    eval_df["case:concept:name"] = eval_df["case:concept:name"].astype(str)
    eval_df["concept:name"] = eval_df["concept:name"].astype(str)
    eval_df["time:timestamp"] = pd.to_datetime(eval_df["time:timestamp"], utc=True)

    eval_cases = int(eval_df["case:concept:name"].nunique())
    eval_events = int(len(eval_df))
    eval_activities = int(eval_df["concept:name"].nunique())

    return eval_df, eval_cases, eval_events, eval_activities, is_subset, subset_label


def _format_marking_labels(marking: Any) -> tuple[str, ...]:
    """Extract sorted readable place labels from a PM4Py Marking."""
    if not marking:
        return ()
    labels: list[str] = []
    for place, tokens in marking.items():
        name = str(getattr(place, "name", place))
        labels.append(name if int(tokens) == 1 else f"{name}:{int(tokens)}")
    return tuple(sorted(labels))


def summarize_petri_net(
    net: Any,
    initial_marking: Any,
    final_marking: Any,
) -> PetriNetSummary:
    """Compute structural counts and marking labels for a PM4Py Petri net."""
    places: Any = getattr(net, "places", ())
    transitions: Any = getattr(net, "transitions", ())
    arcs: Any = getattr(net, "arcs", ())

    visible_count = sum(1 for t in transitions if getattr(t, "label", None) is not None)
    silent_count = len(transitions) - visible_count

    return PetriNetSummary(
        places_count=len(places),
        transitions_count=len(transitions),
        visible_transitions_count=visible_count,
        silent_transitions_count=silent_count,
        arcs_count=len(arcs),
        initial_marking_labels=_format_marking_labels(initial_marking),
        final_marking_labels=_format_marking_labels(final_marking),
    )


def run_process_discovery(
    dataset: LoadedDataset,
    config: DiscoveryConfig,
    render: bool = True,
) -> DiscoveryResult:
    """Run Alpha, Heuristics, or Inductive Miner via PM4Py and optionally render SVG/PNG.

    `discovery_time_sec` strictly measures only the PM4Py discovery invocation
    (excluding XES import and visual rendering).
    """
    eval_df, eval_cases, eval_events, eval_activities, is_subset, subset_label = (
        prepare_pm4py_event_dataframe(dataset, config)
    )

    try:
        if config.algorithm == DiscoveryAlgorithm.ALPHA_MINER:
            algorithm_label = "Alpha Miner"
            parameters_label = "Default PM4Py parameters"
            t0 = time.perf_counter()
            net, im, fm = pm4py.discover_petri_net_alpha(eval_df)
            discovery_time_sec = time.perf_counter() - t0
        elif config.algorithm == DiscoveryAlgorithm.HEURISTICS_MINER:
            dep = float(config.dependency_threshold)
            and_t = float(config.and_threshold)
            l2 = float(config.loop_two_threshold)
            algorithm_label = "Heuristics Miner"
            is_default_heu = (
                abs(dep - 0.5) < 1e-9 and abs(and_t - 0.65) < 1e-9 and abs(l2 - 0.5) < 1e-9
            )
            prefix = "Default PM4Py" if is_default_heu else "Custom (non-default)"
            parameters_label = (
                f"{prefix}: dep={dep:.2f}, and={and_t:.2f}, loop_two={l2:.2f}"
            )
            t0 = time.perf_counter()
            net, im, fm = pm4py.discover_petri_net_heuristics(
                eval_df,
                dependency_threshold=dep,
                and_threshold=and_t,
                loop_two_threshold=l2,
            )
            discovery_time_sec = time.perf_counter() - t0
        elif config.algorithm == DiscoveryAlgorithm.INDUCTIVE_MINER:
            noise = float(config.noise_threshold)
            algorithm_label = "Inductive Miner"
            prefix = "Default PM4Py" if abs(noise - 0.0) < 1e-9 else "Custom (non-default)"
            parameters_label = f"{prefix}: noise_threshold={noise:.2f}"
            t0 = time.perf_counter()
            net, im, fm = pm4py.discover_petri_net_inductive(
                eval_df,
                noise_threshold=noise,
            )
            discovery_time_sec = time.perf_counter() - t0
        else:
            raise DiscoveryError(f"Algoritma discovery tidak dikenal: {config.algorithm}")
    except DiscoveryError:
        raise
    except Exception as exc:
        raise DiscoveryError(
            f"Gagal menjalankan process discovery ({config.algorithm.value}).",
            detail=str(exc),
        ) from exc

    summary = summarize_petri_net(net, im, fm)

    svg_bytes: bytes | None = None
    png_bytes: bytes | None = None
    renderer_backend = ""
    render_error: str | None = None

    if render:
        try:
            svg_bytes, png_bytes, renderer_backend = render_petri_net_assets(net, im, fm)
        except Exception as exc:
            render_error = str(exc)

    return DiscoveryResult(
        config=config,
        algorithm_label=algorithm_label,
        parameters_label=parameters_label,
        pm4py_version=str(getattr(pm4py, "__version__", "unknown")),
        dataset_filename=dataset.overview.dataset_filename,
        evaluated_cases=eval_cases,
        evaluated_events=eval_events,
        evaluated_activities=eval_activities,
        total_dataset_cases=dataset.overview.total_cases,
        is_subset=is_subset,
        subset_label=subset_label,
        discovery_time_sec=discovery_time_sec,
        net=net,
        initial_marking=im,
        final_marking=fm,
        summary=summary,
        svg_bytes=svg_bytes,
        png_bytes=png_bytes,
        renderer_backend=renderer_backend,
        render_error=render_error,
    )
