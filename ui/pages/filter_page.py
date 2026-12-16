"""FilterBuilderPage for interactive Disco-style stacked filtering & sublog export."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.exporter import export_filtered_cases_csv, export_filtered_xes
from core.filters import (
    BaseFilterRule,
    FilterStepSummary,
    apply_filter_stack,
    compute_dropped_activities,
    compute_variant_summary,
)
from core.models import LoadedDataset
from ui.dialogs.filter_dialog import AddFilterDialog
from ui.table_models import PandasTableModel


class FilterCard(QFrame):
    """Visual card for an individual rule in the filter stack."""

    rule_toggled = Signal(int, bool)
    rule_deleted = Signal(int)

    def __init__(
        self,
        rule_idx: int,
        rule: BaseFilterRule,
        summary: FilterStepSummary | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.rule_idx = rule_idx
        self.rule = rule

        self.setStyleSheet(
            "FilterCard { background-color: #FFFFFF; border: 1px solid #CBD5E1; "
            "border-radius: 6px; padding: 6px; } "
            "FilterCard:hover { border-color: #94A3B8; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        top_row = QHBoxLayout()

        self.chk_enabled = QCheckBox()
        self.chk_enabled.setChecked(rule.is_enabled)
        self.chk_enabled.toggled.connect(self._on_toggled)
        top_row.addWidget(self.chk_enabled)

        badge_type = QLabel(f"#{rule_idx + 1} {rule.filter_type.value}")
        badge_type.setStyleSheet(
            "font-size: 11px; font-weight: bold; color: #0284C7; "
            "background-color: #E0F2FE; padding: 2px 6px; border-radius: 4px;"
        )
        top_row.addWidget(badge_type)
        top_row.addStretch()

        btn_delete = QPushButton("✕")
        btn_delete.setToolTip("Hapus filter ini")
        btn_delete.setFixedSize(20, 20)
        btn_delete.setStyleSheet(
            "QPushButton { background: transparent; color: #94A3B8; "
            "font-weight: bold; border: none; } "
            "QPushButton:hover { color: #DC2626; background: #FEE2E2; border-radius: 10px; }"
        )
        btn_delete.clicked.connect(lambda: self.rule_deleted.emit(self.rule_idx))
        top_row.addWidget(btn_delete)
        layout.addLayout(top_row)

        desc_lbl = QLabel(rule.describe())
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(
            "font-size: 12px; color: #0F172A; font-weight: 500;"
            if rule.is_enabled
            else "font-size: 12px; color: #94A3B8; font-style: italic;"
        )
        layout.addWidget(desc_lbl)

        if summary is not None:
            pct_str = f"{summary.case_retention_pct:.2f}%"
            stat_lbl = QLabel(
                f"Lolos: {summary.cases_after:,} cases · "
                f"{summary.events_after:,} events ({pct_str})"
                if rule.is_enabled
                else "Filter nonaktif (dilewati)"
            )
            stat_lbl.setStyleSheet("font-size: 11px; color: #64748B;")
            layout.addWidget(stat_lbl)

    def _on_toggled(self, checked: bool) -> None:
        self.rule.is_enabled = checked
        self.rule_toggled.emit(self.rule_idx, checked)


class FilterBuilderPage(QWidget):
    """Interactive Disco-style filter builder page with case, event, activity, and variant views."""

    request_case_drilldown = Signal(str, str, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dataset: LoadedDataset | None = None
        self._filtered_dataset: LoadedDataset | None = None
        self._rules: list[BaseFilterRule] = []
        self._step_summaries: list[FilterStepSummary] = []

        self._init_ui()

    def set_dataset(self, dataset: LoadedDataset | None) -> None:
        """Assign active dataset reference and reset filter stack."""
        self._dataset = dataset
        self._rules.clear()
        self._step_summaries.clear()
        self._reapply_filters()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        title_lbl = QLabel("Filter Builder ala Fluxicon Disco")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: bold; color: #0F172A;")
        layout.addWidget(title_lbl)

        desc_lbl = QLabel(
            "Susun filter berbasis kasus atau event (Attribute, Prefix, Rentang Angka, "
            "Endpoints, Performance, Follower, Timeframe, Variant), lalu tinjau sublog & ekspor "
            "XES."
        )
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("font-size: 12.5px; color: #475569;")
        layout.addWidget(desc_lbl)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setStyleSheet("QSplitter::handle { background-color: #CBD5E1; width: 2px; }")

        # ----------------------------------------------------------------------
        # Left Panel: Filter Stack
        # ----------------------------------------------------------------------
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 10, 0)
        left_layout.setSpacing(10)

        stack_header = QHBoxLayout()
        stack_title = QLabel("Tumpukan Filter (Filter Stack)")
        stack_title.setStyleSheet("font-size: 13.5px; font-weight: bold; color: #1E293B;")
        stack_header.addWidget(stack_title)
        stack_header.addStretch()

        self.btn_reset_all = QPushButton("Reset Semua")
        self.btn_reset_all.setStyleSheet(
            "background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; "
            "padding: 3px 8px; border-radius: 4px; font-size: 11px;"
        )
        self.btn_reset_all.clicked.connect(self._on_reset_all_clicked)
        stack_header.addWidget(self.btn_reset_all)
        left_layout.addLayout(stack_header)

        self.btn_add_filter = QPushButton("+ Tambah Filter Baru")
        self.btn_add_filter.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; font-weight: bold; "
            "padding: 8px 12px; border-radius: 6px; font-size: 13px;"
        )
        self.btn_add_filter.clicked.connect(self._on_add_filter_clicked)
        left_layout.addWidget(self.btn_add_filter)

        self.waterfall_card = QFrame()
        self.waterfall_card.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #E2E8F0; "
            "border-radius: 6px; padding: 6px;"
        )
        wf_layout = QVBoxLayout(self.waterfall_card)
        wf_layout.setContentsMargins(8, 6, 8, 6)
        wf_layout.setSpacing(2)

        self.lbl_waterfall_title = QLabel("Status Saringan:")
        self.lbl_waterfall_title.setStyleSheet(
            "font-size: 11px; font-weight: bold; color: #64748B;"
        )
        wf_layout.addWidget(self.lbl_waterfall_title)

        self.lbl_waterfall_metric = QLabel("Belum ada filter diterapkan.")
        self.lbl_waterfall_metric.setWordWrap(True)
        self.lbl_waterfall_metric.setStyleSheet(
            "font-size: 12px; font-weight: bold; color: #0F172A;"
        )
        wf_layout.addWidget(self.lbl_waterfall_metric)
        left_layout.addWidget(self.waterfall_card)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")

        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch()

        self.scroll_area.setWidget(self.cards_container)
        left_layout.addWidget(self.scroll_area, stretch=1)

        splitter.addWidget(left_widget)

        # ----------------------------------------------------------------------
        # Right Panel: 6 KPIs, Toolbar, & Tabbed Results
        # ----------------------------------------------------------------------
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(10, 0, 0, 0)
        right_layout.setSpacing(10)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)

        self.card_total = self._make_kpi_card("CASES LOLOS", "0 cases", "#2563EB")
        self.card_events = self._make_kpi_card("EVENTS", "0 events", "#0F172A")
        self.card_activities = self._make_kpi_card("AKTIVITAS UNIK", "0 aktivitas", "#0F172A")
        self.card_variants = self._make_kpi_card("PROCESS VARIANTS", "0 variants", "#7C3AED")
        self.card_retention = self._make_kpi_card("RETENSI DATA", "100.00%", "#16A34A")
        self.card_duration = self._make_kpi_card("RATA-RATA DURASI", "0.00 hari", "#D97706")

        for card in (
            self.card_total,
            self.card_events,
            self.card_activities,
            self.card_variants,
            self.card_retention,
            self.card_duration,
        ):
            kpi_row.addWidget(card)
        right_layout.addLayout(kpi_row)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        lbl_search = QLabel("Cari Case ID:")
        lbl_search.setStyleSheet("font-weight: bold; color: #1E293B;")
        toolbar.addWidget(lbl_search)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Ketik Case ID...")
        self.search_input.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 4px; padding: 5px 8px;"
        )
        self.search_input.textChanged.connect(self._on_search_changed)
        toolbar.addWidget(self.search_input, stretch=1)

        self.btn_drilldown = QPushButton("Lihat di Case Explorer")
        self.btn_drilldown.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; font-weight: bold; "
            "padding: 6px 12px; border-radius: 4px; font-size: 12px;"
        )
        self.btn_drilldown.clicked.connect(self._on_drilldown_clicked)
        toolbar.addWidget(self.btn_drilldown)

        self.btn_export = QPushButton("Export Kasus CSV")
        self.btn_export.setStyleSheet(
            "background-color: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1; "
            "padding: 6px 12px; border-radius: 4px; font-size: 12px; font-weight: 500;"
        )
        self.btn_export.clicked.connect(self._on_export_clicked)
        toolbar.addWidget(self.btn_export)

        self.btn_export_xes = QPushButton("Export Sublog XES")
        self.btn_export_xes.setToolTip("Simpan event log hasil filter sebagai file .xes / .xes.gz")
        self.btn_export_xes.setStyleSheet(
            "background-color: #EFF6FF; color: #1D4ED8; border: 1px solid #93C5FD; "
            "padding: 6px 12px; border-radius: 4px; font-size: 12px; font-weight: 600;"
        )
        self.btn_export_xes.clicked.connect(self._on_export_xes_clicked)
        toolbar.addWidget(self.btn_export_xes)

        right_layout.addLayout(toolbar)

        self.result_tabs = QTabWidget()

        # Tab 0: Case Summary (preserves self.table_model / self.table_view / self.proxy_model)
        self.table_model = PandasTableModel()
        self.proxy_model = QSortFilterProxyModel(self)
        self.proxy_model.setSourceModel(self.table_model)
        self.proxy_model.setFilterKeyColumn(0)
        self.proxy_model.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        self.table_view = QTableView()
        self.table_view.setModel(self.proxy_model)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.horizontalHeader().setStretchLastSection(True)
        self.table_view.horizontalHeader().setResizeContentsPrecision(50)
        self.table_view.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table_view.doubleClicked.connect(self._on_table_double_clicked)
        self.result_tabs.addTab(self.table_view, "Data Kasus (Summary)")

        # Tab 1: Filtered Event Log Rows
        self.events_table_model = PandasTableModel()
        self.events_table_view = QTableView()
        self.events_table_view.setModel(self.events_table_model)
        self.events_table_view.setAlternatingRowColors(True)
        self.events_table_view.horizontalHeader().setStretchLastSection(True)
        self.events_table_view.horizontalHeader().setResizeContentsPrecision(50)
        self.result_tabs.addTab(self.events_table_view, "Data Event Log")

        # Tab 2: Activity Frequency & Dropped Activities
        act_tab = QWidget()
        act_layout = QVBoxLayout(act_tab)
        act_layout.setContentsMargins(6, 6, 6, 6)
        act_layout.setSpacing(8)

        self.lbl_dropped_activities = QLabel("Belum ada dataset.")
        self.lbl_dropped_activities.setWordWrap(True)
        self.lbl_dropped_activities.setStyleSheet(
            "background-color: #F8FAFC; color: #334155; font-size: 12px; "
            "padding: 6px 10px; border-radius: 4px; border: 1px solid #E2E8F0;"
        )
        act_layout.addWidget(self.lbl_dropped_activities)

        self.activity_table_model = PandasTableModel()
        self.activity_table_view = QTableView()
        self.activity_table_view.setModel(self.activity_table_model)
        self.activity_table_view.setAlternatingRowColors(True)
        self.activity_table_view.horizontalHeader().setStretchLastSection(True)
        self.activity_table_view.horizontalHeader().setResizeContentsPrecision(50)
        act_layout.addWidget(self.activity_table_view, stretch=1)
        self.result_tabs.addTab(act_tab, "Aktivitas & Perubahan")

        # Tab 3: Process Variants
        self.variant_table_model = PandasTableModel()
        self.variant_table_view = QTableView()
        self.variant_table_view.setModel(self.variant_table_model)
        self.variant_table_view.setAlternatingRowColors(True)
        self.variant_table_view.horizontalHeader().setStretchLastSection(True)
        self.variant_table_view.horizontalHeader().setResizeContentsPrecision(50)
        self.result_tabs.addTab(self.variant_table_view, "Process Variants")

        right_layout.addWidget(self.result_tabs, stretch=1)

        splitter.addWidget(right_widget)
        splitter.setSizes([350, 830])
        layout.addWidget(splitter, stretch=1)

    def _make_kpi_card(self, title: str, init_val: str, val_color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(
            "background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 6px; padding: 6px;"
        )
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(8, 6, 8, 6)
        c_layout.setSpacing(3)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 10.5px; font-weight: bold; color: #64748B; border: none;")
        c_layout.addWidget(t_lbl)

        v_lbl = QLabel(init_val)
        v_lbl.setObjectName("kpi_value")
        v_lbl.setStyleSheet(
            f"font-size: 15.5px; font-weight: bold; color: {val_color}; border: none;"
        )
        c_layout.addWidget(v_lbl)
        return card

    def _on_search_changed(self, text: str) -> None:
        self.proxy_model.setFilterFixedString(text.strip())

    def _on_add_filter_clicked(self) -> None:
        if self._dataset is None or self._dataset.raw_df.empty:
            QMessageBox.information(
                self, "Belum Ada Dataset", "Silakan impor file log XES terlebih dahulu."
            )
            return

        try:
            dialog = AddFilterDialog(self._dataset, self)
            if dialog.exec():
                rule = dialog.get_rule()
                if rule is not None:
                    self._rules.append(rule)
                    try:
                        self._reapply_filters()
                    except Exception:
                        self._rules.pop()
                        self._reapply_filters()
                        raise
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Gagal Menerapkan Filter",
                f"Terjadi kesalahan saat membuka atau menerapkan filter:\n\n{exc}",
            )

    def _on_reset_all_clicked(self) -> None:
        if not self._rules:
            return
        reply = QMessageBox.question(
            self,
            "Reset Filter",
            "Apakah Anda yakin ingin menghapus seluruh filter aktif?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._rules.clear()
            self._reapply_filters()

    def _on_rule_toggled(self, idx: int, checked: bool) -> None:
        if 0 <= idx < len(self._rules):
            self._rules[idx].is_enabled = checked
            self._reapply_filters()

    def _on_rule_deleted(self, idx: int) -> None:
        if 0 <= idx < len(self._rules):
            del self._rules[idx]
            self._reapply_filters()

    @staticmethod
    def _build_display_events_df(raw_df: pd.DataFrame) -> pd.DataFrame:
        if raw_df.empty:
            return pd.DataFrame()
        df = raw_df.copy()
        if "_orig_tz_offset_min" in df.columns:
            offsets = df["_orig_tz_offset_min"].fillna(0).astype("int64")
            if (offsets != 0).any():
                utc_naive = pd.to_datetime(df["time:timestamp"], utc=True).dt.tz_localize(None)
                local_dt = utc_naive + pd.to_timedelta(offsets, unit="m")
                signs = offsets.map(
                    lambda m: (
                        "UTC"
                        if int(m) == 0
                        else f"{'+' if int(m) > 0 else '-'}"
                        f"{abs(int(m)) // 60:02d}:{abs(int(m)) % 60:02d}"
                    )
                )
                df["local_timestamp"] = local_dt.dt.strftime("%Y-%m-%d %H:%M:%S") + " " + signs
                cols = list(df.columns)
                cols.remove("local_timestamp")
                ts_pos = cols.index("time:timestamp") + 1 if "time:timestamp" in cols else 0
                cols.insert(ts_pos, "local_timestamp")
                df = df[cols]
            df = df.drop(columns=["_orig_tz_offset_min"], errors="ignore")
        return df

    def _reapply_filters(self) -> None:
        if self._dataset is None:
            self._filtered_dataset = None
            self.table_model.set_dataframe(pd.DataFrame())
            self.events_table_model.set_dataframe(pd.DataFrame())
            self.activity_table_model.set_dataframe(pd.DataFrame())
            self.variant_table_model.set_dataframe(pd.DataFrame())
            self.lbl_dropped_activities.setText("Belum ada dataset.")
            self.lbl_waterfall_metric.setText("Belum ada filter diterapkan.")
            self._update_kpis(0, 0, 0, 0, 0.0, 0.0)
            self._render_filter_cards()
            return

        self._filtered_dataset, self._step_summaries = apply_filter_stack(
            self._dataset, self._rules
        )

        total_orig = self._dataset.overview.total_cases
        total_curr = self._filtered_dataset.overview.total_cases
        total_events_orig = self._dataset.overview.total_events
        total_events_curr = self._filtered_dataset.overview.total_events
        unique_acts = self._filtered_dataset.overview.unique_activities

        variant_df, _ = compute_variant_summary(
            self._filtered_dataset.raw_df, self._filtered_dataset.case_summary_df
        )
        variant_count = int(len(variant_df))

        retention_pct = (total_curr / total_orig * 100.0) if total_orig > 0 else 0.0
        mean_dur = self._filtered_dataset.overview.mean_cycle_time_days

        if self._rules:
            active_count = sum(1 for r in self._rules if r.is_enabled)
            self.lbl_waterfall_metric.setText(
                f"{total_orig:,} → {total_curr:,} cases ({retention_pct:.2f}%)\n"
                f"{total_events_orig:,} → {total_events_curr:,} events | "
                f"{unique_acts:,} aktivitas | {variant_count:,} variants | "
                f"{active_count} filter aktif"
            )
        else:
            self.lbl_waterfall_metric.setText(
                f"Dataset utuh: {total_orig:,} cases | {total_events_orig:,} events | "
                f"{unique_acts:,} aktivitas | {variant_count:,} variants"
            )

        self._update_kpis(
            total_curr,
            total_events_curr,
            unique_acts,
            variant_count,
            retention_pct,
            mean_dur,
        )

        # Update all 4 result tables
        self.table_model.set_dataframe(self._filtered_dataset.case_summary_df)
        self.events_table_model.set_dataframe(
            self._build_display_events_df(self._filtered_dataset.raw_df)
        )
        self.activity_table_model.set_dataframe(self._filtered_dataset.activity_freq_df)
        self.variant_table_model.set_dataframe(variant_df)

        self.events_table_view.resizeColumnsToContents()
        self.activity_table_view.resizeColumnsToContents()
        self.variant_table_view.resizeColumnsToContents()

        # Update dropped activities summary (answers A.2 directly)
        dropped = compute_dropped_activities(
            self._dataset.raw_df, self._filtered_dataset.raw_df
        )
        if dropped:
            self.lbl_dropped_activities.setText(
                f"Aktivitas Tidak Lagi Muncul Setelah Filtering ({len(dropped)}): "
                + ", ".join(dropped)
            )
            self.lbl_dropped_activities.setStyleSheet(
                "background-color: #FEF3C7; color: #92400E; font-size: 12px; font-weight: 600; "
                "padding: 6px 10px; border-radius: 4px; border: 1px solid #F59E0B;"
            )
        else:
            self.lbl_dropped_activities.setText(
                f"Seluruh {self._dataset.overview.unique_activities:,} aktivitas asli "
                "masih muncul pada hasil filter saat ini."
            )
            self.lbl_dropped_activities.setStyleSheet(
                "background-color: #F8FAFC; color: #334155; font-size: 12px; "
                "padding: 6px 10px; border-radius: 4px; border: 1px solid #E2E8F0;"
            )

        self._render_filter_cards()

    def _update_kpis(
        self,
        cases: int,
        events: int,
        activities: int,
        variants: int,
        retention_pct: float,
        mean_duration: float,
    ) -> None:
        updates = [
            (self.card_total, f"{cases:,} cases"),
            (self.card_events, f"{events:,} events"),
            (self.card_activities, f"{activities:,} aktivitas"),
            (self.card_variants, f"{variants:,} variants"),
            (self.card_retention, f"{retention_pct:.2f}%"),
            (self.card_duration, f"{mean_duration:.2f} hari"),
        ]
        for card, text in updates:
            val_lbl = card.findChild(QLabel, "kpi_value")
            if val_lbl:
                val_lbl.setText(text)

    def _render_filter_cards(self) -> None:
        while self.cards_layout.count() > 1:
            child = self.cards_layout.takeAt(0)
            if child is not None:
                w = child.widget()
                if w is not None:
                    w.deleteLater()

        for idx, rule in enumerate(self._rules):
            summary = self._step_summaries[idx] if idx < len(self._step_summaries) else None
            card = FilterCard(idx, rule, summary, self.cards_container)
            card.rule_toggled.connect(self._on_rule_toggled)
            card.rule_deleted.connect(self._on_rule_deleted)
            self.cards_layout.insertWidget(idx, card)

    def _on_drilldown_clicked(self) -> None:
        selected_indexes = self.table_view.selectionModel().selectedRows()
        if not selected_indexes:
            QMessageBox.information(
                self,
                "Pilih Baris Kasus",
                "Silakan pilih salah satu kasus dari tabel Data Kasus terlebih dahulu.",
            )
            return
        row = selected_indexes[0].row()
        source_idx = self.proxy_model.mapToSource(self.proxy_model.index(row, 0))
        case_id = str(self.table_model.data(source_idx, Qt.ItemDataRole.DisplayRole))
        self.request_case_drilldown.emit(case_id, "Disco Filter", None)

    def _on_table_double_clicked(self, index: QModelIndex) -> None:
        source_idx = self.proxy_model.mapToSource(index)
        row = source_idx.row()
        df = self.table_model.get_dataframe()
        if 0 <= row < len(df):
            case_id = str(df.iloc[row]["case_id"])
            self.request_case_drilldown.emit(case_id, "Disco Filter", None)

    def _on_export_clicked(self) -> None:
        if self._filtered_dataset is None or self._filtered_dataset.case_summary_df.empty:
            QMessageBox.information(
                self,
                "Tidak Ada Data",
                "Tidak ada kasus yang dapat diekspor pada hasil filter saat ini.",
            )
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Ekspor Kasus Hasil Saringan ke CSV",
            "filtered_cases.csv",
            "CSV Files (*.csv)",
        )
        if not file_path:
            return

        try:
            export_filtered_cases_csv(self._filtered_dataset.case_summary_df, Path(file_path))
            cnt = len(self._filtered_dataset.case_summary_df)
            QMessageBox.information(
                self,
                "Ekspor Berhasil",
                f"Berhasil mengekspor {cnt:,} kasus ke:\n{file_path}",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, "Gagal Ekspor", f"Terjadi kesalahan saat mengekspor CSV:\n{exc}"
            )

    def _on_export_xes_clicked(self) -> None:
        if self._filtered_dataset is None or self._filtered_dataset.raw_df.empty:
            QMessageBox.information(
                self,
                "Tidak Ada Data",
                "Tidak ada event log yang dapat diekspor pada hasil filter saat ini.",
            )
            return

        default_name = "filtered_sublog.xes"
        if self._dataset is not None:
            stem = Path(self._dataset.file_path).stem
            if stem.endswith(".xes"):
                stem = stem[:-4]
            if stem:
                default_name = f"{stem}_filtered.xes"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Ekspor Sublog Hasil Filter ke XES",
            default_name,
            "XES Files (*.xes *.xes.gz);;All Files (*)",
        )
        if not file_path:
            return

        try:
            saved = export_filtered_xes(self._filtered_dataset, Path(file_path))
            ev_cnt = len(self._filtered_dataset.raw_df)
            cs_cnt = len(self._filtered_dataset.case_summary_df)
            QMessageBox.information(
                self,
                "Ekspor XES Berhasil",
                f"Berhasil mengekspor sublog ({cs_cnt:,} cases, {ev_cnt:,} events) ke:\n{saved}",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, "Gagal Ekspor XES", f"Terjadi kesalahan saat mengekspor XES:\n{exc}"
            )
