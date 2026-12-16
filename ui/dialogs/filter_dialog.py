"""AddFilterDialog for configuring Disco-style filtering rules."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
from PySide6.QtCore import QDate, QDateTime, Qt, QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.filters import (
    AttributeFilterRule,
    AttributeMatchMode,
    BaseFilterRule,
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
    compute_variant_summary,
)
from core.models import LoadedDataset


class AddFilterDialog(QDialog):
    """Modal dialog allowing users to create any of the 6 Disco filter rules."""

    def __init__(self, dataset: LoadedDataset, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tambah Filter ala Fluxicon Disco")
        self.setMinimumSize(560, 480)
        self.resize(640, 580)

        self._dataset = dataset
        self._created_rule: BaseFilterRule | None = None

        self._init_ui()

    def get_rule(self) -> BaseFilterRule | None:
        """Return the created rule after dialog accepted, or None if cancelled."""
        return self._created_rule

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel("Tambah Filter Baru")
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #0F172A;")
        layout.addWidget(title)

        subtitle = QLabel("Pilih tipe filter Disco dan tentukan kriteria penyaringan kasus/event.")
        subtitle.setStyleSheet("font-size: 12px; color: #475569;")
        layout.addWidget(subtitle)

        top_form = QFormLayout()
        top_form.setSpacing(10)

        self.combo_type = QComboBox()
        self.combo_type.addItems(
            [
                "Attribute Filter (Aktivitas / Lifecycle / Resource / Case Attr)",
                "Endpoints Filter (Aktivitas Awal & Akhir)",
                "Performance Filter (Durasi Kasus / Cycle Time)",
                "Follower Filter (Urutan Pasangan Kejadian)",
                "Timeframe Filter (Rentang Waktu / Zona Waktu Asli & UTC)",
                "Variant Filter (Process Variant / Top N Variant)",
            ]
        )
        self.combo_type.currentIndexChanged.connect(self._on_type_changed)
        top_form.addRow("Tipe Filter:", self.combo_type)

        self.combo_mode = QComboBox()
        self.combo_mode.addItems(
            [
                "Simpan yang Cocok (Keep)",
                "Buang yang Cocok (Drop)",
            ]
        )
        top_form.addRow("Mode Aksi:", self.combo_mode)
        layout.addLayout(top_form)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #E2E8F0;")
        layout.addWidget(sep)

        self.stack = QStackedWidget()
        self.page_attr = self._create_attribute_form()
        self.page_endpoints = self._create_endpoints_form()
        self.page_perf = self._create_performance_form()
        self.page_follower = self._create_follower_form()
        self.page_timeframe = self._create_timeframe_form()
        self.page_variant = self._create_variant_form()

        self.stack.addWidget(self.page_attr)       # Index 0
        self.stack.addWidget(self.page_endpoints)  # Index 1
        self.stack.addWidget(self.page_perf)       # Index 2
        self.stack.addWidget(self.page_follower)   # Index 3
        self.stack.addWidget(self.page_timeframe)  # Index 4
        self.stack.addWidget(self.page_variant)    # Index 5

        layout.addWidget(self.stack, stretch=1)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_cancel = QPushButton("Batal")
        self.btn_cancel.setStyleSheet(
            "background-color: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1; "
            "padding: 6px 16px; border-radius: 6px; font-weight: 500;"
        )
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_cancel)

        self.btn_apply = QPushButton("Terapkan Filter")
        self.btn_apply.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; border: none; "
            "padding: 6px 18px; border-radius: 6px; font-weight: bold;"
        )
        self.btn_apply.clicked.connect(self._on_apply_clicked)
        btn_layout.addWidget(self.btn_apply)

        layout.addLayout(btn_layout)

    def _on_type_changed(self, index: int) -> None:
        self.stack.setCurrentIndex(index)

    # --------------------------------------------------------------------------
    # Form 1: Attribute Filter (Exact / Prefix / Numeric Range; Case / Event Scope)
    # --------------------------------------------------------------------------
    def _create_attribute_form(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(8)

        self.combo_attr_name = QComboBox()
        self.combo_attr_name.addItem("Aktivitas (concept:name)", "concept:name")
        if self._dataset.overview.has_resource:
            self.combo_attr_name.addItem("Resource (org:resource)", "org:resource")
        if self._dataset.overview.has_lifecycle:
            self.combo_attr_name.addItem("Lifecycle (lifecycle:transition)", "lifecycle:transition")
        standard_skip = {
            "case:concept:name",
            "concept:name",
            "time:timestamp",
            "org:resource",
            "lifecycle:transition",
            "_orig_idx",
            "_orig_tz_offset_min",
        }
        for attr_name in self._dataset.overview.detected_attributes:
            if attr_name not in standard_skip and attr_name in self._dataset.raw_df.columns:
                if attr_name.startswith("case:"):
                    display_lbl = f"{attr_name[5:]} (Case Attribute: {attr_name})"
                else:
                    display_lbl = attr_name
                self.combo_attr_name.addItem(display_lbl, attr_name)
        self.combo_attr_name.currentIndexChanged.connect(self._on_attribute_changed)
        form.addRow("Atribut:", self.combo_attr_name)

        self.combo_attr_scope = QComboBox()
        self.combo_attr_scope.addItem(
            "Case-Level (Pertahankan semua event pada kasus yang cocok)",
            FilterScope.CASE_LEVEL,
        )
        self.combo_attr_scope.addItem(
            "Event-Level (Saring baris event; hapus kasus jika 0 event tersisa)",
            FilterScope.EVENT_LEVEL,
        )
        form.addRow("Cakupan (Scope):", self.combo_attr_scope)

        self.combo_attr_match_mode = QComboBox()
        self.combo_attr_match_mode.addItem(
            "Pilih Nilai Spesifik (Checklist)",
            AttributeMatchMode.EXACT_VALUES,
        )
        self.combo_attr_match_mode.addItem(
            "Awalan Teks (Prefix, misal: A_)",
            AttributeMatchMode.PREFIX,
        )
        self.combo_attr_match_mode.addItem(
            "Rentang Angka (Min – Max Inklusif)",
            AttributeMatchMode.NUMERIC_RANGE,
        )
        self.combo_attr_match_mode.currentIndexChanged.connect(self._on_attr_match_mode_changed)
        form.addRow("Kriteria Cocok:", self.combo_attr_match_mode)
        layout.addLayout(form)

        self.attr_match_stack = QStackedWidget()

        # Sub-page 0: Checklist
        chk_page = QWidget()
        chk_layout = QVBoxLayout(chk_page)
        chk_layout.setContentsMargins(0, 4, 0, 0)
        chk_layout.setSpacing(6)

        search_row = QHBoxLayout()
        self.edit_attr_search = QLineEdit()
        self.edit_attr_search.setPlaceholderText("Cari atau saring daftar nilai...")
        self.edit_attr_search.textChanged.connect(self._filter_attr_checklist)
        search_row.addWidget(self.edit_attr_search, stretch=1)

        btn_all = QPushButton("Pilih Tampil")
        btn_all.setStyleSheet("font-size: 11px; padding: 4px 8px;")
        btn_none = QPushButton("Hapus Pilihan")
        btn_none.setStyleSheet("font-size: 11px; padding: 4px 8px;")
        search_row.addWidget(btn_all)
        search_row.addWidget(btn_none)
        chk_layout.addLayout(search_row)

        self.list_attr_values = QListWidget()
        self.list_attr_values.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 4px; padding: 4px;"
        )
        btn_all.clicked.connect(lambda: self._set_list_check_visible(self.list_attr_values, True))
        btn_none.clicked.connect(lambda: self._set_list_check_all(self.list_attr_values, False))
        chk_layout.addWidget(self.list_attr_values, stretch=1)
        self.attr_match_stack.addWidget(chk_page)

        # Sub-page 1: Prefix
        prefix_page = QWidget()
        prefix_layout = QVBoxLayout(prefix_page)
        prefix_layout.setContentsMargins(0, 8, 0, 0)
        prefix_layout.setSpacing(8)

        p_desc = QLabel(
            "Cocokkan nilai atribut yang diawali teks tertentu (case-sensitive), "
            "misalnya 'A_' untuk aktivitas pengajuan."
        )
        p_desc.setWordWrap(True)
        p_desc.setStyleSheet("font-size: 12px; color: #475569;")
        prefix_layout.addWidget(p_desc)

        self.edit_attr_prefix = QLineEdit()
        self.edit_attr_prefix.setPlaceholderText("Contoh: A_")
        self.edit_attr_prefix.textChanged.connect(self._update_prefix_preview)
        prefix_layout.addWidget(self.edit_attr_prefix)

        self.lbl_prefix_preview = QLabel("Masukkan awalan teks untuk melihat pratinjau kecocokan.")
        self.lbl_prefix_preview.setWordWrap(True)
        self.lbl_prefix_preview.setStyleSheet("font-size: 11.5px; color: #334155;")
        prefix_layout.addWidget(self.lbl_prefix_preview)
        prefix_layout.addStretch()
        self.attr_match_stack.addWidget(prefix_page)

        # Sub-page 2: Numeric Range
        num_page = QWidget()
        num_layout = QVBoxLayout(num_page)
        num_layout.setContentsMargins(0, 8, 0, 0)
        num_layout.setSpacing(10)

        self.lbl_num_hint = QLabel("Saring nilai numerik pada rentang inklusif [Min .. Max].")
        self.lbl_num_hint.setWordWrap(True)
        self.lbl_num_hint.setStyleSheet("font-size: 12px; color: #475569;")
        num_layout.addWidget(self.lbl_num_hint)

        num_form = QFormLayout()
        num_form.setSpacing(8)

        self.spin_attr_min = QDoubleSpinBox()
        self.spin_attr_min.setRange(-1_000_000_000.0, 1_000_000_000.0)
        self.spin_attr_min.setDecimals(2)
        self.spin_attr_min.setValue(10000.0)
        num_form.addRow("Nilai Minimum (Inklusif):", self.spin_attr_min)

        self.spin_attr_max = QDoubleSpinBox()
        self.spin_attr_max.setRange(-1_000_000_000.0, 1_000_000_000.0)
        self.spin_attr_max.setDecimals(2)
        self.spin_attr_max.setValue(20000.0)
        num_form.addRow("Nilai Maksimum (Inklusif):", self.spin_attr_max)

        self.chk_attr_no_min = QCheckBox("Tanpa Batas Minimum (<= Maksimum)")
        self.chk_attr_no_min.toggled.connect(
            lambda checked: self.spin_attr_min.setEnabled(not checked)
        )
        num_form.addRow("", self.chk_attr_no_min)

        self.chk_attr_no_max = QCheckBox("Tanpa Batas Maksimum (>= Minimum)")
        self.chk_attr_no_max.toggled.connect(
            lambda checked: self.spin_attr_max.setEnabled(not checked)
        )
        num_form.addRow("", self.chk_attr_no_max)

        num_layout.addLayout(num_form)
        num_layout.addStretch()
        self.attr_match_stack.addWidget(num_page)

        layout.addWidget(self.attr_match_stack, stretch=1)

        self._on_attribute_changed()
        return widget

    def _on_attr_match_mode_changed(self, index: int) -> None:
        self.attr_match_stack.setCurrentIndex(index)
        if index == 1:
            self._update_prefix_preview()

    def _on_attribute_changed(self) -> None:
        self._populate_attribute_values()
        self._update_numeric_hint_for_attr()
        self._update_prefix_preview()

    def _populate_attribute_values(self) -> None:
        self.list_attr_values.clear()
        col = self.combo_attr_name.currentData()
        if col not in self._dataset.raw_df.columns:
            return

        counts = self._dataset.raw_df[col].dropna().value_counts()
        max_items = 1500
        for idx, (val, count) in enumerate(counts.items()):
            if idx >= max_items:
                break
            str_val = str(val).strip()
            item = QListWidgetItem(f"{str_val}  ({count:,} events)")
            item.setData(Qt.ItemDataRole.UserRole, str_val)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list_attr_values.addItem(item)

        self._filter_attr_checklist(self.edit_attr_search.text())

    def _filter_attr_checklist(self, text: str) -> None:
        query = text.strip().lower()
        for idx in range(self.list_attr_values.count()):
            item = self.list_attr_values.item(idx)
            val = str(item.data(Qt.ItemDataRole.UserRole) or "").lower()
            item.setHidden(bool(query) and query not in val)

    def _update_prefix_preview(self) -> None:
        col = self.combo_attr_name.currentData()
        prefix = self.edit_attr_prefix.text().strip()
        if not prefix or col not in self._dataset.raw_df.columns:
            self.lbl_prefix_preview.setText(
                "Masukkan awalan teks untuk melihat pratinjau kecocokan."
            )
            return
        series = self._dataset.raw_df[col].dropna().astype(str).str.strip()
        matched = series[series.str.startswith(prefix)]
        uniq_vals = sorted(matched.unique())
        preview_list = ", ".join(uniq_vals[:6])
        if len(uniq_vals) > 6:
            preview_list += f" (+{len(uniq_vals) - 6} lainnya)"
        self.lbl_prefix_preview.setText(
            f"Cocok: {len(matched):,} events pada {len(uniq_vals):,} nilai unik"
            + (f" ({preview_list})" if uniq_vals else "")
        )

    def _update_numeric_hint_for_attr(self) -> None:
        col = self.combo_attr_name.currentData()
        if col not in self._dataset.raw_df.columns:
            return
        num_vals = pd.to_numeric(self._dataset.raw_df[col], errors="coerce").dropna()
        if num_vals.empty:
            self.lbl_num_hint.setText(
                f"Atribut '{col}' tidak memiliki nilai numerik."
            )
            return
        lo = float(num_vals.min())
        hi = float(num_vals.max())
        self.lbl_num_hint.setText(
            f"Atribut '{col}' memiliki {len(num_vals):,} nilai numerik "
            f"(Rentang: {lo:g} s/d {hi:g})."
        )
        # Auto-suggest numeric range mode for high-cardinality numeric attributes like AMOUNT_REQ
        if len(num_vals) == self._dataset.raw_df[col].dropna().shape[0] and num_vals.nunique() > 50:
            self.combo_attr_match_mode.setCurrentIndex(2)

    # --------------------------------------------------------------------------
    # Form 2: Endpoints Filter
    # --------------------------------------------------------------------------
    def _create_endpoints_form(self) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        col_start = QVBoxLayout()
        lbl_start = QLabel("Aktivitas Awal (Start Activity):")
        lbl_start.setStyleSheet("font-weight: bold; color: #1E293B;")
        col_start.addWidget(lbl_start)

        self.list_start_acts = QListWidget()
        self.list_start_acts.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 4px;"
        )
        col_start.addWidget(self.list_start_acts, stretch=1)
        layout.addLayout(col_start)

        col_end = QVBoxLayout()
        lbl_end = QLabel("Aktivitas Akhir (End Activity):")
        lbl_end.setStyleSheet("font-weight: bold; color: #1E293B;")
        col_end.addWidget(lbl_end)

        self.list_end_acts = QListWidget()
        self.list_end_acts.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 4px;"
        )
        col_end.addWidget(self.list_end_acts, stretch=1)
        layout.addLayout(col_end)

        if "first_activity" in self._dataset.case_summary_df.columns:
            start_counts = self._dataset.case_summary_df["first_activity"].value_counts()
            for act, cnt in start_counts.items():
                item = QListWidgetItem(f"{act} ({cnt:,})")
                item.setData(Qt.ItemDataRole.UserRole, str(act))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.list_start_acts.addItem(item)

        if "last_activity" in self._dataset.case_summary_df.columns:
            end_counts = self._dataset.case_summary_df["last_activity"].value_counts()
            for act, cnt in end_counts.items():
                item = QListWidgetItem(f"{act} ({cnt:,})")
                item.setData(Qt.ItemDataRole.UserRole, str(act))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.list_end_acts.addItem(item)

        return widget

    # --------------------------------------------------------------------------
    # Form 3: Performance Filter
    # --------------------------------------------------------------------------
    def _create_performance_form(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        desc = QLabel(
            "Saring kasus berdasarkan total waktu siklus (cycle time) dalam satuan hari.\n"
            f"Rentang dataset saat ini: 0.00 s/d "
            f"{self._dataset.overview.mean_cycle_time_days * 3:.2f}+ hari "
            f"(Rata-rata: {self._dataset.overview.mean_cycle_time_days:.2f} hari)."
        )
        desc.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(desc)

        form = QFormLayout()
        form.setSpacing(10)

        self.spin_min_days = QDoubleSpinBox()
        self.spin_min_days.setRange(0.0, 99999.0)
        self.spin_min_days.setDecimals(2)
        self.spin_min_days.setValue(0.0)
        self.spin_min_days.setSuffix(" hari")
        form.addRow("Durasi Minimum:", self.spin_min_days)

        self.spin_max_days = QDoubleSpinBox()
        self.spin_max_days.setRange(0.0, 99999.0)
        self.spin_max_days.setDecimals(2)
        self.spin_max_days.setValue(30.0)
        self.spin_max_days.setSuffix(" hari")
        form.addRow("Durasi Maksimum:", self.spin_max_days)

        self.chk_no_max = QCheckBox("Tanpa Batas Maksimum (>= Durasi Minimum)")
        self.chk_no_max.toggled.connect(
            lambda checked: self.spin_max_days.setEnabled(not checked)
        )
        form.addRow("", self.chk_no_max)

        layout.addLayout(form)
        layout.addStretch()
        return widget

    # --------------------------------------------------------------------------
    # Form 4: Follower Filter
    # --------------------------------------------------------------------------
    def _create_follower_form(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        desc = QLabel(
            "Saring kasus berdasarkan keberadaan pasangan urutan sekuensial dua aktivitas."
        )
        desc.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(desc)

        form = QFormLayout()
        form.setSpacing(10)

        self.combo_source_act = QComboBox()
        self.combo_target_act = QComboBox()

        acts = sorted(self._dataset.raw_df["concept:name"].dropna().unique())
        for a in acts:
            self.combo_source_act.addItem(str(a))
            self.combo_target_act.addItem(str(a))

        if len(acts) > 1:
            self.combo_target_act.setCurrentIndex(1)

        form.addRow("Aktivitas Sumber (Awal):", self.combo_source_act)

        self.combo_rel_type = QComboBox()
        self.combo_rel_type.addItem(
            "Eventually Follows (kemudian diikuti di mana saja dalam trace)",
            FollowerType.EVENTUALLY_FOLLOWS,
        )
        self.combo_rel_type.addItem(
            "Directly Follows (langsung diikuti persis pada event berikutnya)",
            FollowerType.DIRECTLY_FOLLOWS,
        )
        form.addRow("Hubungan Relasi:", self.combo_rel_type)

        form.addRow("Aktivitas Target (Pengikut):", self.combo_target_act)

        layout.addLayout(form)
        layout.addStretch()
        return widget

    # --------------------------------------------------------------------------
    # Form 5: Timeframe Filter (Original Local Timezone or UTC)
    # --------------------------------------------------------------------------
    def _create_timeframe_form(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        tz_info = self._dataset.overview.original_tz_label
        desc = QLabel(
            "Saring kasus berdasarkan jendela rentang waktu kejadian. "
            f"Zona waktu terdeteksi pada XES asli: {tz_info}."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(desc)

        form = QFormLayout()
        form.setSpacing(10)

        self.combo_tz_mode = QComboBox()
        self.combo_tz_mode.addItem(
            f"Zona Waktu Asli Event Log ({tz_info})",
            TimeframeTimezoneMode.ORIGINAL_LOCAL,
        )
        self.combo_tz_mode.addItem("UTC (+00:00)", TimeframeTimezoneMode.UTC)
        self.combo_tz_mode.currentIndexChanged.connect(self._sync_timeframe_bounds)
        form.addRow("Basis Zona Waktu:", self.combo_tz_mode)

        self.dt_start = QDateTimeEdit()
        self.dt_start.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.dt_start.setCalendarPopup(True)
        form.addRow("Waktu Mulai:", self.dt_start)

        self.dt_end = QDateTimeEdit()
        self.dt_end.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.dt_end.setCalendarPopup(True)
        form.addRow("Waktu Selesai:", self.dt_end)

        self.combo_time_mode = QComboBox()
        self.combo_time_mode.addItem(
            "Kasus Aktif dalam Periode (Active in timeframe)",
            TimeframeMode.ACTIVE_IN_TIMEFRAME,
        )
        self.combo_time_mode.addItem(
            "Kasus Dimulai dalam Periode (Started in timeframe)",
            TimeframeMode.STARTED_IN_TIMEFRAME,
        )
        self.combo_time_mode.addItem(
            "Kasus Selesai dalam Periode (Completed in timeframe)",
            TimeframeMode.COMPLETED_IN_TIMEFRAME,
        )
        form.addRow("Mode Evaluasi Waktu:", self.combo_time_mode)

        layout.addLayout(form)
        layout.addStretch()

        self._sync_timeframe_bounds()
        return widget

    def _sync_timeframe_bounds(self) -> None:
        raw_df = self._dataset.raw_df
        if raw_df.empty:
            return
        tz_data = self.combo_tz_mode.currentData()
        tz_mode = (
            TimeframeTimezoneMode(str(tz_data))
            if tz_data is not None
            else TimeframeTimezoneMode.ORIGINAL_LOCAL
        )
        min_dt = self._dataset.overview.start_time_utc
        max_dt = self._dataset.overview.end_time_utc

        if tz_mode == TimeframeTimezoneMode.ORIGINAL_LOCAL and "_orig_tz_offset_min" in raw_df:
            utc_ts = pd.to_datetime(raw_df["time:timestamp"], utc=True, errors="coerce")
            offset_td = pd.to_timedelta(
                raw_df["_orig_tz_offset_min"].fillna(0).astype("int64"), unit="m"
            )
            local_ts = (utc_ts.dt.tz_localize(None) + offset_td).dropna()
            if not local_ts.empty:
                min_dt = local_ts.min().to_pydatetime()
                max_dt = local_ts.max().to_pydatetime()

        if min_dt > max_dt:
            min_dt, max_dt = max_dt, min_dt

        self.dt_start.setDateTime(
            QDateTime(
                QDate(min_dt.year, min_dt.month, min_dt.day),
                QTime(min_dt.hour, min_dt.minute, min_dt.second),
            )
        )
        self.dt_end.setDateTime(
            QDateTime(
                QDate(max_dt.year, max_dt.month, max_dt.day),
                QTime(max_dt.hour, max_dt.minute, max_dt.second),
            )
        )

    # --------------------------------------------------------------------------
    # Form 6: Variant Filter (Top-K or Selected Variants)
    # --------------------------------------------------------------------------
    def _create_variant_form(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        variant_df, _ = compute_variant_summary(
            self._dataset.raw_df, self._dataset.case_summary_df
        )
        self._variant_df = variant_df
        total_variants = len(variant_df)

        desc = QLabel(
            f"Saring kasus berdasarkan pola urutan aktivitas (Process Variant). "
            f"Total variant unik pada log: {total_variants:,}."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(desc)

        mode_row = QHBoxLayout()
        lbl_vmode = QLabel("Metode Pemilihan:")
        lbl_vmode.setStyleSheet("font-weight: bold; color: #1E293B;")
        mode_row.addWidget(lbl_vmode)

        self.combo_variant_mode = QComboBox()
        self.combo_variant_mode.addItem(
            "Top N Process Variant (Frekuensi Tertinggi)",
            VariantMatchMode.TOP_K,
        )
        self.combo_variant_mode.addItem(
            "Pilih Process Variant Tertentu (Checklist)",
            VariantMatchMode.SELECTED_VARIANTS,
        )
        mode_row.addWidget(self.combo_variant_mode, stretch=1)
        layout.addLayout(mode_row)

        self.variant_stack = QStackedWidget()
        self.combo_variant_mode.currentIndexChanged.connect(
            lambda idx: self.variant_stack.setCurrentIndex(idx)
        )

        # Sub-page 0: Top-K
        topk_page = QWidget()
        topk_layout = QVBoxLayout(topk_page)
        topk_layout.setContentsMargins(0, 6, 0, 0)
        topk_layout.setSpacing(8)

        topk_form = QFormLayout()
        self.spin_variant_top_k = QSpinBox()
        self.spin_variant_top_k.setRange(1, max(1, total_variants))
        self.spin_variant_top_k.setValue(min(5, max(1, total_variants)))
        self.spin_variant_top_k.valueChanged.connect(self._update_variant_topk_preview)
        topk_form.addRow("Jumlah Variant Teratas (Top N):", self.spin_variant_top_k)
        topk_layout.addLayout(topk_form)

        self.lbl_variant_topk_preview = QLabel("")
        self.lbl_variant_topk_preview.setWordWrap(True)
        self.lbl_variant_topk_preview.setStyleSheet("font-size: 11.5px; color: #334155;")
        topk_layout.addWidget(self.lbl_variant_topk_preview)
        topk_layout.addStretch()
        self.variant_stack.addWidget(topk_page)

        # Sub-page 1: Checklist
        chk_vpage = QWidget()
        chk_vlayout = QVBoxLayout(chk_vpage)
        chk_vlayout.setContentsMargins(0, 4, 0, 0)
        chk_vlayout.setSpacing(6)

        self.list_variants = QListWidget()
        self.list_variants.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 4px; padding: 4px;"
        )
        for _, row in variant_df.head(500).iterrows():
            trace_str = str(row["variant_trace"])
            disp_trace = trace_str if len(trace_str) <= 90 else trace_str[:87] + "..."
            lbl = (
                f"#{int(row['variant_rank'])} ({int(row['case_count']):,} cases · "
                f"{float(row['case_pct']):.2f}%): {disp_trace}"
            )
            item = QListWidgetItem(lbl)
            item.setData(Qt.ItemDataRole.UserRole, trace_str)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list_variants.addItem(item)
        chk_vlayout.addWidget(self.list_variants, stretch=1)
        self.variant_stack.addWidget(chk_vpage)

        layout.addWidget(self.variant_stack, stretch=1)
        self._update_variant_topk_preview()
        return widget

    def _update_variant_topk_preview(self) -> None:
        if self._variant_df.empty:
            self.lbl_variant_topk_preview.setText("Tidak ada variant.")
            return
        k = self.spin_variant_top_k.value()
        sub = self._variant_df.head(k)
        cases_sum = int(sub["case_count"].sum())
        pct_sum = float(sub["case_pct"].sum())
        self.lbl_variant_topk_preview.setText(
            f"Top {k} variant mencakup {cases_sum:,} cases ({pct_sum:.2f}% dari dataset)."
        )

    # --------------------------------------------------------------------------
    # Helper Methods & Apply
    # --------------------------------------------------------------------------
    def _set_list_check_all(self, list_widget: QListWidget, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for idx in range(list_widget.count()):
            list_widget.item(idx).setCheckState(state)

    def _set_list_check_visible(self, list_widget: QListWidget, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for idx in range(list_widget.count()):
            item = list_widget.item(idx)
            if not item.isHidden():
                item.setCheckState(state)

    def _get_checked_values(self, list_widget: QListWidget) -> list[str]:
        vals: list[str] = []
        for idx in range(list_widget.count()):
            item = list_widget.item(idx)
            if item.checkState() == Qt.CheckState.Checked:
                data = item.data(Qt.ItemDataRole.UserRole)
                vals.append(str(data) if data is not None else item.text())
        return vals

    def _on_apply_clicked(self) -> None:
        mode = (
            FilterMode.KEEP_CASES
            if self.combo_mode.currentIndex() == 0
            else FilterMode.DROP_CASES
        )
        type_idx = self.stack.currentIndex()

        if type_idx == 0:  # Attribute Filter
            attr_col = str(self.combo_attr_name.currentData())
            scope = FilterScope(str(self.combo_attr_scope.currentData()))
            match_mode = AttributeMatchMode(str(self.combo_attr_match_mode.currentData()))

            if match_mode == AttributeMatchMode.PREFIX:
                prefix = self.edit_attr_prefix.text().strip()
                if not prefix:
                    QMessageBox.warning(
                        self, "Validasi Filter", "Silakan masukkan awalan teks (prefix)."
                    )
                    return
                self._created_rule = AttributeFilterRule(
                    attribute_name=attr_col,
                    mode=mode,
                    filter_scope=scope,
                    match_mode=AttributeMatchMode.PREFIX,
                    value_prefix=prefix,
                )
            elif match_mode == AttributeMatchMode.NUMERIC_RANGE:
                no_min = self.chk_attr_no_min.isChecked()
                no_max = self.chk_attr_no_max.isChecked()
                if no_min and no_max:
                    QMessageBox.warning(
                        self,
                        "Validasi Filter",
                        "Tentukan minimal salah satu batas minimum atau maksimum.",
                    )
                    return
                min_v = None if no_min else float(self.spin_attr_min.value())
                max_v = None if no_max else float(self.spin_attr_max.value())
                if min_v is not None and max_v is not None and min_v > max_v:
                    QMessageBox.warning(
                        self,
                        "Validasi Filter",
                        "Nilai minimum tidak boleh lebih besar dari nilai maksimum.",
                    )
                    return
                self._created_rule = AttributeFilterRule(
                    attribute_name=attr_col,
                    mode=mode,
                    filter_scope=scope,
                    match_mode=AttributeMatchMode.NUMERIC_RANGE,
                    min_value=min_v,
                    max_value=max_v,
                )
            else:
                vals = self._get_checked_values(self.list_attr_values)
                if not vals:
                    QMessageBox.warning(
                        self, "Validasi Filter", "Silakan pilih minimal satu nilai atribut."
                    )
                    return
                self._created_rule = AttributeFilterRule(
                    attribute_name=attr_col,
                    selected_values=vals,
                    mode=mode,
                    filter_scope=scope,
                    match_mode=AttributeMatchMode.EXACT_VALUES,
                )

        elif type_idx == 1:  # Endpoints Filter
            starts = self._get_checked_values(self.list_start_acts)
            ends = self._get_checked_values(self.list_end_acts)
            if not starts and not ends:
                QMessageBox.warning(
                    self,
                    "Validasi Filter",
                    "Silakan pilih minimal satu aktivitas awal atau aktivitas akhir.",
                )
                return
            self._created_rule = EndpointsFilterRule(
                start_activities=starts,
                end_activities=ends,
                mode=mode,
            )

        elif type_idx == 2:  # Performance Filter
            min_days = self.spin_min_days.value()
            max_days = float("inf") if self.chk_no_max.isChecked() else self.spin_max_days.value()
            if not self.chk_no_max.isChecked() and min_days > max_days:
                QMessageBox.warning(
                    self,
                    "Validasi Filter",
                    "Durasi minimum tidak boleh lebih besar dari durasi maksimum.",
                )
                return
            self._created_rule = PerformanceFilterRule(
                min_days=min_days,
                max_days=max_days,
                mode=mode,
            )

        elif type_idx == 3:  # Follower Filter
            src = self.combo_source_act.currentText()
            tgt = self.combo_target_act.currentText()
            rel_type = FollowerType(str(self.combo_rel_type.currentData()))
            self._created_rule = FollowerFilterRule(
                source_activity=src,
                target_activity=tgt,
                follower_type=rel_type,
                mode=mode,
            )

        elif type_idx == 4:  # Timeframe Filter
            st_q = self.dt_start.dateTime()
            et_q = self.dt_end.dateTime()
            st = datetime(
                st_q.date().year(),
                st_q.date().month(),
                st_q.date().day(),
                st_q.time().hour(),
                st_q.time().minute(),
                st_q.time().second(),
                tzinfo=UTC,
            )
            et = datetime(
                et_q.date().year(),
                et_q.date().month(),
                et_q.date().day(),
                et_q.time().hour(),
                et_q.time().minute(),
                et_q.time().second(),
                999999,
                tzinfo=UTC,
            )
            if st > et:
                QMessageBox.warning(
                    self,
                    "Validasi Filter",
                    "Waktu mulai tidak boleh lebih besar dari waktu selesai.",
                )
                return
            time_mode = TimeframeMode(str(self.combo_time_mode.currentData()))
            tz_mode = TimeframeTimezoneMode(str(self.combo_tz_mode.currentData()))
            self._created_rule = TimeframeFilterRule(
                start_time_utc=st,
                end_time_utc=et,
                timeframe_mode=time_mode,
                mode=mode,
                timezone_mode=tz_mode,
            )

        elif type_idx == 5:  # Variant Filter
            v_mode = VariantMatchMode(str(self.combo_variant_mode.currentData()))
            if v_mode == VariantMatchMode.TOP_K:
                self._created_rule = VariantFilterRule(
                    top_k=int(self.spin_variant_top_k.value()),
                    variant_match_mode=VariantMatchMode.TOP_K,
                    mode=mode,
                )
            else:
                sel_vars = self._get_checked_values(self.list_variants)
                if not sel_vars:
                    QMessageBox.warning(
                        self, "Validasi Filter", "Silakan pilih minimal satu process variant."
                    )
                    return
                self._created_rule = VariantFilterRule(
                    selected_variants=sel_vars,
                    variant_match_mode=VariantMatchMode.SELECTED_VARIANTS,
                    mode=mode,
                )

        self.accept()
