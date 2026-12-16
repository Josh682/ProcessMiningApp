"""Unit and integration tests for Stage 3: Client Data Layer, Thread Workers, & Primary UI Shell."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication

# Set headless Qt offscreen platform before creating QApplication
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.models import LoadedDataset
from ui.main_window import AppState, MainWindow
from ui.pages.case_explorer_page import CaseExplorerPage
from ui.pages.overview_page import OverviewPage
from ui.table_models import PandasTableModel
from ui.workers import ImportWorker


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide a headless QApplication instance for the test session."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["-platform", "offscreen"])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture
def sample_dataset(edge_cases_dataset: LoadedDataset) -> LoadedDataset:
    """Fixture providing a populated LoadedDataset."""
    return edge_cases_dataset


# ==============================================================================
# 1. Tests for PandasTableModel (M3.1)
# ==============================================================================


def test_pandas_table_model_empty(qapp: QApplication) -> None:
    """Test model behaviors on an empty DataFrame."""
    model = PandasTableModel(pd.DataFrame())
    assert model.rowCount() == 0
    assert model.columnCount() == 0
    assert model.headerData(0, Qt.Orientation.Horizontal) is None
    assert model.data(model.index(0, 0), Qt.ItemDataRole.DisplayRole) is None


def test_pandas_table_model_formatting_and_alignment(qapp: QApplication) -> None:
    """Test number, percentage, duration, and timestamp formatting in PandasTableModel."""
    df = pd.DataFrame(
        {
            "case_id": ["Case_01", "Case_02"],
            "event_count": [1500, 32000],
            "cycle_time_days": [3.456, 0.0],
            "percentage": [12.345, 99.9],
            "time:timestamp": pd.to_datetime(
                ["2016-01-01 10:00:00+00:00", "2016-01-02 12:30:00+00:00"]
            ),
            "is_evidence": [True, False],
        }
    )
    model = PandasTableModel(df)

    assert model.rowCount() == 2
    assert model.columnCount() == 6

    # Header display
    assert model.headerData(0, Qt.Orientation.Horizontal) == "Case ID"
    assert model.headerData(1, Qt.Orientation.Horizontal) == "Events"
    assert model.headerData(2, Qt.Orientation.Horizontal) == "Cycle Time"

    # Thousands separator
    idx_events = model.index(1, 1)
    assert model.data(idx_events, Qt.ItemDataRole.DisplayRole) == "32,000"

    # Cycle time with 'hari'
    idx_dur = model.index(0, 2)
    assert model.data(idx_dur, Qt.ItemDataRole.DisplayRole) == "3.46 hari"

    # Percentage format
    idx_pct = model.index(0, 3)
    assert model.data(idx_pct, Qt.ItemDataRole.DisplayRole) == "12.35%"

    # Timestamp UTC
    idx_ts = model.index(0, 4)
    assert "2016-01-01 10:00:00 UTC" in str(model.data(idx_ts, Qt.ItemDataRole.DisplayRole))

    # Evidence row styling: Row 0 is evidence (True) -> yellow background & bold font
    idx_ev_cell = model.index(0, 0)
    bg_color = model.data(idx_ev_cell, Qt.ItemDataRole.BackgroundRole)
    fg_color = model.data(idx_ev_cell, Qt.ItemDataRole.ForegroundRole)
    font = model.data(idx_ev_cell, Qt.ItemDataRole.FontRole)

    assert isinstance(bg_color, QColor)
    assert bg_color.name().upper() == "#FEF08A"
    assert isinstance(fg_color, QColor)
    assert fg_color.name().upper() == "#713F12"
    assert isinstance(font, QFont)
    assert font.bold() is True

    # Row 1 is NOT evidence -> background is None (allows alternating rows)
    # Foreground must return explicit high-contrast slate color
    idx_non_ev = model.index(1, 0)
    assert model.data(idx_non_ev, Qt.ItemDataRole.BackgroundRole) is None
    assert isinstance(model.data(idx_non_ev, Qt.ItemDataRole.ForegroundRole), QColor)
    assert model.data(idx_non_ev, Qt.ItemDataRole.ForegroundRole).name().upper() == "#0F172A"


def test_pandas_table_model_set_dataframe(qapp: QApplication) -> None:
    """Test atomic model reset when set_dataframe is called."""
    model = PandasTableModel(pd.DataFrame({"A": [1, 2]}))
    assert model.rowCount() == 2

    new_df = pd.DataFrame({"X": [10, 20, 30, 40]})
    model.set_dataframe(new_df)
    assert model.rowCount() == 4
    assert model.columnCount() == 1
    assert model.get_dataframe().equals(new_df)


# ==============================================================================
# 2. Tests for Worker Threads (M3.1)
# ==============================================================================


def test_import_worker_success(edge_cases_dataset: LoadedDataset, tmp_path: Path) -> None:
    """Test ImportWorker execution happy path."""
    import pm4py

    xes_path = tmp_path / "worker_test.xes"
    pm4py.write_xes(edge_cases_dataset.raw_df, str(xes_path))

    worker = ImportWorker(str(xes_path))
    progress_records: list[tuple[int, str]] = []
    success_records: list[LoadedDataset] = []
    failure_records: list[tuple[str, str]] = []

    worker.progress_updated.connect(lambda p, m: progress_records.append((p, m)))
    worker.import_succeeded.connect(lambda ds: success_records.append(ds))
    worker.import_failed.connect(lambda c, m: failure_records.append((c, m)))

    worker.run()

    assert len(failure_records) == 0
    assert len(success_records) == 1
    assert len(progress_records) > 0
    assert success_records[0].overview.total_cases > 0


def test_import_worker_file_not_found(tmp_path: Path) -> None:
    """Test ImportWorker failure on missing file."""
    missing_file = tmp_path / "non_existent.xes"
    worker = ImportWorker(str(missing_file))

    success_records: list[LoadedDataset] = []
    failure_records: list[tuple[str, str]] = []

    worker.import_succeeded.connect(lambda ds: success_records.append(ds))
    worker.import_failed.connect(lambda c, m: failure_records.append((c, m)))

    worker.run()

    assert len(success_records) == 0
    assert len(failure_records) == 1
    assert failure_records[0][0] == "ERR_XES_NOT_FOUND"


def test_import_worker_cancellation(tmp_path: Path) -> None:
    """Test cancellation flag on ImportWorker."""
    worker = ImportWorker(str(tmp_path / "dummy.xes"))
    assert worker._is_cancelled is False
    worker.cancel()
    assert worker._is_cancelled is True


# ==============================================================================
# 3. Tests for UI Pages (M3.2 & M3.3)
# ==============================================================================


def test_overview_page_load_and_clear(qapp: QApplication, sample_dataset: LoadedDataset) -> None:
    """Test OverviewPage population and resetting."""
    page = OverviewPage()
    page.load_dataset(sample_dataset)

    assert page.activity_table_model.rowCount() > 0
    assert page.case_summary_table_model.rowCount() > 0

    page.clear()
    assert page.activity_table_model.rowCount() == 0
    assert page.case_summary_table_model.rowCount() == 0
    page.close()
    qapp.processEvents()


def test_case_explorer_page_evidence_highlight(
    qapp: QApplication, sample_dataset: LoadedDataset
) -> None:
    """Test CaseExplorerPage loading trace and evidence highlight badges."""
    page = CaseExplorerPage()
    page.show()
    page.set_dataset(sample_dataset)

    first_case = sample_dataset.case_summary_df["case_id"].iloc[0]

    # Load without evidence
    page.load_case_with_evidence(first_case)
    assert page.trace_model.rowCount() > 0
    assert not page.evidence_badge.isVisible()

    # Load with highlight indices
    evidence_indices = {0, 1}
    page.load_case_with_evidence(
        first_case, context_label="Filter Test", highlight_indices=evidence_indices
    )
    assert page.evidence_badge.isVisible()
    assert "Filter Test" in page.evidence_badge.text()

    # Clear highlight
    page._on_clear_highlight()
    assert not page.evidence_badge.isVisible()
    page.close()
    qapp.processEvents()


# ==============================================================================
# 4. Tests for MainWindow Shell & State Machine (M3.2)
# ==============================================================================


def test_main_window_initial_state(qapp: QApplication) -> None:
    """Test initial state and button guards on general-purpose MainWindow."""
    win = MainWindow()

    assert win._state == AppState.EMPTY_IDLE
    assert win.btn_import.isEnabled() is True
    assert win.btn_about.isEnabled() is True
    assert win.badge_status.text() == "NO DATASET"
    assert len(win.nav_buttons) == 5
    assert win.stacked_widget.count() == 5
    assert not hasattr(win, "btn_run_analysis")
    assert not hasattr(win, "page_11_7")

    win.close()
    qapp.processEvents()


def test_main_window_state_transitions(qapp: QApplication, sample_dataset: LoadedDataset) -> None:
    """Test state machine transitions and general page readiness in MainWindow."""
    win = MainWindow()

    # Transition to DATASET_READY via _on_import_succeeded
    win._on_import_succeeded(sample_dataset)
    assert win._state == AppState.DATASET_READY
    assert win.btn_import.isEnabled() is True
    assert win.badge_status.text() == "READY"
    assert win.page_overview.case_summary_table_model.rowCount() > 0
    assert win.page_discovery.btn_run_discovery.isEnabled() is True
    assert win.page_filter_builder.table_model.rowCount() > 0

    # Discovery/evaluation busy states lock Import XES button
    win._apply_state(AppState.RUNNING_DISCOVERY)
    assert win.btn_import.isEnabled() is False
    win._apply_state(AppState.RUNNING_EVALUATION)
    assert win.btn_import.isEnabled() is False
    win._apply_state(AppState.DATASET_READY)
    assert win.btn_import.isEnabled() is True

    win.close()
    qapp.processEvents()


def test_main_window_drilldown_routing(qapp: QApplication, sample_dataset: LoadedDataset) -> None:
    """Test 1-click drilldown navigation from Filter Builder to Case Explorer."""
    win = MainWindow()
    win._on_import_succeeded(sample_dataset)

    first_case = sample_dataset.case_summary_df["case_id"].iloc[0]

    # Emit drilldown from Filter Builder page
    win.page_filter_builder.request_case_drilldown.emit(first_case, "Disco Filter", [0, 1])

    # Check that stacked widget navigated to index 3 (Case Explorer)
    assert win.stacked_widget.currentIndex() == 3
    assert win.page_case_explorer._current_case_id == first_case
    assert win.page_case_explorer._current_context_label == "Disco Filter"

    win.close()
    qapp.processEvents()
