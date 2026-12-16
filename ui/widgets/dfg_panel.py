"""Interactive Disco-style Directly-Follows Graph (DFG) panel for OverviewPage."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.dfg import build_dfg_model
from core.dfg_renderer import render_dfg_from_model
from core.models import (
    DfgLayoutDirection,
    DfgMetricMode,
    DfgModel,
    DfgRenderResult,
    LoadedDataset,
)
from ui.widgets.svg_graph_viewer import InteractiveSvgViewer

_DEFAULT_DFG_PLACEHOLDER = (
    "Belum ada Directly-Follows Graph (DFG).\n"
    "Klik 'Import XES' untuk membuat dan menampilkan Process Map secara otomatis."
)
_DEFAULT_DFG_LEGEND = (
    "Petunjuk: Drag untuk menggeser, Scroll/+ /− untuk zoom. "
    "▶ = Awal Kasus | ■ = Akhir Kasus | Garis putus-putus = Start/End | "
    "Ketebalan & warna = Frekuensi / Durasi."
)


class DfgPanelWidget(QWidget):
    """Fluxicon Disco-inspired Process Map (DFG) canvas + detail sliders & metric controls."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model: DfgModel | None = None
        self._last_render: DfgRenderResult | None = None
        self._is_updating_controls: bool = False

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(70)
        self._debounce_timer.timeout.connect(self._render_current_view)

        self._init_ui()
        self.clear()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setStyleSheet("QSplitter::handle { background-color: #CBD5E1; width: 3px; }")

        # Left/Main Interactive DFG Canvas
        self.viewer = InteractiveSvgViewer(
            title="Process Map (DFG · Disco)",
            empty_message=_DEFAULT_DFG_PLACEHOLDER,
            legend_text=_DEFAULT_DFG_LEGEND,
            export_noun="DFG (Process Map)",
            default_base_name="dfg_process_map",
            parent=self,
        )
        splitter.addWidget(self.viewer)

        # Right Disco-style Controls Panel
        ctrl_scroll = QScrollArea()
        ctrl_scroll.setWidgetResizable(True)
        ctrl_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ctrl_scroll.setMinimumWidth(265)
        ctrl_scroll.setMaximumWidth(320)
        ctrl_scroll.setStyleSheet(
            "QScrollArea { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 6px; }"
        )

        ctrl_container = QWidget()
        ctrl_container.setStyleSheet("background-color: #FFFFFF;")
        ctrl_layout = QVBoxLayout(ctrl_container)
        ctrl_layout.setContentsMargins(12, 12, 12, 12)
        ctrl_layout.setSpacing(12)

        # 1. Metric Mode Section
        lbl_metric_hdr = QLabel("Metrik Peta (Disco)")
        lbl_metric_hdr.setStyleSheet("font-size: 12.5px; font-weight: bold; color: #0F172A;")
        ctrl_layout.addWidget(lbl_metric_hdr)

        self.metric_group = QButtonGroup(self)
        self.radio_abs_freq = QRadioButton("Frekuensi Absolut (Events)")
        self.radio_case_freq = QRadioButton("Frekuensi Kasus (Cases)")
        self.radio_perf_mean = QRadioButton("Performa · Rata-rata Durasi")
        self.radio_perf_median = QRadioButton("Performa · Median Durasi")

        self._metric_radios: list[tuple[QRadioButton, DfgMetricMode]] = [
            (self.radio_abs_freq, DfgMetricMode.ABSOLUTE_FREQUENCY),
            (self.radio_case_freq, DfgMetricMode.CASE_FREQUENCY),
            (self.radio_perf_mean, DfgMetricMode.PERFORMANCE_MEAN),
            (self.radio_perf_median, DfgMetricMode.PERFORMANCE_MEDIAN),
        ]
        radio_style = (
            "QRadioButton { font-size: 12px; color: #1E293B; spacing: 6px; } "
            "QRadioButton:disabled { color: #94A3B8; }"
        )
        for idx, (radio, _mode) in enumerate(self._metric_radios):
            radio.setStyleSheet(radio_style)
            self.metric_group.addButton(radio, idx)
            ctrl_layout.addWidget(radio)
        self.radio_abs_freq.setChecked(True)
        self.metric_group.idToggled.connect(self._on_metric_toggled)

        ctrl_layout.addWidget(self._make_divider())

        # 2. Activities & Paths Sliders (Disco Detail Controls)
        lbl_detail_hdr = QLabel("Tingkat Detail (Sliders)")
        lbl_detail_hdr.setStyleSheet("font-size: 12.5px; font-weight: bold; color: #0F172A;")
        ctrl_layout.addWidget(lbl_detail_hdr)

        # Activities Slider
        act_hdr = QHBoxLayout()
        lbl_act = QLabel("Activities")
        lbl_act.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        act_hdr.addWidget(lbl_act)
        act_hdr.addStretch()
        self.lbl_activities_pct = QLabel("100%")
        self.lbl_activities_pct.setStyleSheet(
            "font-size: 11.5px; font-weight: bold; color: #1D4ED8; "
            "background-color: #EFF6FF; padding: 1px 7px; border-radius: 4px;"
        )
        act_hdr.addWidget(self.lbl_activities_pct)
        ctrl_layout.addLayout(act_hdr)

        self.slider_activities = QSlider(Qt.Orientation.Horizontal)
        self.slider_activities.setRange(0, 100)
        self.slider_activities.setValue(100)
        self.slider_activities.setTickInterval(25)
        self.slider_activities.valueChanged.connect(self._on_slider_value_changed)
        self.slider_activities.sliderReleased.connect(self._on_slider_released)
        ctrl_layout.addWidget(self.slider_activities)

        self.lbl_activities_count = QLabel("Menampilkan 0 / 0 aktivitas")
        self.lbl_activities_count.setStyleSheet("font-size: 11px; color: #64748B;")
        ctrl_layout.addWidget(self.lbl_activities_count)

        # Paths Slider
        path_hdr = QHBoxLayout()
        lbl_path = QLabel("Paths")
        lbl_path.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        path_hdr.addWidget(lbl_path)
        path_hdr.addStretch()
        self.lbl_paths_pct = QLabel("0%")
        self.lbl_paths_pct.setStyleSheet(
            "font-size: 11.5px; font-weight: bold; color: #1D4ED8; "
            "background-color: #EFF6FF; padding: 1px 7px; border-radius: 4px;"
        )
        path_hdr.addWidget(self.lbl_paths_pct)
        ctrl_layout.addLayout(path_hdr)

        self.slider_paths = QSlider(Qt.Orientation.Horizontal)
        self.slider_paths.setRange(0, 100)
        self.slider_paths.setValue(0)
        self.slider_paths.setTickInterval(25)
        self.slider_paths.valueChanged.connect(self._on_slider_value_changed)
        self.slider_paths.sliderReleased.connect(self._on_slider_released)
        ctrl_layout.addWidget(self.slider_paths)

        self.lbl_paths_count = QLabel("Menampilkan 0 / 0 jalur")
        self.lbl_paths_count.setStyleSheet("font-size: 11px; color: #64748B;")
        ctrl_layout.addWidget(self.lbl_paths_count)

        # Presets row
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_style = (
            "QPushButton { background-color: #F8FAFC; color: #0F172A; "
            "border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px 6px; "
            "font-size: 11px; font-weight: 600; } "
            "QPushButton:hover { background-color: #E2E8F0; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        self.btn_preset_main = QPushButton("Utama (0%)")
        self.btn_preset_main.setToolTip("Tampilan default ala Disco: 100% aktivitas, jalur utama")
        self.btn_preset_main.setStyleSheet(preset_style)
        self.btn_preset_main.clicked.connect(lambda: self._apply_preset(100, 0))
        preset_row.addWidget(self.btn_preset_main)

        self.btn_preset_mid = QPushButton("Detail (30%)")
        self.btn_preset_mid.setToolTip("100% aktivitas, 30% jalur terbanyak")
        self.btn_preset_mid.setStyleSheet(preset_style)
        self.btn_preset_mid.clicked.connect(lambda: self._apply_preset(100, 30))
        preset_row.addWidget(self.btn_preset_mid)

        self.btn_preset_all = QPushButton("Semua (100%)")
        self.btn_preset_all.setToolTip("Tampilkan seluruh aktivitas dan seluruh jalur")
        self.btn_preset_all.setStyleSheet(preset_style)
        self.btn_preset_all.clicked.connect(lambda: self._apply_preset(100, 100))
        preset_row.addWidget(self.btn_preset_all)
        ctrl_layout.addLayout(preset_row)

        ctrl_layout.addWidget(self._make_divider())

        # 3. Orientation toggle
        lbl_dir_hdr = QLabel("Arah Peta")
        lbl_dir_hdr.setStyleSheet("font-size: 12.5px; font-weight: bold; color: #0F172A;")
        ctrl_layout.addWidget(lbl_dir_hdr)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        dir_btn_style = (
            "QPushButton { background-color: #F8FAFC; color: #334155; "
            "border: 1px solid #CBD5E1; border-radius: 4px; padding: 5px 8px; "
            "font-size: 11.5px; font-weight: 600; } "
            "QPushButton:checked { background-color: #EFF6FF; color: #1D4ED8; "
            "border-color: #2563EB; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        self.dir_group = QButtonGroup(self)
        self.btn_dir_tb = QPushButton("Atas → Bawah")
        self.btn_dir_tb.setCheckable(True)
        self.btn_dir_tb.setChecked(True)
        self.btn_dir_tb.setStyleSheet(dir_btn_style)

        self.btn_dir_lr = QPushButton("Kiri → Kanan")
        self.btn_dir_lr.setCheckable(True)
        self.btn_dir_lr.setStyleSheet(dir_btn_style)

        self.dir_group.addButton(self.btn_dir_tb, 0)
        self.dir_group.addButton(self.btn_dir_lr, 1)
        self.dir_group.idToggled.connect(self._on_direction_toggled)

        dir_row.addWidget(self.btn_dir_tb)
        dir_row.addWidget(self.btn_dir_lr)
        ctrl_layout.addLayout(dir_row)

        ctrl_layout.addWidget(self._make_divider())

        # 4. Summary / Legend box
        self.summary_box = QFrame()
        self.summary_box.setStyleSheet(
            "QFrame { background-color: #F8FAFC; border: 1px solid #E2E8F0; "
            "border-radius: 6px; }"
        )
        sum_layout = QVBoxLayout(self.summary_box)
        sum_layout.setContentsMargins(10, 8, 10, 8)
        sum_layout.setSpacing(4)

        sum_title = QLabel("Ringkasan DFG")
        sum_title.setStyleSheet(
            "font-size: 11.5px; font-weight: bold; color: #0F172A; border: none;"
        )
        sum_layout.addWidget(sum_title)

        self.lbl_dfg_summary = QLabel("Belum ada data DFG.")
        self.lbl_dfg_summary.setWordWrap(True)
        self.lbl_dfg_summary.setStyleSheet("font-size: 11px; color: #475569; border: none;")
        sum_layout.addWidget(self.lbl_dfg_summary)

        ctrl_layout.addWidget(self.summary_box)
        ctrl_layout.addStretch()

        ctrl_scroll.setWidget(ctrl_container)
        splitter.addWidget(ctrl_scroll)
        splitter.setSizes([860, 280])

        layout.addWidget(splitter, stretch=1)

    @staticmethod
    def _make_divider() -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("background-color: #E2E8F0; max-height: 1px; border: none;")
        return line

    def _set_controls_enabled(self, enabled: bool) -> None:
        for radio, _ in self._metric_radios:
            radio.setEnabled(enabled)
        self.slider_activities.setEnabled(enabled)
        self.slider_paths.setEnabled(enabled)
        self.btn_preset_main.setEnabled(enabled)
        self.btn_preset_mid.setEnabled(enabled)
        self.btn_preset_all.setEnabled(enabled)
        self.btn_dir_tb.setEnabled(enabled)
        self.btn_dir_lr.setEnabled(enabled)

    def current_metric_mode(self) -> DfgMetricMode:
        """Return currently selected DFG metric mode."""
        checked_id = self.metric_group.checkedId()
        if 0 <= checked_id < len(self._metric_radios):
            return self._metric_radios[checked_id][1]
        return DfgMetricMode.ABSOLUTE_FREQUENCY

    def current_direction(self) -> DfgLayoutDirection:
        """Return currently selected DFG layout direction."""
        if self.btn_dir_lr.isChecked():
            return DfgLayoutDirection.LEFT_RIGHT
        return DfgLayoutDirection.TOP_BOTTOM

    def set_dataset(self, dataset: LoadedDataset | None) -> None:
        """Populate and immediately render DFG for the loaded dataset."""
        self._debounce_timer.stop()
        if dataset is None or dataset.raw_df.empty:
            self.clear(
                "Dataset kosong; tidak ada aktivitas untuk membentuk Directly-Follows Graph."
            )
            return

        model = dataset.dfg_model if dataset.dfg_model is not None else build_dfg_model(dataset)
        self._model = model

        self._is_updating_controls = True
        try:
            self.radio_abs_freq.setChecked(True)
            self.slider_activities.setValue(100)
            self.slider_paths.setValue(0)
            self.btn_dir_tb.setChecked(True)
            self.lbl_activities_pct.setText("100%")
            self.lbl_paths_pct.setText("0%")
        finally:
            self._is_updating_controls = False

        self._set_controls_enabled(True)

        pre_render = dataset.initial_dfg_render
        if (
            pre_render is not None
            and pre_render.view.activities_pct == 100
            and pre_render.view.paths_pct == 0
            and pre_render.view.metric_mode == DfgMetricMode.ABSOLUTE_FREQUENCY
            and pre_render.view.rankdir == DfgLayoutDirection.TOP_BOTTOM
        ):
            self._apply_render_result(pre_render)
        else:
            self._render_current_view()

    def clear(self, message: str = _DEFAULT_DFG_PLACEHOLDER) -> None:
        """Reset DFG panel and clear graphic."""
        self._debounce_timer.stop()
        self._model = None
        self._last_render = None
        self._is_updating_controls = True
        try:
            self.radio_abs_freq.setChecked(True)
            self.slider_activities.setValue(100)
            self.slider_paths.setValue(0)
            self.btn_dir_tb.setChecked(True)
            self.lbl_activities_pct.setText("100%")
            self.lbl_paths_pct.setText("0%")
            self.lbl_activities_count.setText("Menampilkan 0 / 0 aktivitas")
            self.lbl_paths_count.setText("Menampilkan 0 / 0 jalur")
            self.lbl_dfg_summary.setText("Belum ada data DFG.")
        finally:
            self._is_updating_controls = False

        self._set_controls_enabled(False)
        self.viewer.clear(message)

    def _on_metric_toggled(self, _btn_id: int, checked: bool) -> None:
        if checked and not self._is_updating_controls and self._model is not None:
            self._render_current_view()

    def _on_direction_toggled(self, _btn_id: int, checked: bool) -> None:
        if checked and not self._is_updating_controls and self._model is not None:
            self._render_current_view()

    def _on_slider_value_changed(self, _value: int) -> None:
        act_val = self.slider_activities.value()
        path_val = self.slider_paths.value()
        self.lbl_activities_pct.setText(f"{act_val}%")
        self.lbl_paths_pct.setText(f"{path_val}%")

        if self._is_updating_controls or self._model is None:
            return

        if self.slider_activities.isSliderDown() or self.slider_paths.isSliderDown():
            self._debounce_timer.start()
        else:
            self._debounce_timer.stop()
            self._render_current_view()

    def _on_slider_released(self) -> None:
        if self._is_updating_controls or self._model is None:
            return
        self._debounce_timer.stop()
        self._render_current_view()

    def _apply_preset(self, activities_pct: int, paths_pct: int) -> None:
        if self._model is None:
            return
        self._debounce_timer.stop()
        self._is_updating_controls = True
        try:
            self.slider_activities.setValue(activities_pct)
            self.slider_paths.setValue(paths_pct)
            self.lbl_activities_pct.setText(f"{activities_pct}%")
            self.lbl_paths_pct.setText(f"{paths_pct}%")
        finally:
            self._is_updating_controls = False
        self._render_current_view()

    def _render_current_view(self) -> None:
        if self._model is None:
            return

        mode = self.current_metric_mode()
        rankdir = self.current_direction()
        act_pct = self.slider_activities.value()
        path_pct = self.slider_paths.value()

        try:
            result = render_dfg_from_model(
                model=self._model,
                activities_pct=act_pct,
                paths_pct=path_pct,
                metric_mode=mode,
                rankdir=rankdir,
                include_png=False,
            )
        except Exception as exc:  # noqa: BLE001
            self.viewer.clear(f"Gagal merender DFG:\n{exc}")
            return

        self._apply_render_result(result)

    def _apply_render_result(self, result: DfgRenderResult) -> None:
        self._last_render = result
        view = result.view
        vis_acts = len(view.visible_activities)
        tot_acts = view.total_activities_count
        vis_edges = len(view.visible_edges)
        tot_edges = view.total_edges_count

        self.lbl_activities_count.setText(
            f"Menampilkan {vis_acts:,} / {tot_acts:,} aktivitas"
        )
        self.lbl_paths_count.setText(
            f"Menampilkan {vis_edges:,} / {tot_edges:,} jalur"
        )

        sa_cnt = len(view.visible_start_activities)
        ea_cnt = len(view.visible_end_activities)
        hint = (
            "Merah & tebal = bottleneck durasi terlama."
            if view.metric_mode
            in (DfgMetricMode.PERFORMANCE_MEAN, DfgMetricMode.PERFORMANCE_MEDIAN)
            else "Biru gelap & tebal = frekuensi tertinggi."
        )
        self.lbl_dfg_summary.setText(
            f"Start activities: {sa_cnt} | End activities: {ea_cnt}\n"
            f"Aktivitas tampil: {vis_acts} | Jalur tampil: {vis_edges}\n"
            f"{hint}"
        )

        stem = Path(self._model.dataset_filename).stem if self._model else "dataset"
        slug = f"{stem}_dfg_{view.metric_mode.value}"
        self.viewer.set_graphic(
            svg_bytes=result.svg_bytes,
            png_bytes=result.png_bytes,
            renderer_backend=result.renderer_backend,
            render_error=result.render_error,
            default_base_name=slug,
        )

    def current_render_result(self) -> DfgRenderResult | None:
        """Return latest DfgRenderResult displayed by this panel."""
        return self._last_render

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._debounce_timer.stop()
        super().closeEvent(event)
