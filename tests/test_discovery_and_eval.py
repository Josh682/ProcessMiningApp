"""Unit and integration tests for Stage 2: Process Discovery, Petri Net Rendering & Evaluation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pm4py
import pytest

from core.discovery import prepare_pm4py_event_dataframe, run_process_discovery
from core.evaluator import (
    _parse_soundness_raw,
    check_model_soundness,
    evaluate_model_quality,
)
from core.exporter import export_discovery_report_json
from core.models import (
    DiscoveryAlgorithm,
    DiscoveryConfig,
    LoadedDataset,
    SoundnessStatus,
)
from core.petri_net_renderer import (
    export_petri_net_image,
    render_petri_net_assets,
)
from tests.conftest import make_dataset_from_records, make_record


@pytest.fixture
def simple_process_dataset() -> LoadedDataset:
    """Create a clean, deterministic multi-trace event log suitable for Alpha & Inductive Miner."""
    records: list[dict[str, Any]] = [
        # Variant 1: A -> B -> C -> D (2 cases)
        make_record(1, "Case_1", "Register", "2025-01-01T08:00:00Z"),
        make_record(2, "Case_1", "Triage", "2025-01-01T09:00:00Z"),
        make_record(3, "Case_1", "Treat", "2025-01-01T10:00:00Z"),
        make_record(4, "Case_1", "Release", "2025-01-01T11:00:00Z"),
        make_record(5, "Case_2", "Register", "2025-01-02T08:00:00Z"),
        make_record(6, "Case_2", "Triage", "2025-01-02T09:00:00Z"),
        make_record(7, "Case_2", "Treat", "2025-01-02T10:00:00Z"),
        make_record(8, "Case_2", "Release", "2025-01-02T11:00:00Z"),
        # Variant 2: A -> C -> B -> D (parallel B and C)
        make_record(9, "Case_3", "Register", "2025-01-03T08:00:00Z"),
        make_record(10, "Case_3", "Treat", "2025-01-03T09:00:00Z"),
        make_record(11, "Case_3", "Triage", "2025-01-03T10:00:00Z"),
        make_record(12, "Case_3", "Release", "2025-01-03T11:00:00Z"),
    ]
    return make_dataset_from_records(records, dataset_name="simple_sepsis_like.xes")


def test_core_stage2_zero_pyside6_imports() -> None:
    """Invariant: all new Stage 2 core modules must have zero PySide6 imports."""
    core_dir = Path(__file__).resolve().parent.parent / "core"
    core_files = (
        "discovery.py",
        "evaluator.py",
        "petri_net_renderer.py",
        "_soundness_subprocess.py",
    )
    for name in core_files:
        text = (core_dir / name).read_text(encoding="utf-8")
        assert "PySide6" not in text, f"Forbidden PySide6 import found in core/{name}"


def test_prepare_dataframe_consistent_between_algorithms(
    simple_process_dataset: LoadedDataset,
) -> None:
    """Verify full log and deterministic subset prepare identical events across algorithms."""
    cfg_alpha_sub = DiscoveryConfig(
        algorithm=DiscoveryAlgorithm.ALPHA_MINER,
        use_subset=True,
        subset_case_limit=2,
    )
    cfg_ind_sub = DiscoveryConfig(
        algorithm=DiscoveryAlgorithm.INDUCTIVE_MINER,
        noise_threshold=0.0,
        use_subset=True,
        subset_case_limit=2,
    )

    df_a, cases_a, events_a, acts_a, is_sub_a, label_a = prepare_pm4py_event_dataframe(
        simple_process_dataset, cfg_alpha_sub
    )
    df_i, cases_i, events_i, acts_i, is_sub_i, label_i = prepare_pm4py_event_dataframe(
        simple_process_dataset, cfg_ind_sub
    )

    assert is_sub_a is True and is_sub_i is True
    assert cases_a == cases_i == 2
    assert events_a == events_i == 8
    assert acts_a == acts_i == 4
    assert "Subset deterministik" in label_a and label_a == label_i
    assert df_a.equals(df_i)


@pytest.mark.parametrize(
    ("algo", "noise"),
    [
        (DiscoveryAlgorithm.ALPHA_MINER, 0.0),
        (DiscoveryAlgorithm.HEURISTICS_MINER, 0.0),
        (DiscoveryAlgorithm.INDUCTIVE_MINER, 0.0),
    ],
)
def test_discovery_alpha_and_inductive_happy_path(
    simple_process_dataset: LoadedDataset,
    tmp_path: Path,
    algo: DiscoveryAlgorithm,
    noise: float,
) -> None:
    """F09 & F10: Alpha, Heuristics, and Inductive Miner discover Petri nets and render SVG."""
    cfg = DiscoveryConfig(algorithm=algo, noise_threshold=noise)
    res = run_process_discovery(simple_process_dataset, cfg, render=True)

    assert res.evaluated_cases == 3
    assert res.evaluated_events == 12
    assert res.evaluated_activities == 4
    assert res.discovery_time_sec >= 0.0
    assert res.pm4py_version
    assert res.summary.places_count >= 2
    assert res.summary.transitions_count >= 4
    assert res.summary.arcs_count >= 4
    assert len(res.summary.initial_marking_labels) >= 1
    assert len(res.summary.final_marking_labels) >= 1

    assert res.render_error is None
    assert res.svg_bytes is not None
    assert b"<svg" in res.svg_bytes[:600]

    # Export SVG atomically
    svg_out = tmp_path / f"{algo.value}.svg"
    export_petri_net_image(res.svg_bytes, svg_out)
    assert svg_out.exists()
    assert not svg_out.with_name(f"{svg_out.name}.tmp").exists()


def test_fallback_svg_renderer_without_graphviz(simple_process_dataset: LoadedDataset) -> None:
    """F10 fallback: Pure-Python SVG renderer works cleanly when Graphviz dot is absent."""
    cfg = DiscoveryConfig(algorithm=DiscoveryAlgorithm.INDUCTIVE_MINER, noise_threshold=0.0)
    res = run_process_discovery(simple_process_dataset, cfg, render=False)

    with patch("core.petri_net_renderer.find_graphviz_dot", return_value=None):
        svg_bytes, png_bytes, backend = render_petri_net_assets(
            res.net, res.initial_marking, res.final_marking
        )

    assert backend == "Built-in SVG Renderer (Fallback)"
    assert png_bytes is None
    assert b"<svg" in svg_bytes
    assert b"Register" in svg_bytes


def test_soundness_tuple_parsing_and_statuses(simple_process_dataset: LoadedDataset) -> None:
    """F11: check_soundness unpacks (bool, diagnostics) tuple and never misreads False as True."""
    # Direct parser check against tuple truthiness trap
    is_sound, diag = _parse_soundness_raw((False, {"diagnostic_messages": ["Deadlock found."]}))
    assert is_sound is False
    assert "diagnostic_messages" in diag

    # Inductive Miner produces a sound WF-net
    ind_res = run_process_discovery(
        simple_process_dataset,
        DiscoveryConfig(algorithm=DiscoveryAlgorithm.INDUCTIVE_MINER, noise_threshold=0.0),
        render=False,
    )
    snd_ok = check_model_soundness(
        ind_res.net, ind_res.initial_marking, ind_res.final_marking, timeout_sec=None
    )
    assert snd_ok.status == SoundnessStatus.SOUND
    assert snd_ok.raw_is_sound is True
    assert snd_ok.error_reason is None

    # Mocked unsound tuple (False, {...}) must report NOT_SOUND
    with patch(
        "pm4py.check_soundness",
        return_value=(False, {"diagnostic_messages": ["Petri Net is not a workflow net."]}),
    ):
        snd_bad = check_model_soundness(
            ind_res.net, ind_res.initial_marking, ind_res.final_marking, timeout_sec=None
        )
    assert snd_bad.status == SoundnessStatus.NOT_SOUND
    assert snd_bad.raw_is_sound is False
    assert "Petri Net is not a workflow net." in snd_bad.summary_text

    # Mocked failure must report N/A with reason (never False or 0)
    with patch("pm4py.check_soundness", side_effect=RuntimeError("woflan internal error")):
        snd_na = check_model_soundness(
            ind_res.net, ind_res.initial_marking, ind_res.final_marking, timeout_sec=None
        )
    assert snd_na.status == SoundnessStatus.NA
    assert snd_na.raw_is_sound is None
    assert snd_na.error_reason is not None and "woflan internal error" in snd_na.error_reason


def test_evaluate_model_quality_happy_path_and_isolated_na(
    simple_process_dataset: LoadedDataset,
    tmp_path: Path,
) -> None:
    """F12: Evaluates 4 PM4Py quality metrics and isolates failures as N/A (not 0)."""
    cfg = DiscoveryConfig(algorithm=DiscoveryAlgorithm.INDUCTIVE_MINER, noise_threshold=0.0)
    disc_res = run_process_discovery(simple_process_dataset, cfg, render=True)
    eval_df, *_ = prepare_pm4py_event_dataframe(simple_process_dataset, cfg)

    eval_ok = evaluate_model_quality(
        eval_df=eval_df,
        net=disc_res.net,
        initial_marking=disc_res.initial_marking,
        final_marking=disc_res.final_marking,
        soundness_timeout_sec=15.0,
    )

    assert eval_ok.soundness.status == SoundnessStatus.SOUND
    assert eval_ok.fitness.value is not None and 0.99 <= eval_ok.fitness.value <= 1.0
    assert eval_ok.precision.value is not None and 0.0 < eval_ok.precision.value <= 1.0
    assert eval_ok.generalization.value is not None and 0.0 <= eval_ok.generalization.value <= 1.0
    assert eval_ok.simplicity.value is not None and 0.0 < eval_ok.simplicity.value <= 1.0

    # Export JSON report and validate payload
    report_path = tmp_path / "discovery_report.json"
    export_discovery_report_json(disc_res, eval_ok, report_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["algorithm"] == "Inductive Miner"
    assert report["evaluation"]["soundness"]["status"] == "Sound"
    assert report["evaluation"]["metrics"]["fitness"]["value"] == pytest.approx(1.0)

    # Now mock precision failure: must return value=None (N/A), NOT 0.0, while others succeed
    with patch("pm4py.precision_token_based_replay", side_effect=ValueError("precision exploded")):
        eval_partial = evaluate_model_quality(
            eval_df=eval_df,
            net=disc_res.net,
            initial_marking=disc_res.initial_marking,
            final_marking=disc_res.final_marking,
            soundness_timeout_sec=None,
        )

    assert eval_partial.precision.value is None
    assert (
        eval_partial.precision.error_reason is not None
        and "precision exploded" in eval_partial.precision.error_reason
    )
    assert eval_partial.fitness.value is not None
    assert eval_partial.generalization.value is not None
    assert eval_partial.simplicity.value is not None


def test_subprocess_soundness_timeout_returns_na() -> None:
    """Verify subprocess soundness check cleanly returns N/A when timeout expires."""
    net, im, fm = pm4py.discover_petri_net_inductive(
        make_dataset_from_records(
            [
                make_record(1, "C1", "A", "2025-01-01T00:00:00Z"),
                make_record(2, "C1", "B", "2025-01-01T01:00:00Z"),
            ]
        ).raw_df.drop(columns=["_orig_idx"])
    )
    # 0.01s timeout guarantees child process startup exceeds budget -> clean TimeoutError -> N/A
    snd = check_model_soundness(net, im, fm, timeout_sec=0.01)
    assert snd.status == SoundnessStatus.NA
    assert snd.raw_is_sound is None
    assert snd.error_reason is not None and "batas waktu" in snd.error_reason


def test_heuristics_miner_default_vs_custom_parameters_label(
    simple_process_dataset: LoadedDataset,
) -> None:
    """Verify Heuristics Miner reports default vs custom PM4Py parameters explicitly."""
    res_def = run_process_discovery(
        simple_process_dataset,
        DiscoveryConfig(algorithm=DiscoveryAlgorithm.HEURISTICS_MINER),
        render=False,
    )
    assert res_def.algorithm_label == "Heuristics Miner"
    assert "Default PM4Py" in res_def.parameters_label

    res_custom = run_process_discovery(
        simple_process_dataset,
        DiscoveryConfig(
            algorithm=DiscoveryAlgorithm.HEURISTICS_MINER,
            dependency_threshold=0.8,
            and_threshold=0.75,
            loop_two_threshold=0.4,
        ),
        render=False,
    )
    assert "Custom (non-default)" in res_custom.parameters_label
    assert "0.80" in res_custom.parameters_label
