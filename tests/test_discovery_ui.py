"""Unit and integration tests for Stage 2 UI: Overview F08, PetriNetViewer, DiscoveryPage."""

from __future__ import annotations

import os
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.discovery import run_process_discovery
from core.models import (
    DiscoveryAlgorithm,
    DiscoveryConfig,
    LoadedDataset,
    MetricResult,
    ModelEvaluationResult,
    SoundnessResult,
    SoundnessStatus,
)
from tests.conftest import make_dataset_from_records, make_record
from ui.main_window import AppState, MainWindow
from ui.pages.discovery_page import DiscoveryPage
from ui.pages.overview_page import OverviewPage
from ui.workers import DiscoveryWorker, EvaluationWorker


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide a headless QApplication instance for UI tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["-platform", "offscreen"])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture
def simple_ui_dataset() -> LoadedDataset:
    """Small valid dataset for fast UI discovery and evaluation tests."""
    records: list[dict[str, Any]] = [
        make_record(1, "C1", "ER Registration", "2025-01-01T08:00:00Z"),
        make_record(2, "C1", "ER Triage", "2025-01-01T09:00:00Z"),
        make_record(3, "C1", "Release A", "2025-01-01T10:00:00Z"),
        make_record(4, "C2", "ER Registration", "2025-01-02T08:00:00Z"),
        make_record(5, "C2", "ER Triage", "2025-01-02T09:00:00Z"),
        make_record(6, "C2", "Release A", "2025-01-02T10:00:00Z"),
    ]
    return make_dataset_from_records(records, dataset_name="sepsis_ui_sample.xes")


def test_overview_page_f08_displays_activities_mapping_and_warnings(qapp: QApplication) -> None:
    """F08: OverviewPage displays unique activities, attribute mapping, and warnings."""
    ds_warn = make_dataset_from_records(
        [
            make_record(1, "C1", "A", "2025-01-01T00:00:00Z"),
            make_record(2, "C1", "B", "2025-01-01T01:00:00Z"),
        ],
        has_lifecycle=False,
        has_resource=False,
    )
    # Inject a realistic warning as produced by build_loaded_dataset
    from dataclasses import replace

    ds_with_warn = replace(
        ds_warn,
        overview=replace(
            ds_warn.overview,
            warnings=("Kolom 'org:resource' tidak ditemukan.",),
        ),
    )

    page = OverviewPage()
    page.show()
    page.load_dataset(ds_with_warn)

    act_lbl = page.card_activities.findChild(type(page.lbl_key_mapping), "metric_value")
    assert act_lbl is not None
    assert "2 aktivitas" in act_lbl.text()
    assert "case:concept:name" in page.lbl_key_mapping.text()
    assert "concept:name" in page.lbl_key_mapping.text()
    assert "time:timestamp" in page.lbl_key_mapping.text()
    assert page.lbl_warnings.isVisible() is True
    assert "org:resource" in page.lbl_warnings.text()

    page.clear()
    assert page.lbl_warnings.isVisible() is False
    page.close()
    qapp.processEvents()


def test_discovery_page_viewer_zoom_na_and_anti_stale_clear(
    qapp: QApplication, simple_ui_dataset: LoadedDataset
) -> None:
    """F09-F12 UI: Test parameter toggles, Petri net zoom/PNG, N/A display, and anti-stale clear."""
    page = DiscoveryPage()
    page.show()
    page.set_dataset(simple_ui_dataset)

    # Alpha Miner disables noise_threshold; Inductive Miner enables it
    page.combo_algorithm.setCurrentIndex(0)
    assert page.spin_noise.isEnabled() is False
    cfg_alpha = page.build_current_config()
    assert cfg_alpha.algorithm == DiscoveryAlgorithm.ALPHA_MINER
    assert cfg_alpha.noise_threshold == 0.0

    page.combo_algorithm.setCurrentIndex(1)
    assert page.spin_noise.isEnabled() is True
    cfg_ind = page.build_current_config()
    assert cfg_ind.algorithm == DiscoveryAlgorithm.INDUCTIVE_MINER
    assert page.btn_evaluate.isEnabled() is False

    disc_res = run_process_discovery(
        simple_ui_dataset,
        DiscoveryConfig(algorithm=DiscoveryAlgorithm.INDUCTIVE_MINER, noise_threshold=0.0),
        render=True,
    )
    page.set_discovery_result(disc_res)

    assert page.btn_evaluate.isEnabled() is True
    assert page.petri_viewer.canvas_stack.currentIndex() == 1
    assert page.petri_viewer.btn_export_svg.isEnabled() is True
    assert page.petri_viewer.btn_export_png.isEnabled() is True

    # Test zoom and PNG rasterization
    page.petri_viewer.zoom_in()
    page.petri_viewer.zoom_out()
    page.petri_viewer.reset_zoom()
    assert page.petri_viewer.lbl_zoom.text() == "100%"
    page.petri_viewer.fit_to_view()
    png_bytes = page.petri_viewer.get_exportable_png_bytes()
    assert png_bytes is not None and png_bytes.startswith(b"\x89PNG")

    # Apply partial evaluation with one failed metric -> must render 'N/A', never '0'
    eval_res = ModelEvaluationResult(
        soundness=SoundnessResult(
            status=SoundnessStatus.NOT_SOUND,
            raw_is_sound=False,
            summary_text="Petri Net is not a workflow net.",
            duration_sec=0.12,
        ),
        fitness=MetricResult(name="Fitness", value=0.95, duration_sec=0.1),
        precision=MetricResult(
            name="Precision", value=None, error_reason="Mock timeout", duration_sec=0.2
        ),
        generalization=MetricResult(name="Generalization", value=0.88, duration_sec=0.1),
        simplicity=MetricResult(name="Simplicity", value=0.75, duration_sec=0.01),
        pm4py_version="2.7.23.16",
        total_eval_time_sec=0.53,
    )
    page.set_evaluation_result(eval_res)

    assert page.badge_soundness.text() == "Not Sound"
    assert page.val_fitness.text() == "0.9500"
    assert page.val_precision.text() == "N/A"
    assert "Mock timeout" in page.sub_precision.text()
    assert page.val_generalization.text() == "0.8800"
    assert page.val_simplicity.text() == "0.7500"

    # Anti-stale verification: reset_for_new_discovery & set_discovery_failed wipe prior values
    page.set_discovery_failed("ERR_DISCOVERY_FAILED", "Simulated failure")
    assert page.btn_evaluate.isEnabled() is False
    assert page.val_fitness.text() == "-"
    assert page.val_precision.text() == "-"
    assert page.badge_soundness.text() == "BELUM DIEVALUASI"
    assert page.petri_viewer.canvas_stack.currentIndex() == 0

    page.close()
    qapp.processEvents()


def test_discovery_and_evaluation_workers(simple_ui_dataset: LoadedDataset) -> None:
    """Verify DiscoveryWorker and EvaluationWorker emit expected results synchronously."""
    cfg = DiscoveryConfig(algorithm=DiscoveryAlgorithm.ALPHA_MINER)
    disc_worker = DiscoveryWorker(simple_ui_dataset, cfg)
    disc_success: list[Any] = []
    disc_fail: list[tuple[str, str]] = []
    disc_worker.discovery_succeeded.connect(disc_success.append)
    disc_worker.discovery_failed.connect(lambda c, m: disc_fail.append((c, m)))
    disc_worker.run()

    assert not disc_fail
    assert len(disc_success) == 1
    disc_res = disc_success[0]

    eval_worker = EvaluationWorker(simple_ui_dataset, disc_res, soundness_timeout_sec=None)
    eval_success: list[ModelEvaluationResult] = []
    eval_fail: list[tuple[str, str]] = []
    eval_worker.evaluation_succeeded.connect(eval_success.append)
    eval_worker.evaluation_failed.connect(lambda c, m: eval_fail.append((c, m)))
    eval_worker.run()

    assert not eval_fail
    assert len(eval_success) == 1
    assert eval_success[0].fitness.value is not None


def test_main_window_stage2_navigation_and_dataset_reset(
    qapp: QApplication, simple_ui_dataset: LoadedDataset
) -> None:
    """Verify MainWindow integrates DiscoveryPage at index 6 and syncs sidebar selection."""
    win = MainWindow()
    win._on_import_succeeded(simple_ui_dataset)
    assert win._state == AppState.DATASET_READY
    assert win.page_discovery.btn_run_discovery.isEnabled() is True

    win._navigate_to_page(6)
    assert win.stacked_widget.currentIndex() == 6
    assert win._nav_buttons_by_index[6].isChecked() is True
    assert win._nav_buttons_by_index[0].isChecked() is False

    win.close()
    qapp.processEvents()
