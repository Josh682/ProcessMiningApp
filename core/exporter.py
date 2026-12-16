"""Atomic CSV, JSON, and XES export engine for Process Mining Studio.

Pure Python domain layer — Zero Qt / GUI imports!
"""

from __future__ import annotations

import csv
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pm4py

from core.models import (
    CSVExportIOError,
    DiscoveryAlgorithm,
    DiscoveryResult,
    ExportPrerequisiteError,
    LoadedDataset,
    MetricResult,
    ModelEvaluationResult,
    SoundnessStatus,
)


def export_filtered_cases_csv(
    filtered_cases_df: pd.DataFrame,
    output_path: str | Path,
) -> Path:
    """Export filtered case summary table to CSV atomically with utf-8-sig encoding."""
    target_path = Path(output_path).resolve()
    temp_path = target_path.with_name(f"{target_path.name}.tmp")

    df = filtered_cases_df.copy()
    for col in df.select_dtypes(include=["float", "float32", "float64"]).columns:
        df[col] = df[col].round(4)

    try:
        df.to_csv(
            temp_path,
            index=False,
            encoding="utf-8-sig",
            quoting=csv.QUOTE_MINIMAL,
            lineterminator="\n",
        )
        os.replace(temp_path, target_path)
    except (PermissionError, OSError) as exc:
        if temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise CSVExportIOError(target_path, detail=str(exc)) from exc

    return target_path


def export_discovery_report_json(
    discovery: DiscoveryResult,
    evaluation: ModelEvaluationResult | None,
    output_path: str | Path,
) -> Path:
    """Export discovery metadata, Petri net summary, soundness, and metrics atomically as JSON."""
    target_path = Path(output_path).resolve()
    temp_path = target_path.with_name(f"{target_path.name}.tmp")

    payload: dict[str, Any] = {
        "exported_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset_filename": Path(discovery.dataset_filename).name,
        "pm4py_version": discovery.pm4py_version,
        "algorithm": discovery.algorithm_label,
        "parameters": discovery.parameters_label,
        "scope": {
            "is_subset": discovery.is_subset,
            "subset_label": discovery.subset_label,
            "evaluated_cases": discovery.evaluated_cases,
            "evaluated_events": discovery.evaluated_events,
            "evaluated_activities": discovery.evaluated_activities,
            "total_dataset_cases": discovery.total_dataset_cases,
        },
        "discovery_time_sec": round(discovery.discovery_time_sec, 6),
        "renderer_backend": discovery.renderer_backend,
        "petri_net_summary": {
            "places_count": discovery.summary.places_count,
            "transitions_count": discovery.summary.transitions_count,
            "visible_transitions_count": discovery.summary.visible_transitions_count,
            "silent_transitions_count": discovery.summary.silent_transitions_count,
            "arcs_count": discovery.summary.arcs_count,
            "initial_marking": list(discovery.summary.initial_marking_labels),
            "final_marking": list(discovery.summary.final_marking_labels),
        },
        "evaluation": None,
    }

    if evaluation is not None:
        def _metric_dict(m: Any) -> dict[str, Any]:
            return {
                "value": round(m.value, 6) if m.value is not None else None,
                "display": f"{m.value:.4f}" if m.value is not None else "N/A",
                "details": m.details,
                "error_reason": m.error_reason,
                "duration_sec": round(m.duration_sec, 6),
            }

        payload["evaluation"] = {
            "total_eval_time_sec": round(evaluation.total_eval_time_sec, 6),
            "soundness": {
                "status": evaluation.soundness.status.value,
                "raw_is_sound": evaluation.soundness.raw_is_sound,
                "summary_text": evaluation.soundness.summary_text,
                "error_reason": evaluation.soundness.error_reason,
                "duration_sec": round(evaluation.soundness.duration_sec, 6),
            },
            "metrics": {
                "fitness": _metric_dict(evaluation.fitness),
                "precision": _metric_dict(evaluation.precision),
                "generalization": _metric_dict(evaluation.generalization),
                "simplicity": _metric_dict(evaluation.simplicity),
            },
        }

    try:
        temp_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(temp_path, target_path)
    except (PermissionError, OSError) as exc:
        if temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise CSVExportIOError(target_path, detail=str(exc)) from exc

    return target_path


def export_filtered_xes(
    dataset: LoadedDataset,
    output_path: str | Path,
) -> Path:
    """Export filtered event log dataset to .xes or .xes.gz atomically via PM4Py."""
    if dataset.raw_df.empty:
        raise ExportPrerequisiteError(
            "Event log hasil filter kosong; tidak dapat mengekspor file XES."
        )

    target_path = Path(output_path).resolve()
    lower_name = target_path.name.lower()
    if not (lower_name.endswith(".xes") or lower_name.endswith(".xes.gz")):
        target_path = target_path.with_name(f"{target_path.name}.xes")

    # Preserve .xes / .xes.gz suffix on temp path so pm4py.write_xes handles compression properly
    temp_path = target_path.with_name(f".tmp_{target_path.name}")

    drop_cols = ["_orig_idx", "_orig_tz_offset_min"]
    if not dataset.overview.has_lifecycle and "lifecycle:transition" in dataset.raw_df.columns:
        if dataset.raw_df["lifecycle:transition"].isna().all():
            drop_cols.append("lifecycle:transition")
    if not dataset.overview.has_resource and "org:resource" in dataset.raw_df.columns:
        if dataset.raw_df["org:resource"].isna().all():
            drop_cols.append("org:resource")

    export_df = dataset.raw_df.drop(columns=drop_cols, errors="ignore").copy()
    export_df["case:concept:name"] = export_df["case:concept:name"].astype(str)
    export_df["concept:name"] = export_df["concept:name"].astype(str)
    export_df["time:timestamp"] = pd.to_datetime(export_df["time:timestamp"], utc=True)

    try:
        pm4py.write_xes(export_df, str(temp_path))
        os.replace(temp_path, target_path)
    except (PermissionError, OSError) as exc:
        if temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise CSVExportIOError(target_path, detail=str(exc)) from exc
    except Exception as exc:
        if temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise CSVExportIOError(target_path, detail=str(exc)) from exc

    return target_path


COMPARISON_ALGORITHMS: tuple[tuple[DiscoveryAlgorithm, str], ...] = (
    (DiscoveryAlgorithm.ALPHA_MINER, "Alpha Miner"),
    (DiscoveryAlgorithm.HEURISTICS_MINER, "Heuristics Miner"),
    (DiscoveryAlgorithm.INDUCTIVE_MINER, "Inductive Miner"),
)


def _format_metric_cell(metric: MetricResult | None) -> str:
    if metric is None:
        return "-"
    if metric.value is not None:
        return f"{metric.value:.4f}"
    reason = (metric.error_reason or "Gagal dihitung").strip()
    short = reason if len(reason) <= 42 else reason[:39] + "..."
    return f"N/A ({short})"


def _format_soundness_cell(eval_res: ModelEvaluationResult | None) -> str:
    if eval_res is None:
        return "-"
    snd = eval_res.soundness
    if snd.status == SoundnessStatus.SOUND:
        return "Sound"
    if snd.status == SoundnessStatus.NOT_SOUND:
        detail = snd.summary_text.splitlines()[0].lstrip("• ").strip() if snd.summary_text else ""
        if detail and len(detail) > 40:
            detail = detail[:37] + "..."
        return f"Not Sound ({detail})" if detail else "Not Sound"
    reason = (snd.error_reason or "Tidak selesai").strip()
    short = reason if len(reason) <= 38 else reason[:35] + "..."
    return f"N/A ({short})"


def build_comparison_table_data(
    history: dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]],
) -> tuple[list[tuple[str, list[str]]], list[str], bool, str]:
    """Build structured comparison rows, detailed notes, and scope check across 3 miners."""
    row_labels: tuple[str, ...] = (
        "Parameter",
        "Places",
        "Total Transitions",
        "Visible Transitions",
        "Silent Transitions (τ)",
        "Arcs",
        "Initial Marking (IM)",
        "Final Marking (FM)",
        "Waktu Discovery",
        "Soundness",
        "Fitness",
        "Precision",
        "Generalization",
        "Simplicity",
    )

    columns_by_row: list[list[str]] = [[] for _ in row_labels]
    notes: list[str] = []
    scopes: set[tuple[str, int, int]] = set()

    for algo_enum, algo_label in COMPARISON_ALGORITHMS:
        entry = history.get(algo_enum)
        if entry is None:
            col_vals = ["-"] * len(row_labels)
        else:
            disc, ev = entry
            scopes.add((disc.dataset_filename, disc.evaluated_cases, disc.evaluated_events))
            s = disc.summary
            im_str = ", ".join(s.initial_marking_labels) if s.initial_marking_labels else "-"
            fm_str = ", ".join(s.final_marking_labels) if s.final_marking_labels else "-"
            col_vals = [
                disc.parameters_label,
                f"{s.places_count:,}",
                f"{s.transitions_count:,}",
                f"{s.visible_transitions_count:,}",
                f"{s.silent_transitions_count:,}",
                f"{s.arcs_count:,}",
                im_str,
                fm_str,
                f"{disc.discovery_time_sec:.4f} dtk",
                _format_soundness_cell(ev),
                _format_metric_cell(ev.fitness if ev is not None else None),
                _format_metric_cell(ev.precision if ev is not None else None),
                _format_metric_cell(ev.generalization if ev is not None else None),
                _format_metric_cell(ev.simplicity if ev is not None else None),
            ]

            if ev is None:
                notes.append(f"[{algo_label}] Model sudah ditemukan; evaluasi belum dijalankan.")
            else:
                algo_issues: list[str] = []
                if ev.soundness.status != SoundnessStatus.SOUND:
                    snd_detail = ev.soundness.error_reason or ev.soundness.summary_text or "-"
                    algo_issues.append(f"Soundness={ev.soundness.status.value}: {snd_detail}")
                for m in (ev.fitness, ev.precision, ev.generalization, ev.simplicity):
                    if m.value is None:
                        algo_issues.append(f"{m.name}=N/A ({m.error_reason or 'gagal'})")
                if algo_issues:
                    notes.append(f"[{algo_label}] " + " | ".join(algo_issues))
                else:
                    notes.append(
                        f"[{algo_label}] Sound & seluruh 4 metrik dihitung "
                        f"({ev.total_eval_time_sec:.2f} dtk)."
                    )

        for row_idx, cell_val in enumerate(col_vals):
            columns_by_row[row_idx].append(cell_val)

    scope_consistent = len(scopes) <= 1
    if not scopes:
        scope_summary = "Belum ada model yang ditemukan."
    elif scope_consistent:
        fn, c_cnt, e_cnt = next(iter(scopes))
        scope_summary = (
            f"Log evaluasi konsisten: {Path(fn).name} ({c_cnt:,} cases, {e_cnt:,} events)."
        )
    else:
        scope_summary = (
            "Peringatan: Scope/dataset antar algoritma berbeda! "
            "Jalankan ulang seluruh algoritma pada dataset & scope yang sama."
        )

    rows = list(zip(row_labels, columns_by_row, strict=True))
    return rows, notes, scope_consistent, scope_summary


def export_discovery_comparison_csv(
    history: dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]],
    output_path: str | Path,
) -> Path:
    """Export 3-algorithm discovery & quality evaluation comparison table atomically to CSV."""
    if not history:
        raise ExportPrerequisiteError(
            "Belum ada hasil discovery/evaluasi yang dapat diekspor."
        )

    rows, notes, _, scope_summary = build_comparison_table_data(history)
    headers = ["Parameter"] + [label for _, label in COMPARISON_ALGORITHMS]

    records: list[dict[str, str]] = []
    for param_name, vals in rows:
        rec = {"Parameter": param_name}
        for hdr, val in zip(headers[1:], vals, strict=True):
            rec[hdr] = val
        records.append(rec)

    records.append(
        {
            "Parameter": "Catatan Evaluasi",
            headers[1]: scope_summary,
            headers[2]: " | ".join(notes),
            headers[3]: "",
        }
    )

    target_path = Path(output_path).resolve()
    temp_path = target_path.with_name(f"{target_path.name}.tmp")
    df = pd.DataFrame(records, columns=headers)

    try:
        df.to_csv(
            temp_path,
            index=False,
            encoding="utf-8-sig",
            quoting=csv.QUOTE_MINIMAL,
            lineterminator="\n",
        )
        os.replace(temp_path, target_path)
    except (PermissionError, OSError) as exc:
        if temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise CSVExportIOError(target_path, detail=str(exc)) from exc

    return target_path


