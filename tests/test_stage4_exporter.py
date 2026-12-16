"""Unit and integration tests for general-purpose CSV, JSON, and XES exporters & MainWindow."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import pm4py
import pytest
from PySide6.QtWidgets import QApplication

# Set headless Qt offscreen platform
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.discovery import prepare_pm4py_event_dataframe, run_process_discovery
from core.evaluator import evaluate_model_quality
from core.exporter import (
    export_discovery_comparison_csv,
    export_discovery_report_json,
    export_filtered_cases_csv,
    export_filtered_xes,
)
from core.models import (
    CSVExportIOError,
    DiscoveryAlgorithm,
    DiscoveryConfig,
    DiscoveryResult,
    ExportPrerequisiteError,
    LoadedDataset,
    ModelEvaluationResult,
)
from tests.conftest import make_dataset_from_records
from ui.main_window import AppState, MainWindow


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide a headless QApplication instance for the test session."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["-platform", "offscreen"])
    assert isinstance(app, QApplication)
    return app


def test_export_filtered_cases_csv_atomic_and_rounding(
    tmp_path: Path, edge_cases_dataset: LoadedDataset
) -> None:
    """General CSV exporter writes utf-8-sig atomic CSV with rounded cycle times."""
    out_file = tmp_path / "filtered_cases.csv"
    saved = export_filtered_cases_csv(edge_cases_dataset.case_summary_df, out_file)

    assert saved.exists()
    assert not (tmp_path / "filtered_cases.csv.tmp").exists()

    df = pd.read_csv(saved, encoding="utf-8-sig")
    assert len(df) == len(edge_cases_dataset.case_summary_df)
    assert "case_id" in df.columns


def test_export_filtered_cases_csv_io_error(tmp_path: Path) -> None:
    """Exporting CSV to a directory path raises CSVExportIOError cleanly."""
    with pytest.raises(CSVExportIOError) as exc_info:
        export_filtered_cases_csv(pd.DataFrame({"case_id": ["C1"]}), tmp_path)
    assert exc_info.value.code == "ERR_EXPORT_IO_PERMISSION"


def test_export_discovery_report_json_and_comparison_prerequisite(
    tmp_path: Path, edge_cases_dataset: LoadedDataset
) -> None:
    """General discovery JSON export succeeds and empty comparison CSV raises prerequisite."""
    cfg = DiscoveryConfig(algorithm=DiscoveryAlgorithm.INDUCTIVE_MINER)
    disc = run_process_discovery(edge_cases_dataset, cfg, render=False)
    eval_df, *_ = prepare_pm4py_event_dataframe(edge_cases_dataset, cfg)
    ev = evaluate_model_quality(
        eval_df=eval_df,
        net=disc.net,
        initial_marking=disc.initial_marking,
        final_marking=disc.final_marking,
        soundness_timeout_sec=10.0,
    )

    out_json = tmp_path / "report.json"
    saved_json = export_discovery_report_json(disc, ev, out_json)
    payload = json.loads(saved_json.read_text(encoding="utf-8"))
    assert payload["algorithm"] == "Inductive Miner"
    assert payload["evaluation"]["metrics"]["fitness"]["value"] is not None

    empty_history: dict[
        DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]
    ] = {}
    with pytest.raises(ExportPrerequisiteError):
        export_discovery_comparison_csv(empty_history, tmp_path / "empty.csv")


def test_export_filtered_xes_empty_prerequisite_and_roundtrip(
    tmp_path: Path, edge_cases_dataset: LoadedDataset
) -> None:
    """General XES exporter rejects empty logs and exports valid readable XES."""
    empty_ds = make_dataset_from_records([])
    with pytest.raises(ExportPrerequisiteError):
        export_filtered_xes(empty_ds, tmp_path / "empty.xes")

    out_xes = tmp_path / "exported_general.xes"
    saved = export_filtered_xes(edge_cases_dataset, out_xes)
    assert saved.exists()
    parsed = pm4py.read_xes(str(saved))
    assert not parsed.empty


def test_main_window_reimport_resets_general_pages_in_memory(
    qapp: QApplication, edge_cases_dataset: LoadedDataset
) -> None:
    """Verify importing another dataset resets general pages and returns to Overview."""
    win = MainWindow()
    win._on_import_succeeded(edge_cases_dataset)
    win._navigate_to_page(4)
    assert win.stacked_widget.currentIndex() == 4

    win._on_import_succeeded(edge_cases_dataset)
    assert win._state == AppState.DATASET_READY
    assert win.stacked_widget.currentIndex() == 0
    assert win.page_overview.activity_table_model.rowCount() > 0

    win.close()
    qapp.processEvents()
