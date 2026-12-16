"""Overview page (F01 & F02): dataset metric cards, activity frequency, and case summary table."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRegularExpression, QSortFilterProxyModel, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.models import LoadedDataset
from ui.table_models import PandasTableModel
from ui.widgets.dfg_panel import DfgPanelWidget


def _create_metric_card(title: str, value: str, subtext: str = "") -> QFrame:
    """Create a high-contrast KPI metric card widget."""
    card = QFrame()
    card.setStyleSheet(
        """
        QFrame {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 8px;
            padding: 2px;
        }
        """
    )
    layout = QVBoxLayout(card)
    layout.setContentsMargins(10, 8, 10, 8)
    layout.setSpacing(4)

    title_lbl = QLabel(title)
    title_lbl.setStyleSheet("font-size: 11.5px; font-weight: 500; color: #64748B; border: none;")
    layout.addWidget(title_lbl)

    val_lbl = QLabel(value)
    val_lbl.setObjectName("metric_value")
    val_lbl.setStyleSheet(
        'font-size: 17px; font-weight: 600; color: #0F172A; border: none; '
        'font-family: "SF Mono", "Menlo", monospace;'
    )
    layout.addWidget(val_lbl)

    if subtext:
        sub_lbl = QLabel(subtext)
        sub_lbl.setObjectName("metric_subtext")
        sub_lbl.setStyleSheet("font-size: 11px; color: #475569; border: none;")
        layout.addWidget(sub_lbl)

    return card


class OverviewPage(QWidget):
    """Page 1: Event Log Overview and summary statistics."""

    request_case_drilldown = Signal(str, str, object)  # (case_id, context_label, highlight_indices)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(14)

        # Header Title
        header_lbl = QLabel("Event Log Overview & Process Map (DFG)")
        header_lbl.setStyleSheet("font-size: 18px; font-weight: 600; color: #0F172A;")
        main_layout.addWidget(header_lbl)

        # 6 Metric Cards in a Grid / Row
        self.cards_layout = QHBoxLayout()
        self.cards_layout.setSpacing(12)

        self.card_cases = _create_metric_card("Total cases", "0 cases")
        self.card_events = _create_metric_card("Total events", "0 events")
        self.card_activities = _create_metric_card("Unique activities", "0 aktivitas")
        self.card_time = _create_metric_card("Time range", "-")
        self.card_duration = _create_metric_card("Mean cycle time", "0.00 hari")
        self.card_attributes = _create_metric_card("Atribut", "Belum ada dataset")

        self.cards_layout.addWidget(self.card_cases)
        self.cards_layout.addWidget(self.card_events)
        self.cards_layout.addWidget(self.card_activities)
        self.cards_layout.addWidget(self.card_time)
        self.cards_layout.addWidget(self.card_duration)
        self.cards_layout.addWidget(self.card_attributes)
        main_layout.addLayout(self.cards_layout)

        # Key Attribute Mapping & Detected Attributes Card (F08)
        self.schema_card = QFrame()
        self.schema_card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 6px; padding: 4px; }"
        )
        schema_layout = QVBoxLayout(self.schema_card)
        schema_layout.setContentsMargins(10, 6, 10, 6)
        schema_layout.setSpacing(3)

        self.lbl_key_mapping = QLabel(
            "Pemetaan Atribut Kunci: Case ID = - | Activity = - | Timestamp = -"
        )
        self.lbl_key_mapping.setWordWrap(True)
        self.lbl_key_mapping.setStyleSheet(
            "font-size: 12px; font-weight: 600; color: #1E293B; border: none;"
        )
        schema_layout.addWidget(self.lbl_key_mapping)

        self.lbl_detected_attrs = QLabel("Atribut Terdeteksi: Belum ada dataset.")
        self.lbl_detected_attrs.setWordWrap(True)
        self.lbl_detected_attrs.setStyleSheet("font-size: 11.5px; color: #475569; border: none;")
        schema_layout.addWidget(self.lbl_detected_attrs)

        self.lbl_warnings = QLabel("")
        self.lbl_warnings.setWordWrap(True)
        self.lbl_warnings.setStyleSheet(
            "background-color: #FEF3C7; color: #92400E; font-size: 11.5px; "
            "padding: 5px 8px; border-radius: 4px; border: 1px solid #F59E0B;"
        )
        self.lbl_warnings.setVisible(False)
        schema_layout.addWidget(self.lbl_warnings)

        main_layout.addWidget(self.schema_card)

        # Main Tabs: Tab 0 = Disco-style DFG Process Map (default) | Tab 1 = Activity & Case Tables
        self.overview_tabs = QTabWidget()

        self.dfg_panel = DfgPanelWidget(self)
        self.overview_tabs.addTab(self.dfg_panel, "Process Map (DFG)")

        tables_tab = QWidget()
        tables_layout = QVBoxLayout(tables_tab)
        tables_layout.setContentsMargins(8, 8, 8, 8)
        tables_layout.setSpacing(0)

        # Split View (40% Left: Activity Freq / 60% Right: Case Summary)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setStyleSheet(
            """
            QSplitter::handle {
                background-color: #CBD5E1;
                width: 3px;
            }
            """
        )

        # Left Panel: Activity Frequency
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(8)

        left_title = QLabel("Distribusi Frekuensi Aktivitas (Terurut Menurun)")
        left_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #1E293B;")
        left_layout.addWidget(left_title)

        self.activity_table_model = PandasTableModel()
        self.activity_table_view = QTableView()
        self.activity_table_view.setModel(self.activity_table_model)
        self.activity_table_view.setAlternatingRowColors(True)
        self.activity_table_view.horizontalHeader().setStretchLastSection(True)
        left_layout.addWidget(self.activity_table_view)
        splitter.addWidget(left_widget)

        # Right Panel: Case Summary Table with Search Box
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.setSpacing(8)

        search_bar_layout = QHBoxLayout()
        search_label = QLabel("Cari Case ID:")
        search_label.setStyleSheet("font-weight: bold; color: #1E293B;")
        search_bar_layout.addWidget(search_label)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter Case ID")
        self.search_input.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; padding: 5px 8px; "
            "border: 1px solid #CBD5E1; border-radius: 4px;"
        )
        self.search_input.textChanged.connect(self._on_search_text_changed)
        search_bar_layout.addWidget(self.search_input)
        right_layout.addLayout(search_bar_layout)

        self.case_summary_table_model = PandasTableModel()
        self.proxy_model = QSortFilterProxyModel(self)
        self.proxy_model.setSourceModel(self.case_summary_table_model)
        self.proxy_model.setFilterKeyColumn(0)  # Filter by case_id column (column 0)
        self.proxy_model.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        self.case_table_view = QTableView()
        self.case_table_view.setModel(self.proxy_model)
        self.case_table_view.setAlternatingRowColors(True)
        self.case_table_view.horizontalHeader().setStretchLastSection(True)
        self.case_table_view.doubleClicked.connect(self._on_case_double_clicked)
        right_layout.addWidget(self.case_table_view)
        splitter.addWidget(right_widget)

        splitter.setSizes([450, 750])
        tables_layout.addWidget(splitter, stretch=1)
        self.overview_tabs.addTab(tables_tab, "Statistik Aktivitas & Daftar Kasus")

        main_layout.addWidget(self.overview_tabs, stretch=1)

    def load_dataset(self, dataset: LoadedDataset) -> None:
        """Populate overview metric cards and tables from loaded dataset."""
        ov = dataset.overview

        # Update card labels
        val_cases = self.card_cases.findChild(QLabel, "metric_value")
        if val_cases:
            val_cases.setText(f"{ov.total_cases:,} cases")

        val_events = self.card_events.findChild(QLabel, "metric_value")
        if val_events:
            val_events.setText(f"{ov.total_events:,} events")

        unique_acts = (
            ov.unique_activities if ov.unique_activities > 0 else len(dataset.activity_freq_df)
        )
        val_acts = self.card_activities.findChild(QLabel, "metric_value")
        if val_acts:
            val_acts.setText(f"{unique_acts:,} aktivitas")

        val_time = self.card_time.findChild(QLabel, "metric_value")
        sub_time = self.card_time.findChild(QLabel, "metric_subtext")
        if val_time:
            val_time.setText(ov.start_time_utc.strftime("%Y-%m-%d"))
        if sub_time:
            sub_time.setText(f"s/d {ov.end_time_utc.strftime('%Y-%m-%d UTC')}")

        val_dur = self.card_duration.findChild(QLabel, "metric_value")
        sub_dur = self.card_duration.findChild(QLabel, "metric_subtext")
        if val_dur:
            val_dur.setText(f"{ov.mean_cycle_time_days:.2f} hari")
        if sub_dur:
            sub_dur.setText(f"Median: {ov.median_cycle_time_days:.2f} hari")

        val_attr = self.card_attributes.findChild(QLabel, "metric_value")
        sub_attr = self.card_attributes.findChild(QLabel, "metric_subtext")
        lifecycle_status = "L: OK" if ov.has_lifecycle else "L: -"
        res_status = "R: OK" if ov.has_resource else "R: -"
        if val_attr:
            val_attr.setText(f"{len(ov.detected_attributes)} Atribut")
        if sub_attr:
            sub_attr.setText(f"Status: {lifecycle_status} | {res_status}")

        self.lbl_key_mapping.setText(
            "Pemetaan Atribut Kunci: "
            "Case ID → case:concept:name (OK) | "
            "Activity → concept:name (OK) | "
            "Timestamp → time:timestamp (UTC OK)"
        )
        if ov.detected_attributes:
            preview_attrs = ", ".join(ov.detected_attributes[:14])
            extra = (
                f" (+{len(ov.detected_attributes) - 14} atribut lainnya)"
                if len(ov.detected_attributes) > 14
                else ""
            )
            self.lbl_detected_attrs.setText(f"Atribut Terdeteksi: {preview_attrs}{extra}")
        else:
            self.lbl_detected_attrs.setText("Atribut Terdeteksi: -")

        if ov.warnings:
            self.lbl_warnings.setText("Catatan Dataset: " + " | ".join(ov.warnings))
            self.lbl_warnings.setVisible(True)
        else:
            self.lbl_warnings.clear()
            self.lbl_warnings.setVisible(False)

        # Update tables & immediately generate/display Disco-style DFG
        self.activity_table_model.set_dataframe(dataset.activity_freq_df)
        self.case_summary_table_model.set_dataframe(dataset.case_summary_df)
        self.activity_table_view.resizeColumnsToContents()
        self.case_summary_table_view_resize()

        self.dfg_panel.set_dataset(dataset)
        self.overview_tabs.setCurrentIndex(0)

    def case_summary_table_view_resize(self) -> None:
        """Auto-size visible case summary columns once populated."""
        self.case_table_view.resizeColumnsToContents()

    def clear(self) -> None:
        """Clear all overview tables, DFG, and reset KPI cards to zero/empty state."""
        self.activity_table_model.set_dataframe(self.activity_table_model._df.iloc[0:0])
        self.case_summary_table_model.set_dataframe(self.case_summary_table_model._df.iloc[0:0])
        self.search_input.clear()
        self.dfg_panel.clear()

        val_cases = self.card_cases.findChild(QLabel, "metric_value")
        if val_cases:
            val_cases.setText("0 cases")

        val_events = self.card_events.findChild(QLabel, "metric_value")
        if val_events:
            val_events.setText("0 events")

        val_acts = self.card_activities.findChild(QLabel, "metric_value")
        if val_acts:
            val_acts.setText("0 aktivitas")

        val_time = self.card_time.findChild(QLabel, "metric_value")
        if val_time:
            val_time.setText("-")

        val_dur = self.card_duration.findChild(QLabel, "metric_value")
        if val_dur:
            val_dur.setText("0.00 hari")

        val_attr = self.card_attributes.findChild(QLabel, "metric_value")
        if val_attr:
            val_attr.setText("Belum ada dataset")

        self.lbl_key_mapping.setText(
            "Pemetaan Atribut Kunci: Case ID = - | Activity = - | Timestamp = -"
        )
        self.lbl_detected_attrs.setText("Atribut Terdeteksi: Belum ada dataset.")
        self.lbl_warnings.clear()
        self.lbl_warnings.setVisible(False)

    def _on_search_text_changed(self, text: str) -> None:
        """Filter case table by case_id using regex pattern."""
        pattern = QRegularExpression.escape(text.strip())
        self.proxy_model.setFilterRegularExpression(pattern)

    def _on_case_double_clicked(self, index: Any) -> None:
        """Handle double click on case summary table to drill down into Case Explorer."""
        if not index.isValid():
            return
        src_index = self.proxy_model.mapToSource(index)
        row = src_index.row()
        df = self.case_summary_table_model._df
        if row < 0 or row >= len(df):
            return
        cid = str(df.iloc[row]["case_id"]).strip()
        if cid:
            self.request_case_drilldown.emit(cid, "", None)

