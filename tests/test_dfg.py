"""Unit and integration tests for Disco-style DFG discovery, rendering, and Overview integration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pm4py
import pytest
from PySide6.QtCore import QByteArray, QPoint, QPointF, Qt
from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.dfg import build_dfg_model, filter_dfg_model
from core.dfg_renderer import (
    _render_dfg_fallback_svg,
    format_duration_compact,
    render_dfg_from_model,
)
from core.models import (
    DfgLayoutDirection,
    DfgMetricMode,
    LoadedDataset,
)
from tests.conftest import make_dataset_from_records, make_record
from ui.main_window import AppState, MainWindow
from ui.pages.overview_page import OverviewPage
from ui.workers import ImportWorker


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide a headless QApplication instance for DFG UI tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["-platform", "offscreen"])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture
def dfg_sample_dataset() -> LoadedDataset:
    """Synthetic event log covering branching, self-loops, and known durations."""
    records: list[dict[str, Any]] = [
        # Case 1: Start -> Verify -> Approve (1h + 3h)
        make_record(1, "C1", "Start", "2025-01-01T00:00:00Z"),
        make_record(2, "C1", "Verify", "2025-01-01T01:00:00Z"),
        make_record(3, "C1", "Approve", "2025-01-01T04:00:00Z"),
        # Case 2: Start -> Verify -> Verify (self-loop 30m) -> Approve (1h)
        make_record(4, "C2", "Start", "2025-01-02T00:00:00Z"),
        make_record(5, "C2", "Verify", "2025-01-02T03:00:00Z"),
        make_record(6, "C2", "Verify", "2025-01-02T03:30:00Z"),
        make_record(7, "C2", "Approve", "2025-01-02T04:30:00Z"),
        # Case 3: Start -> Reject (2h)
        make_record(8, "C3", "Start", "2025-01-03T00:00:00Z"),
        make_record(9, "C3", "Reject", "2025-01-03T02:00:00Z"),
    ]
    return make_dataset_from_records(records, dataset_name="dfg_sample.xes")


def test_build_dfg_model_empty_and_single_event(empty_dataset: LoadedDataset) -> None:
    """Empty and single-event logs must produce valid DfgModel and FilteredDfgView without error."""
    empty_model = build_dfg_model(empty_dataset)
    assert empty_model.total_cases == 0
    assert empty_model.activities == {}
    assert empty_model.edges == {}

    empty_view = filter_dfg_model(empty_model)
    assert empty_view.visible_activities == {}
    empty_res = render_dfg_from_model(empty_model)
    assert b"<svg" in empty_res.svg_bytes

    single_ds = make_dataset_from_records(
        [
            make_record(1, "C1", "Register", "2025-01-01T00:00:00Z"),
            make_record(2, "C2", "Triage", "2025-01-01T01:00:00Z"),
        ],
        dataset_name="single_event.xes",
    )
    single_model = build_dfg_model(single_ds)
    assert single_model.total_cases == 2
    assert single_model.edges == {}
    assert single_model.start_activities == {"Register": 1, "Triage": 1}
    assert single_model.end_activities == {"Register": 1, "Triage": 1}

    single_view = filter_dfg_model(single_model, activities_pct=50, paths_pct=0)
    assert len(single_view.visible_activities) >= 1
    res = render_dfg_from_model(single_model)
    assert b"<svg" in res.svg_bytes


def test_build_dfg_model_metrics_and_filtering(dfg_sample_dataset: LoadedDataset) -> None:
    """Verify exact absolute freq, case freq, mean/median durations, and Disco filtering."""
    model = build_dfg_model(dfg_sample_dataset)

    assert model.total_cases == 3
    assert model.total_events == 9
    assert model.start_activities == {"Start": 3}
    assert model.end_activities == {"Approve": 2, "Reject": 1}

    assert model.activities["Verify"].abs_count == 3
    assert model.activities["Verify"].case_count == 2
    assert model.activities["Verify"].case_coverage_pct == pytest.approx(200.0 / 3.0)

    sv = model.edges[("Start", "Verify")]
    assert sv.abs_count == 2
    assert sv.case_count == 2
    # Durations: 1h (3600s) and 3h (10800s) -> mean 7200s, median 7200s
    assert sv.mean_sec == pytest.approx(7200.0)
    assert sv.median_sec == pytest.approx(7200.0)

    va = model.edges[("Verify", "Approve")]
    # Durations: 3h (10800s) and 1h (3600s) -> mean 7200s
    assert va.abs_count == 2
    assert va.case_count == 2
    assert va.mean_sec == pytest.approx(7200.0)

    vv = model.edges[("Verify", "Verify")]
    assert vv.abs_count == 1
    assert vv.case_count == 1
    assert vv.mean_sec == pytest.approx(1800.0)

    # Full view preserves all 4 activities and 4 edges
    full_view = filter_dfg_model(model, activities_pct=100, paths_pct=100)
    assert len(full_view.visible_activities) == 4
    assert len(full_view.visible_edges) == 4

    # Default Disco backbone (100% activities, 0% paths) keeps all 4 activities connected
    main_view = filter_dfg_model(model, activities_pct=100, paths_pct=0)
    assert len(main_view.visible_activities) == 4
    assert ("Start", "Verify") in main_view.visible_edges
    assert ("Verify", "Approve") in main_view.visible_edges
    assert ("Start", "Reject") in main_view.visible_edges


def test_dfg_renderer_graphviz_and_fallback(
    qapp: QApplication, dfg_sample_dataset: LoadedDataset
) -> None:
    """Verify both Graphviz and pure-Python fallback SVG rendering + duration formatting."""
    assert format_duration_compact(0.0) == "0 dtk"
    assert format_duration_compact(45.0) == "45.0 dtk"
    assert format_duration_compact(1800.0) == "30.0 mnt"
    assert format_duration_compact(7200.0) == "2.0 jam"
    assert format_duration_compact(172800.0) == "2.0 hari"

    special_ds = make_dataset_from_records(
        [
            make_record(1, "C1", "Check <A & B>", "2025-01-01T00:00:00Z"),
            make_record(2, "C1", 'Done "OK"', "2025-01-01T02:00:00Z"),
        ]
    )
    special_model = build_dfg_model(special_ds)

    for mode in DfgMetricMode:
        for rankdir in DfgLayoutDirection:
            res = render_dfg_from_model(
                special_model,
                activities_pct=100,
                paths_pct=100,
                metric_mode=mode,
                rankdir=rankdir,
            )
            assert QSvgRenderer(QByteArray(res.svg_bytes)).isValid()

    # Explicitly test pure-Python SVG fallback path when dot is missing
    model = build_dfg_model(dfg_sample_dataset)
    with patch("core.dfg_renderer.find_graphviz_dot", return_value=None):
        fb_res = render_dfg_from_model(
            model,
            activities_pct=100,
            paths_pct=100,
            metric_mode=DfgMetricMode.PERFORMANCE_MEAN,
            rankdir=DfgLayoutDirection.LEFT_RIGHT,
        )
        assert "Fallback" in fb_res.renderer_backend
        assert QSvgRenderer(QByteArray(fb_res.svg_bytes)).isValid()

    fb_bytes = _render_dfg_fallback_svg(filter_dfg_model(model, 100, 100))
    assert b"<svg" in fb_bytes


def test_import_worker_precomputes_dfg_and_overview_displays_immediately(
    qapp: QApplication, dfg_sample_dataset: LoadedDataset, tmp_path: Path
) -> None:
    """ImportWorker builds & renders DFG, and MainWindow immediately shows it on Overview."""
    xes_path = tmp_path / "import_dfg_test.xes"
    pm4py.write_xes(dfg_sample_dataset.raw_df, str(xes_path))

    worker = ImportWorker(str(xes_path))
    loaded: list[LoadedDataset] = []
    errors: list[tuple[str, str]] = []
    worker.import_succeeded.connect(loaded.append)
    worker.import_failed.connect(lambda c, m: errors.append((c, m)))
    worker.run()

    assert not errors
    assert len(loaded) == 1
    imported_ds = loaded[0]
    assert imported_ds.dfg_model is not None
    assert imported_ds.initial_dfg_render is not None
    assert len(imported_ds.dfg_model.activities) == 4

    win = MainWindow()
    win.show()
    win._on_import_succeeded(imported_ds)

    assert win._state == AppState.DATASET_READY
    assert win.stacked_widget.currentIndex() == 0  # Overview page active
    assert win.page_overview.overview_tabs.currentIndex() == 0  # DFG tab active by default
    assert win.page_overview.dfg_panel.viewer.canvas_stack.currentIndex() == 1
    assert win.page_overview.dfg_panel.viewer.btn_export_svg.isEnabled() is True
    assert win.page_overview.dfg_panel.viewer.btn_export_png.isEnabled() is True

    png_bytes = win.page_overview.dfg_panel.viewer.get_exportable_png_bytes()
    assert png_bytes is not None and png_bytes.startswith(b"\x89PNG")

    win.close()
    qapp.processEvents()


def test_overview_page_dfg_interactive_controls_and_clear(
    qapp: QApplication, dfg_sample_dataset: LoadedDataset
) -> None:
    """Verify Disco sliders, metric radios, orientation toggle, presets, and clear()."""
    page = OverviewPage()
    page.show()
    # Direct load without precomputed dfg_model must still build and show DFG immediately
    assert dfg_sample_dataset.dfg_model is None
    page.load_dataset(dfg_sample_dataset)

    panel = page.dfg_panel
    assert page.overview_tabs.currentIndex() == 0
    assert panel.viewer.canvas_stack.currentIndex() == 1
    assert panel.slider_activities.value() == 100
    assert panel.slider_paths.value() == 0

    # Switch to all paths via preset button
    panel.btn_preset_all.click()
    assert panel.slider_paths.value() == 100
    res_all = panel.current_render_result()
    assert res_all is not None and len(res_all.view.visible_edges) == 4

    # Switch metric to Case Frequency and Performance Mean
    panel.radio_case_freq.click()
    assert panel.current_metric_mode() == DfgMetricMode.CASE_FREQUENCY

    panel.radio_perf_mean.click()
    assert panel.current_metric_mode() == DfgMetricMode.PERFORMANCE_MEAN
    assert "bottleneck" in panel.lbl_dfg_summary.text().lower()

    # Switch layout orientation to Left -> Right
    panel.btn_dir_lr.click()
    assert panel.current_direction() == DfgLayoutDirection.LEFT_RIGHT
    res_lr = panel.current_render_result()
    assert res_lr is not None and res_lr.view.rankdir == DfgLayoutDirection.LEFT_RIGHT

    # Adjust sliders programmatically
    panel.slider_activities.setValue(50)
    assert panel.lbl_activities_pct.text() == "50%"

    # Clear OverviewPage resets DFG back to placeholder state
    page.clear()
    assert panel.viewer.canvas_stack.currentIndex() == 0
    assert panel.slider_activities.isEnabled() is False
    assert panel.viewer.btn_export_svg.isEnabled() is False

    page.close()
    qapp.processEvents()


def test_dfg_viewer_drag_zoom_wheel_and_pinch(
    qapp: QApplication, dfg_sample_dataset: LoadedDataset
) -> None:
    """Verify dragging at Fit zoom, + / - buttons, wheel angleDelta/pixelDelta, and pinch zoom."""
    page = OverviewPage()
    page.resize(1100, 680)
    page.show()
    page.load_dataset(dfg_sample_dataset)
    qapp.processEvents()

    viewer = page.dfg_panel.viewer
    gv = viewer.graphics_view
    assert viewer.canvas_stack.currentIndex() == 1

    # 1. Mouse drag panning must work in BOTH X and Y even at initial Fit zoom
    center = gv.viewport().rect().center()
    before = gv.mapToScene(center)
    QTest.mousePress(
        gv.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, center
    )
    QTest.mouseMove(gv.viewport(), center + QPoint(90, 70))
    QTest.mouseRelease(
        gv.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        center + QPoint(90, 70),
    )
    qapp.processEvents()
    after = gv.mapToScene(center)
    assert after.x() != pytest.approx(before.x())
    assert after.y() != pytest.approx(before.y())

    # 2. Toolbar + / - zoom buttons
    z_fit = gv.current_zoom()
    viewer.btn_zoom_in.click()
    qapp.processEvents()
    z_in = gv.current_zoom()
    assert z_in > z_fit

    viewer.btn_zoom_out.click()
    qapp.processEvents()
    z_out = gv.current_zoom()
    assert z_out < z_in

    # 3. Wheel angleDelta & trackpad pixelDelta-only zoom
    wheel_up = QWheelEvent(
        QPointF(center),
        QPointF(center),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(gv.viewport(), wheel_up)
    qapp.processEvents()
    z_wheel = gv.current_zoom()
    assert z_wheel > z_out

    trackpad_down = QWheelEvent(
        QPointF(center),
        QPointF(center),
        QPoint(0, -30),
        QPoint(0, 0),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate,
        False,
    )
    QApplication.sendEvent(gv.viewport(), trackpad_down)
    qapp.processEvents()
    assert gv.current_zoom() < z_wheel

    # 4. Trackpad pinch-to-zoom (NativeGesture ZoomNativeGesture)
    z_pre_pinch = gv.current_zoom()
    device = QPointingDevice.primaryPointingDevice()
    assert device is not None
    pinch_in = QNativeGestureEvent(
        Qt.NativeGestureType.ZoomNativeGesture,
        device,
        0,
        QPointF(center),
        QPointF(center),
        QPointF(center),
        0.25,
        QPointF(),
    )
    QApplication.sendEvent(gv.viewport(), pinch_in)
    qapp.processEvents()
    assert gv.current_zoom() > z_pre_pinch

    # 5. Reset 100% and Fit buttons
    viewer.btn_reset_zoom.click()
    qapp.processEvents()
    assert gv.current_zoom() == pytest.approx(1.0)
    assert viewer.lbl_zoom.text() == "100%"

    viewer.btn_fit.click()
    qapp.processEvents()
    assert gv.current_zoom() == pytest.approx(z_fit, rel=0.05)

    page.close()
    qapp.processEvents()
