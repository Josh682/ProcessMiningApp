"""Unit tests for generic Disco-style filtering engine (core/filters.py)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from core.exporter import export_filtered_cases_csv, export_filtered_xes
from core.filters import (
    AttributeFilterRule,
    AttributeMatchMode,
    EndpointsFilterRule,
    FilterMode,
    FilterScope,
    FollowerFilterRule,
    FollowerType,
    PerformanceFilterRule,
    TimeframeFilterRule,
    TimeframeMode,
    TimeframeTimezoneMode,
    VariantFilterRule,
    VariantMatchMode,
    apply_filter_stack,
    compute_dropped_activities,
    compute_variant_summary,
    evaluate_rule,
)
from core.metrics import build_loaded_dataset
from core.models import LoadedDataset
from tests.conftest import make_dataset_from_records, make_record


def test_filters_zero_pyside6_imports() -> None:
    """Verify that core/filters.py is 100% free of Qt/PySide6 imports."""
    filters_path = Path(__file__).resolve().parent.parent / "core" / "filters.py"
    content = filters_path.read_text(encoding="utf-8")
    lower_content = content.lower()

    for forbidden in ["pyside6", "pyqt", "qwidget", "qapplication"]:
        msg = f"Forbidden import '{forbidden}' found in core/filters.py!"
        assert forbidden not in lower_content, msg


def test_attribute_filter_keep_and_drop(edge_cases_dataset: LoadedDataset) -> None:
    """Test AttributeFilterRule for both KEEP_CASES and DROP_CASES modes."""
    # 1. Keep cases containing O_Accepted
    rule_keep = AttributeFilterRule(
        attribute_name="concept:name",
        selected_values=["O_Accepted"],
        mode=FilterMode.KEEP_CASES,
    )
    matching = evaluate_rule(
        edge_cases_dataset.raw_df, edge_cases_dataset.case_summary_df, rule_keep
    )
    assert "Case_T01" in matching
    assert "Case_T03" in matching
    assert "Case_T02" not in matching  # Only has O_Cancelled

    # Apply as stack
    filtered_ds, summaries = apply_filter_stack(edge_cases_dataset, [rule_keep])
    assert len(filtered_ds.case_summary_df) == len(matching)
    assert summaries[0].cases_after == len(matching)
    assert summaries[0].case_retention_pct > 0.0

    # 2. Drop cases containing O_Accepted
    rule_drop = AttributeFilterRule(
        attribute_name="concept:name",
        selected_values=["O_Accepted"],
        mode=FilterMode.DROP_CASES,
    )
    filtered_drop, _ = apply_filter_stack(edge_cases_dataset, [rule_drop])
    assert "Case_T01" not in filtered_drop.case_summary_df["case_id"].values
    assert "Case_T02" in filtered_drop.case_summary_df["case_id"].values


def test_attribute_filter_resource(edge_cases_dataset: LoadedDataset) -> None:
    """Test AttributeFilterRule on org:resource column."""
    rule_res = AttributeFilterRule(
        attribute_name="org:resource",
        selected_values=["User_1"],
        mode=FilterMode.KEEP_CASES,
    )
    matching = evaluate_rule(
        edge_cases_dataset.raw_df, edge_cases_dataset.case_summary_df, rule_res
    )
    assert "Case_T07" in matching
    assert "Case_T08" not in matching  # Has no resource


def test_endpoints_filter(edge_cases_dataset: LoadedDataset) -> None:
    """Test EndpointsFilterRule for start and end activities."""
    # Start with A_Create
    rule_start = EndpointsFilterRule(start_activities=["A_Create"])
    matching_start = evaluate_rule(
        edge_cases_dataset.raw_df, edge_cases_dataset.case_summary_df, rule_start
    )
    assert "Case_T01" in matching_start

    # End with O_Cancelled (Case_T04 and Case_T10b end with O_Cancelled; Case_T02 ends with W_Call)
    rule_end = EndpointsFilterRule(end_activities=["O_Cancelled"])
    matching_end = evaluate_rule(
        edge_cases_dataset.raw_df, edge_cases_dataset.case_summary_df, rule_end
    )
    assert "Case_T04" in matching_end
    assert "Case_T10b" in matching_end
    assert "Case_T02" not in matching_end

    # Both Start with O_Accepted AND End with O_Cancelled
    rule_both = EndpointsFilterRule(
        start_activities=["O_Accepted"],
        end_activities=["O_Cancelled"],
    )
    filtered_both, _ = apply_filter_stack(edge_cases_dataset, [rule_both])
    assert "Case_T04" in filtered_both.case_summary_df["case_id"].values
    for _, row in filtered_both.case_summary_df.iterrows():
        assert row["first_activity"] == "O_Accepted"
        assert row["last_activity"] == "O_Cancelled"


def test_performance_filter(edge_cases_dataset: LoadedDataset) -> None:
    """Test PerformanceFilterRule for duration thresholds."""
    # Min days >= 9.0 (Case_T01 duration is 10.0 days)
    rule_slow = PerformanceFilterRule(min_days=9.0)
    matching = evaluate_rule(
        edge_cases_dataset.raw_df, edge_cases_dataset.case_summary_df, rule_slow
    )
    assert "Case_T01" in matching

    # Max days <= 1.0 day
    rule_fast = PerformanceFilterRule(min_days=0.0, max_days=1.0)
    matching_fast = evaluate_rule(
        edge_cases_dataset.raw_df, edge_cases_dataset.case_summary_df, rule_fast
    )
    assert "Case_T01" not in matching_fast


def test_follower_filter_directly_and_eventually() -> None:
    """Test FollowerFilterRule for DIRECTLY_FOLLOWS and EVENTUALLY_FOLLOWS."""
    records = [
        # Case 1: A -> B -> C (A is directly followed by B; A eventually followed by C)
        make_record(1, "Case_1", "A", "2024-01-01T01:00:00Z"),
        make_record(2, "Case_1", "B", "2024-01-01T02:00:00Z"),
        make_record(3, "Case_1", "C", "2024-01-01T03:00:00Z"),
        # Case 2: A -> X -> B (A is NOT directly followed by B; but A eventually followed by B)
        make_record(4, "Case_2", "A", "2024-01-01T01:00:00Z"),
        make_record(5, "Case_2", "X", "2024-01-01T02:00:00Z"),
        make_record(6, "Case_2", "B", "2024-01-01T03:00:00Z"),
    ]
    ds = make_dataset_from_records(records, "test_follower.xes")

    # Directly Follows: A -> B
    rule_direct = FollowerFilterRule(
        source_activity="A",
        target_activity="B",
        follower_type=FollowerType.DIRECTLY_FOLLOWS,
    )
    direct_matches = evaluate_rule(ds.raw_df, ds.case_summary_df, rule_direct)
    assert "Case_1" in direct_matches
    assert "Case_2" not in direct_matches

    # Eventually Follows: A -> B
    rule_eventual = FollowerFilterRule(
        source_activity="A",
        target_activity="B",
        follower_type=FollowerType.EVENTUALLY_FOLLOWS,
    )
    eventual_matches = evaluate_rule(ds.raw_df, ds.case_summary_df, rule_eventual)
    assert "Case_1" in eventual_matches
    assert "Case_2" in eventual_matches


def test_timeframe_filter() -> None:
    """Test TimeframeFilterRule across start, end, and active modes."""
    records = [
        # Case Jan: 2024-01-01 to 2024-01-10
        make_record(1, "Case_Jan", "A", "2024-01-01T00:00:00Z"),
        make_record(2, "Case_Jan", "B", "2024-01-10T00:00:00Z"),
        # Case Feb: 2024-02-01 to 2024-02-10
        make_record(3, "Case_Feb", "A", "2024-02-01T00:00:00Z"),
        make_record(4, "Case_Feb", "B", "2024-02-10T00:00:00Z"),
    ]
    ds = make_dataset_from_records(records, "timeframe.xes")

    rule_jan = TimeframeFilterRule(
        start_time_utc=datetime(2024, 1, 1, 0, 0, tzinfo=UTC),
        end_time_utc=datetime(2024, 1, 15, 0, 0, tzinfo=UTC),
        timeframe_mode=TimeframeMode.STARTED_IN_TIMEFRAME,
    )
    matching = evaluate_rule(ds.raw_df, ds.case_summary_df, rule_jan)
    assert "Case_Jan" in matching
    assert "Case_Feb" not in matching


def test_filter_stacking_and_toggle(edge_cases_dataset: LoadedDataset) -> None:
    """Test combining multiple filters in a stack and toggling is_enabled."""
    rule1 = AttributeFilterRule(
        attribute_name="concept:name",
        selected_values=["O_Accepted"],
        mode=FilterMode.KEEP_CASES,
        is_enabled=True,
    )
    rule2 = PerformanceFilterRule(
        min_days=5.0,
        mode=FilterMode.KEEP_CASES,
        is_enabled=True,
    )

    filtered_ds, summaries = apply_filter_stack(edge_cases_dataset, [rule1, rule2])
    assert len(summaries) == 2
    assert summaries[0].cases_after >= summaries[1].cases_after
    assert "Case_T01" in filtered_ds.case_summary_df["case_id"].values

    # Disable rule2
    rule2.is_enabled = False
    filtered_disabled, summaries_disabled = apply_filter_stack(edge_cases_dataset, [rule1, rule2])
    assert summaries_disabled[1].is_enabled is False
    assert summaries_disabled[1].cases_after == summaries_disabled[0].cases_after


def test_filter_empty_result(edge_cases_dataset: LoadedDataset) -> None:
    """Test that a filter matching 0 cases produces a valid, clean empty LoadedDataset."""
    rule_empty = AttributeFilterRule(
        attribute_name="concept:name",
        selected_values=["Non_Existent_Activity"],
        mode=FilterMode.KEEP_CASES,
    )
    filtered_ds, summaries = apply_filter_stack(edge_cases_dataset, [rule_empty])
    assert len(filtered_ds.case_summary_df) == 0
    assert len(filtered_ds.raw_df) == 0
    assert filtered_ds.overview.total_cases == 0
    assert filtered_ds.overview.total_events == 0
    assert summaries[0].cases_after == 0


def test_export_filtered_cases_csv(edge_cases_dataset: LoadedDataset, tmp_path: Path) -> None:
    """Test exporting filtered cases summary to CSV."""
    out_file = tmp_path / "filtered_export.csv"
    exported_path = export_filtered_cases_csv(edge_cases_dataset.case_summary_df, out_file)

    assert exported_path.exists()
    assert exported_path.stat().st_size > 0
    read_df = pd.read_csv(exported_path, encoding="utf-8-sig")
    assert "case_id" in read_df.columns
    assert len(read_df) == len(edge_cases_dataset.case_summary_df)


def test_filter_builder_page_and_main_window_integration(
    edge_cases_dataset: LoadedDataset,
) -> None:
    """Test FilterBuilderPage UI rendering, rule stack management, and MainWindow routing."""
    import os
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MainWindow
    from ui.pages.filter_page import FilterBuilderPage

    app = QApplication.instance()
    if app is None:
        app = QApplication(["-platform", "offscreen"])

    page = FilterBuilderPage()
    page.set_dataset(edge_cases_dataset)

    # Initial state: 0 filters, full dataset in table
    assert page.table_model.rowCount() == len(edge_cases_dataset.case_summary_df)
    assert len(page._rules) == 0

    # Add rule programmatically
    rule = AttributeFilterRule(
        attribute_name="concept:name",
        selected_values=["O_Accepted"],
        mode=FilterMode.KEEP_CASES,
    )
    page._rules.append(rule)
    page._reapply_filters()

    assert page.table_model.rowCount() < len(edge_cases_dataset.case_summary_df)
    assert page.table_model.rowCount() > 0

    # Toggle rule off
    page._on_rule_toggled(0, False)
    assert page.table_model.rowCount() == len(edge_cases_dataset.case_summary_df)

    # Toggle rule back on
    page._on_rule_toggled(0, True)
    assert page.table_model.rowCount() < len(edge_cases_dataset.case_summary_df)

    # Delete rule
    page._on_rule_deleted(0)
    assert len(page._rules) == 0
    assert page.table_model.rowCount() == len(edge_cases_dataset.case_summary_df)

    # MainWindow navigation integration (5 general-purpose pages)
    win = MainWindow()
    win._on_import_succeeded(edge_cases_dataset)
    assert len(win.nav_buttons) == 5
    assert win.stacked_widget.count() == 5

    # Navigate to Filter Builder (index 4)
    win._navigate_to_page(4)
    assert win.stacked_widget.currentIndex() == 4

    # Test drilldown routing from FilterBuilderPage to Case Explorer (index 3)
    first_case = edge_cases_dataset.case_summary_df["case_id"].iloc[0]
    win.page_filter_builder.request_case_drilldown.emit(first_case, "Disco Filter", None)
    assert win.stacked_widget.currentIndex() == 3
    assert win.page_case_explorer._current_case_id == first_case

    win.close()
    page.close()


def test_event_level_prefix_lifecycle_numeric_and_xes_roundtrip(tmp_path: Path) -> None:
    """Verify A.1 (prefix event filter + XES export), A.2 (lifecycle + dropped), and A.3."""
    records = [
        {
            **make_record(1, "C1", "A_SUBMITTED", "2024-01-01T00:00:00Z", life="COMPLETE"),
            "case:AMOUNT_REQ": 10000,
        },
        {
            **make_record(2, "C1", "W_Handle", "2024-01-01T01:00:00Z", life="SCHEDULE"),
            "case:AMOUNT_REQ": 10000,
        },
        {
            **make_record(3, "C1", "A_DECLINED", "2024-01-01T02:00:00Z", life="COMPLETE"),
            "case:AMOUNT_REQ": 10000,
        },
        {
            **make_record(4, "C2", "A_SUBMITTED", "2024-01-02T00:00:00Z", life="COMPLETE"),
            "case:AMOUNT_REQ": 20000,
        },
        {
            **make_record(5, "C2", "A_APPROVED", "2024-01-02T01:00:00Z", life="COMPLETE"),
            "case:AMOUNT_REQ": 20000,
        },
        {
            **make_record(6, "C3", "O_CREATED", "2024-01-03T00:00:00Z", life="COMPLETE"),
            "case:AMOUNT_REQ": 25000,
        },
    ]
    ds = make_dataset_from_records(records, "bpic12_synth.xes")

    # A.1: Event-level prefix "A_" -> drops W_Handle & O_CREATED; drops C3 (0 A_ events left)
    rule_a = AttributeFilterRule(
        attribute_name="concept:name",
        match_mode=AttributeMatchMode.PREFIX,
        value_prefix="A_",
        filter_scope=FilterScope.EVENT_LEVEL,
        mode=FilterMode.KEEP_CASES,
    )
    ds_a, _ = apply_filter_stack(ds, [rule_a])
    assert ds_a.overview.total_cases == 2
    assert ds_a.overview.total_events == 4
    assert set(ds_a.raw_df["concept:name"].unique()) == {"A_SUBMITTED", "A_DECLINED", "A_APPROVED"}

    # Export BPIC2012_A.xes and re-import + stack Endpoints A_SUBMITTED -> A_DECLINED (A.5)
    xes_out = export_filtered_xes(ds_a, tmp_path / "BPIC2012_A.xes")
    assert xes_out.exists() and xes_out.stat().st_size > 0
    reloaded = build_loaded_dataset(xes_out)
    assert reloaded.overview.total_cases == 2
    assert reloaded.overview.total_events == 4

    rule_ep = EndpointsFilterRule(start_activities=["A_SUBMITTED"], end_activities=["A_DECLINED"])
    ds_ep, _ = apply_filter_stack(reloaded, [rule_ep])
    assert list(ds_ep.case_summary_df["case_id"]) == ["C1"]

    # A.2: Event-level Lifecycle COMPLETE -> W_Handle disappears
    rule_life = AttributeFilterRule(
        attribute_name="lifecycle:transition",
        selected_values=["COMPLETE"],
        filter_scope=FilterScope.EVENT_LEVEL,
        mode=FilterMode.KEEP_CASES,
    )
    ds_life, _ = apply_filter_stack(ds, [rule_life])
    assert ds_life.overview.total_events == 5
    dropped = compute_dropped_activities(ds.raw_df, ds_life.raw_df)
    assert dropped == ["W_Handle"]

    # A.3: Case attribute AMOUNT_REQ in [10000, 20000] inclusive
    rule_amt = AttributeFilterRule(
        attribute_name="case:AMOUNT_REQ",
        match_mode=AttributeMatchMode.NUMERIC_RANGE,
        min_value=10000.0,
        max_value=20000.0,
        filter_scope=FilterScope.CASE_LEVEL,
        mode=FilterMode.KEEP_CASES,
    )
    ds_amt, _ = apply_filter_stack(ds, [rule_amt])
    assert set(ds_amt.case_summary_df["case_id"]) == {"C1", "C2"}


def test_original_timezone_timeframe_and_variants(tmp_path: Path) -> None:
    """Verify A.6 (original timezone Nov 2011 filter) and A.7 (variant summary + Top-K)."""
    xes_content = """<?xml version="1.0" encoding="UTF-8" ?>
<log xes.version="1.0" xmlns="http://www.xes-standard.org/">
  <trace>
    <string key="concept:name" value="C_NOV_LOCAL"/>
    <event>
      <string key="concept:name" value="A_SUBMITTED"/>
      <date key="time:timestamp" value="2011-11-01T00:30:00.000+01:00"/>
    </event>
    <event>
      <string key="concept:name" value="A_DECLINED"/>
      <date key="time:timestamp" value="2011-12-01T00:30:00.000+01:00"/>
    </event>
  </trace>
  <trace>
    <string key="concept:name" value="C_OCT_LOCAL"/>
    <event>
      <string key="concept:name" value="A_SUBMITTED"/>
      <date key="time:timestamp" value="2011-10-31T23:30:00.000+01:00"/>
    </event>
    <event>
      <string key="concept:name" value="A_APPROVED"/>
      <date key="time:timestamp" value="2011-11-15T12:00:00.000+01:00"/>
    </event>
  </trace>
  <trace>
    <string key="concept:name" value="C_NOV_ONLY"/>
    <event>
      <string key="concept:name" value="A_SUBMITTED"/>
      <date key="time:timestamp" value="2011-11-10T10:00:00.000+01:00"/>
    </event>
    <event>
      <string key="concept:name" value="A_DECLINED"/>
      <date key="time:timestamp" value="2011-11-20T10:00:00.000+01:00"/>
    </event>
  </trace>
</log>
"""
    xes_path = tmp_path / "tz_nov.xes"
    xes_path.write_text(xes_content, encoding="utf-8")
    ds = build_loaded_dataset(xes_path)

    assert "UTC+01:00" in ds.overview.original_tz_label

    # Original local time Nov 2011 start: C_NOV_LOCAL (2011-11-01 00:30+01:00) & C_NOV_ONLY
    rule_nov_local = TimeframeFilterRule(
        start_time_utc=datetime(2011, 11, 1, 0, 0, 0, tzinfo=UTC),
        end_time_utc=datetime(2011, 11, 30, 23, 59, 59, 999999, tzinfo=UTC),
        timeframe_mode=TimeframeMode.STARTED_IN_TIMEFRAME,
        timezone_mode=TimeframeTimezoneMode.ORIGINAL_LOCAL,
    )
    ds_nov, _ = apply_filter_stack(ds, [rule_nov_local])
    assert set(ds_nov.case_summary_df["case_id"]) == {"C_NOV_LOCAL", "C_NOV_ONLY"}
    assert ds_nov.overview.total_events == 4  # All events of C_NOV_LOCAL preserved (incl. Dec!)

    # Stack check: how many of those have event after Nov 2011 (end >= 2011-12-01 local)
    rule_after_nov = TimeframeFilterRule(
        start_time_utc=datetime(2011, 12, 1, 0, 0, 0, tzinfo=UTC),
        end_time_utc=None,
        timeframe_mode=TimeframeMode.COMPLETED_IN_TIMEFRAME,
        timezone_mode=TimeframeTimezoneMode.ORIGINAL_LOCAL,
    )
    ds_after, _ = apply_filter_stack(ds_nov, [rule_after_nov])
    assert list(ds_after.case_summary_df["case_id"]) == ["C_NOV_LOCAL"]

    # Variant summary & Top-1 variant filter
    var_df, _ = compute_variant_summary(ds.raw_df, ds.case_summary_df)
    assert len(var_df) == 2
    assert var_df.iloc[0]["case_count"] == 2
    assert var_df.iloc[0]["variant_trace"] == "A_SUBMITTED → A_DECLINED"

    rule_top1 = VariantFilterRule(top_k=1, variant_match_mode=VariantMatchMode.TOP_K)
    ds_top1, _ = apply_filter_stack(ds, [rule_top1])
    assert set(ds_top1.case_summary_df["case_id"]) == {"C_NOV_LOCAL", "C_NOV_ONLY"}


def test_filter_builder_section_a_ui_tabs_and_dialog(tmp_path: Path) -> None:
    """Verify FilterBuilderPage KPIs (events/activities/variants), tabs, and AddFilterDialog."""
    import os

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication, QLabel

    from ui.dialogs.filter_dialog import AddFilterDialog
    from ui.pages.filter_page import FilterBuilderPage

    app = QApplication.instance()
    if app is None:
        app = QApplication(["-platform", "offscreen"])

    records = [
        make_record(1, "C1", "A_SUBMITTED", "2024-01-01T00:00:00Z", life="COMPLETE"),
        make_record(2, "C1", "W_Extra", "2024-01-01T01:00:00Z", life="START"),
        make_record(3, "C2", "A_SUBMITTED", "2024-01-02T00:00:00Z", life="COMPLETE"),
    ]
    ds = make_dataset_from_records(records, "ui_sec_a.xes")

    page = FilterBuilderPage()
    page.set_dataset(ds)

    assert page.result_tabs.count() == 4
    assert page.events_table_model.rowCount() == 3
    assert page.activity_table_model.rowCount() == 2
    assert page.variant_table_model.rowCount() == 2

    lbl_var = page.card_variants.findChild(QLabel, "kpi_value")
    assert lbl_var is not None and "2 variants" in lbl_var.text()

    # Apply event-level COMPLETE filter via page
    page._rules.append(
        AttributeFilterRule(
            attribute_name="lifecycle:transition",
            selected_values=["COMPLETE"],
            filter_scope=FilterScope.EVENT_LEVEL,
        )
    )
    page._reapply_filters()
    assert page.events_table_model.rowCount() == 2
    assert "W_Extra" in page.lbl_dropped_activities.text()

    # Verify AddFilterDialog creates Prefix and Top-K Variant rules cleanly
    dlg_prefix = AddFilterDialog(ds)
    dlg_prefix.combo_type.setCurrentIndex(0)
    dlg_prefix.combo_attr_scope.setCurrentIndex(1)  # Event-Level
    dlg_prefix.combo_attr_match_mode.setCurrentIndex(1)  # Prefix
    dlg_prefix.edit_attr_prefix.setText("A_")
    dlg_prefix._on_apply_clicked()
    r_pref = dlg_prefix.get_rule()
    assert isinstance(r_pref, AttributeFilterRule)
    assert r_pref.filter_scope == FilterScope.EVENT_LEVEL
    assert r_pref.match_mode == AttributeMatchMode.PREFIX
    assert r_pref.value_prefix == "A_"

    dlg_var = AddFilterDialog(ds)
    dlg_var.combo_type.setCurrentIndex(5)  # Variant Filter
    dlg_var.spin_variant_top_k.setValue(1)
    dlg_var._on_apply_clicked()
    r_var = dlg_var.get_rule()
    assert isinstance(r_var, VariantFilterRule)
    assert r_var.top_k == 1

    # Regression test: Timeframe Filter from QComboBox.currentData() must coerce StrEnum cleanly
    dlg_tf = AddFilterDialog(ds)
    dlg_tf.show()
    dlg_tf.combo_type.setCurrentIndex(4)  # Timeframe Filter
    app.processEvents()
    assert dlg_tf.stack.currentIndex() == 4
    assert dlg_tf.page_timeframe.isVisible() is True
    assert dlg_tf.dt_start.isVisible() is True
    assert dlg_tf.dt_end.isVisible() is True
    dlg_tf._on_apply_clicked()
    r_tf = dlg_tf.get_rule()
    assert isinstance(r_tf, TimeframeFilterRule)
    assert isinstance(r_tf.timeframe_mode, TimeframeMode)
    assert isinstance(r_tf.timezone_mode, TimeframeTimezoneMode)
    assert "Timeframe" in r_tf.describe()

    page._rules.append(r_tf)
    page._reapply_filters()
    assert page.table_model.rowCount() >= 1

    dlg_tf.close()
    dlg_prefix.close()
    dlg_var.close()
    page.close()

