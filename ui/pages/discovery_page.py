"""F09–F12: Process Discovery (Alpha & Inductive Miner), Petri net view, Soundness & Quality."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.exporter import export_discovery_report_json
from core.models import (
    DiscoveryAlgorithm,
    DiscoveryConfig,
    DiscoveryResult,
    LoadedDataset,
    MetricResult,
    ModelEvaluationResult,
    SoundnessResult,
    SoundnessStatus,
)
from ui.widgets.petri_net_viewer import PetriNetViewerWidget


class DiscoveryPage(QWidget):
    """Stage 2 page for running discovery, viewing Petri nets, and evaluating quality."""

    request_run_discovery = Signal(object)  # DiscoveryConfig
    request_run_evaluation = Signal(object, int)  # (DiscoveryResult, soundness_timeout_sec)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dataset: LoadedDataset | None = None
        self._current_discovery: DiscoveryResult | None = None
        self._current_evaluation: ModelEvaluationResult | None = None
        self._is_busy: bool = False

        self._init_ui()
        self._sync_controls()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        # Header
        title_lbl = QLabel("Process Discovery & Evaluasi Kualitas Model")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 600; color: #0F172A;")
        main_layout.addWidget(title_lbl)

        desc_lbl = QLabel(
            "Bangun model Petri net dari event log aktif dengan Alpha atau Inductive Miner, "
            "lalu periksa soundness dan kualitas model."
        )
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("font-size: 13px; color: #475569;")
        main_layout.addWidget(desc_lbl)

        # Controls Card
        ctrl_card = QFrame()
        ctrl_card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 8px; }"
        )
        ctrl_layout = QVBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(14, 12, 14, 12)
        ctrl_layout.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(12)

        lbl_algo = QLabel("Algoritma:")
        lbl_algo.setStyleSheet("font-weight: bold; color: #1E293B; border: none;")
        row1.addWidget(lbl_algo)

        self.combo_algorithm = QComboBox()
        self.combo_algorithm.addItem("Alpha Miner (Default)", DiscoveryAlgorithm.ALPHA_MINER)
        self.combo_algorithm.addItem(
            "Inductive Miner (Baseline noise=0.0)", DiscoveryAlgorithm.INDUCTIVE_MINER
        )
        self.combo_algorithm.setMinimumWidth(235)
        self.combo_algorithm.currentIndexChanged.connect(self._on_algorithm_changed)
        row1.addWidget(self.combo_algorithm)

        self.lbl_noise = QLabel("Noise Threshold:")
        self.lbl_noise.setStyleSheet("font-weight: bold; color: #1E293B; border: none;")
        row1.addWidget(self.lbl_noise)

        self.spin_noise = QDoubleSpinBox()
        self.spin_noise.setRange(0.0, 1.0)
        self.spin_noise.setSingleStep(0.05)
        self.spin_noise.setDecimals(2)
        self.spin_noise.setValue(0.0)
        self.spin_noise.setToolTip(
            "Parameter Inductive Miner (0.00 = tanpa filtering noise, "
            "sesuai baseline Exercise 11.10)."
        )
        row1.addWidget(self.spin_noise)

        lbl_timeout = QLabel("Timeout Soundness:")
        lbl_timeout.setStyleSheet("font-weight: bold; color: #1E293B; border: none;")
        row1.addWidget(lbl_timeout)

        self.spin_soundness_timeout = QSpinBox()
        self.spin_soundness_timeout.setRange(5, 300)
        self.spin_soundness_timeout.setValue(20)
        self.spin_soundness_timeout.setSuffix(" dtk")
        self.spin_soundness_timeout.setToolTip(
            "Batas waktu pemeriksaan pm4py.check_soundness() agar aplikasi "
            "tidak hang pada model kompleks."
        )
        row1.addWidget(self.spin_soundness_timeout)

        row1.addStretch()
        ctrl_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)

        self.chk_subset = QCheckBox("Gunakan Subset Case (Deterministik)")
        self.chk_subset.setToolTip(
            "Utamakan Full Event Log. Aktifkan hanya jika eksperimen penuh terkendala; "
            "subset berbasis case bersifat deterministik dan identik untuk kedua algoritma."
        )
        self.chk_subset.toggled.connect(self._on_subset_toggled)
        row2.addWidget(self.chk_subset)

        self.spin_subset_cases = QSpinBox()
        self.spin_subset_cases.setRange(5, 100000)
        self.spin_subset_cases.setValue(100)
        self.spin_subset_cases.setSuffix(" cases")
        self.spin_subset_cases.setEnabled(False)
        row2.addWidget(self.spin_subset_cases)

        row2.addStretch()

        self.btn_run_discovery = QPushButton("Run Discovery")
        self.btn_run_discovery.setStyleSheet(
            "QPushButton { background-color: #2563EB; color: #FFFFFF; font-weight: bold; "
            "padding: 7px 16px; border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #1D4ED8; } "
            "QPushButton:disabled { background-color: #E2E8F0; color: #94A3B8; }"
        )
        self.btn_run_discovery.clicked.connect(self._on_run_discovery_clicked)
        row2.addWidget(self.btn_run_discovery)

        self.btn_evaluate = QPushButton("Evaluate Soundness && Quality")
        self.btn_evaluate.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #0F172A; font-weight: 600; "
            "border: 1px solid #CBD5E1; padding: 7px 16px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #F1F5F9; border-color: #94A3B8; } "
            "QPushButton:disabled { background-color: #F8FAFC; color: #94A3B8; "
            "border-color: #E2E8F0; }"
        )
        self.btn_evaluate.clicked.connect(self._on_evaluate_clicked)
        row2.addWidget(self.btn_evaluate)

        self.btn_export_report = QPushButton("Export Report JSON")
        self.btn_export_report.setStyleSheet(
            "QPushButton { background-color: #F8FAFC; color: #0F172A; font-weight: 600; "
            "border: 1px solid #CBD5E1; padding: 7px 12px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #F1F5F9; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        self.btn_export_report.clicked.connect(self._on_export_report_clicked)
        row2.addWidget(self.btn_export_report)

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.setStyleSheet(
            "QPushButton { background-color: #F8FAFC; color: #475569; "
            "border: 1px solid #CBD5E1; padding: 7px 12px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #F1F5F9; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        self.btn_clear.clicked.connect(self.clear_results)
        row2.addWidget(self.btn_clear)

        ctrl_layout.addLayout(row2)

        self.lbl_subset_warning = QLabel(
            "Mode Subset Aktif: Pastikan jumlah case identik saat membandingkan "
            "Alpha Miner dan Inductive Miner."
        )
        self.lbl_subset_warning.setStyleSheet(
            "background-color: #FEF3C7; color: #92400E; font-size: 11.5px; font-weight: 600; "
            "padding: 6px 10px; border-radius: 4px; border: 1px solid #F59E0B;"
        )
        self.lbl_subset_warning.setVisible(False)
        ctrl_layout.addWidget(self.lbl_subset_warning)

        main_layout.addWidget(ctrl_card)

        # Metadata & Petri Net Summary Banner (quiet neutral surface so Petri Net canvas leads)
        meta_card = QFrame()
        meta_card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 6px; }"
        )
        meta_layout = QVBoxLayout(meta_card)
        meta_layout.setContentsMargins(12, 8, 12, 8)
        meta_layout.setSpacing(4)

        self.lbl_run_meta = QLabel(
            "Model Aktif: Belum ada — Impor file XES lalu jalankan Process Discovery"
        )
        self.lbl_run_meta.setWordWrap(True)
        self.lbl_run_meta.setStyleSheet(
            "font-size: 12px; font-weight: 600; color: #0F172A; border: none;"
        )
        meta_layout.addWidget(self.lbl_run_meta)

        self.lbl_net_summary = QLabel(
            "Struktur Petri Net: Places: - | Transitions: - | Arcs: - | IM: - | FM: -"
        )
        self.lbl_net_summary.setWordWrap(True)
        self.lbl_net_summary.setStyleSheet("font-size: 12px; color: #475569; border: none;")
        meta_layout.addWidget(self.lbl_net_summary)

        main_layout.addWidget(meta_card)

        # Main Split View: Left Petri Net Viewer | Right Soundness + 4 Quality Metrics
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setStyleSheet("QSplitter::handle { background-color: #CBD5E1; width: 3px; }")

        self.petri_viewer = PetriNetViewerWidget()
        splitter.addWidget(self.petri_viewer)

        # Right Evaluation Scroll Panel
        eval_scroll = QScrollArea()
        eval_scroll.setWidgetResizable(True)
        eval_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        eval_scroll.setMinimumWidth(410)
        eval_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        eval_container = QWidget()
        eval_layout = QVBoxLayout(eval_container)
        eval_layout.setContentsMargins(6, 0, 2, 0)
        eval_layout.setSpacing(8)

        # F11: Soundness Card
        sound_card = QFrame()
        sound_card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; }"
        )
        sound_layout = QVBoxLayout(sound_card)
        sound_layout.setContentsMargins(12, 8, 12, 8)
        sound_layout.setSpacing(6)

        sound_hdr = QHBoxLayout()
        sound_title = QLabel("Correctness (Soundness)")
        sound_title.setStyleSheet(
            "font-size: 13px; font-weight: 600; color: #0F172A; border: none;"
        )
        sound_hdr.addWidget(sound_title)
        sound_hdr.addStretch()

        self.badge_soundness = QLabel("BELUM DIEVALUASI")
        self.badge_soundness.setStyleSheet(
            "background-color: #F1F5F9; color: #475569; font-weight: bold; "
            "padding: 3px 10px; border-radius: 4px; font-size: 11.5px; border: none;"
        )
        sound_hdr.addWidget(self.badge_soundness)
        sound_layout.addLayout(sound_hdr)

        self.lbl_soundness_fn = QLabel(
            "pm4py.check_soundness(net, im, fm) · Waktu: -"
        )
        self.lbl_soundness_fn.setStyleSheet("font-size: 11px; color: #64748B; border: none;")
        sound_layout.addWidget(self.lbl_soundness_fn)

        self.txt_soundness_diag = QTextEdit()
        self.txt_soundness_diag.setReadOnly(True)
        self.txt_soundness_diag.setMinimumHeight(68)
        self.txt_soundness_diag.setMaximumHeight(92)
        self.txt_soundness_diag.setStyleSheet(
            "QTextEdit { background-color: #F8FAFC; color: #0F172A; border: 1px solid #E2E8F0; "
            "border-radius: 4px; padding: 6px; font-size: 11.5px; }"
        )
        self.txt_soundness_diag.setText("Klik 'Evaluate Soundness & Quality' setelah discovery.")
        sound_layout.addWidget(self.txt_soundness_diag)

        eval_layout.addWidget(sound_card)

        # F12: 4 Quality Metrics Grid
        qual_header = QLabel("Kualitas Model (Default PM4Py)")
        qual_header.setStyleSheet("font-size: 13px; font-weight: 600; color: #0F172A;")
        eval_layout.addWidget(qual_header)

        metrics_grid = QGridLayout()
        metrics_grid.setSpacing(10)

        self.card_fitness, self.val_fitness, self.sub_fitness = self._make_metric_card(
            "Fitness", "fitness_token_based_replay (log_fitness)"
        )
        self.card_precision, self.val_precision, self.sub_precision = self._make_metric_card(
            "Precision", "precision_token_based_replay"
        )
        self.card_generalization, self.val_generalization, self.sub_generalization = (
            self._make_metric_card("Generalization", "generalization_tbr")
        )
        self.card_simplicity, self.val_simplicity, self.sub_simplicity = self._make_metric_card(
            "Simplicity", "simplicity_petri_net"
        )

        metrics_grid.addWidget(self.card_fitness, 0, 0)
        metrics_grid.addWidget(self.card_precision, 0, 1)
        metrics_grid.addWidget(self.card_generalization, 1, 0)
        metrics_grid.addWidget(self.card_simplicity, 1, 1)
        eval_layout.addLayout(metrics_grid)

        self.lbl_eval_footer = QLabel(
            "Catatan: Apabila metrik gagal dihitung, ditampilkan 'N/A' beserta penyebabnya "
            "(tidak diganti nilai 0)."
        )
        self.lbl_eval_footer.setWordWrap(True)
        self.lbl_eval_footer.setStyleSheet("font-size: 11px; color: #64748B;")
        eval_layout.addWidget(self.lbl_eval_footer)

        eval_layout.addStretch()
        eval_scroll.setWidget(eval_container)
        splitter.addWidget(eval_scroll)

        splitter.setSizes([720, 480])
        main_layout.addWidget(splitter, stretch=1)

    def _make_metric_card(self, title: str, fn_hint: str) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; }"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155; border: none;")
        layout.addWidget(lbl_t)

        lbl_fn = QLabel(fn_hint)
        lbl_fn.setWordWrap(True)
        lbl_fn.setStyleSheet("font-size: 10.5px; color: #64748B; border: none;")
        layout.addWidget(lbl_fn)

        lbl_val = QLabel("-")
        lbl_val.setStyleSheet(
            'font-size: 20px; font-weight: 600; color: #0F172A; border: none; '
            'font-family: "SF Mono", "Menlo", monospace;'
        )
        layout.addWidget(lbl_val)

        lbl_sub = QLabel("Menunggu evaluasi")
        lbl_sub.setWordWrap(True)
        lbl_sub.setStyleSheet("font-size: 11px; color: #64748B; border: none;")
        layout.addWidget(lbl_sub)

        return card, lbl_val, lbl_sub

    def _on_algorithm_changed(self) -> None:
        self._sync_controls()

    def _on_subset_toggled(self, checked: bool) -> None:
        self.spin_subset_cases.setEnabled(checked and not self._is_busy)
        self.lbl_subset_warning.setVisible(checked)

    def _sync_controls(self) -> None:
        has_ds = self._dataset is not None and not self._dataset.raw_df.empty
        algo = self.combo_algorithm.currentData()
        is_inductive = algo == DiscoveryAlgorithm.INDUCTIVE_MINER

        self.combo_algorithm.setEnabled(not self._is_busy)
        self.spin_noise.setEnabled(is_inductive and not self._is_busy)
        self.lbl_noise.setEnabled(is_inductive and not self._is_busy)
        self.spin_soundness_timeout.setEnabled(not self._is_busy)
        self.chk_subset.setEnabled(has_ds and not self._is_busy)
        self.spin_subset_cases.setEnabled(
            has_ds and self.chk_subset.isChecked() and not self._is_busy
        )

        self.btn_run_discovery.setEnabled(has_ds and not self._is_busy)
        self.btn_evaluate.setEnabled(
            has_ds and self._current_discovery is not None and not self._is_busy
        )
        self.btn_export_report.setEnabled(
            self._current_discovery is not None and not self._is_busy
        )
        self.btn_clear.setEnabled(self._current_discovery is not None and not self._is_busy)

    def set_busy(self, is_busy: bool) -> None:
        """Disable interactive controls while background workers execute."""
        self._is_busy = is_busy
        self._sync_controls()

    def set_dataset(self, dataset: LoadedDataset | None) -> None:
        """Bind a new dataset and clear any prior model/evaluation state."""
        self._dataset = dataset
        if dataset is not None and dataset.overview.total_cases > 0:
            total = dataset.overview.total_cases
            self.spin_subset_cases.setMaximum(max(5, total))
            if self.spin_subset_cases.value() > total:
                self.spin_subset_cases.setValue(max(5, min(100, total)))
        self.clear_results()

    def build_current_config(self) -> DiscoveryConfig:
        """Build DiscoveryConfig from current UI inputs."""
        algo_raw = self.combo_algorithm.currentData()
        algo = (
            algo_raw
            if isinstance(algo_raw, DiscoveryAlgorithm)
            else DiscoveryAlgorithm(str(algo_raw))
        )
        noise = (
            float(self.spin_noise.value())
            if algo == DiscoveryAlgorithm.INDUCTIVE_MINER
            else 0.0
        )
        use_subset = self.chk_subset.isChecked()
        subset_limit = int(self.spin_subset_cases.value()) if use_subset else None
        return DiscoveryConfig(
            algorithm=algo,
            noise_threshold=noise,
            use_subset=use_subset,
            subset_case_limit=subset_limit,
        )

    def _on_run_discovery_clicked(self) -> None:
        if self._dataset is None or self._dataset.raw_df.empty:
            QMessageBox.warning(
                self,
                "Belum Ada Dataset",
                "Silakan impor file event log XES terlebih dahulu.",
            )
            return

        config = self.build_current_config()
        # Clear stale prior model & metrics immediately before starting new discovery
        self.reset_for_new_discovery()
        self.request_run_discovery.emit(config)

    def _on_evaluate_clicked(self) -> None:
        if self._current_discovery is None:
            QMessageBox.warning(
                self,
                "Belum Ada Model",
                "Jalankan Process Discovery terlebih dahulu sebelum evaluasi.",
            )
            return
        self.reset_evaluation_only()
        timeout_sec = int(self.spin_soundness_timeout.value())
        self.request_run_evaluation.emit(self._current_discovery, timeout_sec)

    def reset_for_new_discovery(self) -> None:
        """Clear previous discovery & evaluation outputs so stale results never persist."""
        self._current_discovery = None
        self._current_evaluation = None
        self.lbl_run_meta.setText("Menjalankan process discovery...")
        self.lbl_net_summary.setText(
            "Struktur Petri Net: Places: - | Transitions: - | Arcs: - | IM: - | FM: -"
        )
        self.petri_viewer.clear("Sedang menjalankan process discovery dan merender Petri net...")
        self.reset_evaluation_only(placeholder_msg="Menunggu hasil discovery baru...")
        self._sync_controls()

    def reset_evaluation_only(
        self, placeholder_msg: str = "Klik 'Evaluate Soundness & Quality' untuk mengevaluasi model."
    ) -> None:
        """Clear soundness and 4 quality metric cards without clearing the active Petri net."""
        self._current_evaluation = None
        self.badge_soundness.setText("BELUM DIEVALUASI")
        self.badge_soundness.setStyleSheet(
            "background-color: #F1F5F9; color: #475569; font-weight: bold; "
            "padding: 3px 10px; border-radius: 4px; font-size: 11.5px; border: none;"
        )
        self.lbl_soundness_fn.setText("pm4py.check_soundness(net, im, fm) · Waktu: -")
        self.txt_soundness_diag.setText(placeholder_msg)

        for lbl_val, lbl_sub in (
            (self.val_fitness, self.sub_fitness),
            (self.val_precision, self.sub_precision),
            (self.val_generalization, self.sub_generalization),
            (self.val_simplicity, self.sub_simplicity),
        ):
            lbl_val.setText("-")
            lbl_val.setStyleSheet(
                'font-size: 20px; font-weight: 600; color: #0F172A; border: none; '
                'font-family: "SF Mono", "Menlo", monospace;'
            )
            lbl_sub.setText("Menunggu evaluasi")
            lbl_sub.setStyleSheet("font-size: 11px; color: #64748B; border: none;")

        self.lbl_eval_footer.setText(
            "Catatan: Apabila metrik gagal dihitung, ditampilkan 'N/A' beserta penyebabnya "
            "(tidak diganti nilai 0)."
        )

    def clear_results(self) -> None:
        """Reset DiscoveryPage completely to idle empty state."""
        self._current_discovery = None
        self._current_evaluation = None
        self.lbl_run_meta.setText(
            "Model Aktif: Belum ada — Impor file XES lalu jalankan Process Discovery."
        )
        self.lbl_net_summary.setText(
            "Struktur Petri Net: Places: - | Transitions: - | Arcs: - | IM: - | FM: -"
        )
        self.petri_viewer.clear()
        self.reset_evaluation_only()
        self._sync_controls()

    def set_discovery_result(self, result: DiscoveryResult) -> None:
        """Display newly discovered Petri net, metadata, and reset old evaluation."""
        self._current_discovery = result
        self._current_evaluation = None

        self.lbl_run_meta.setText(
            f"Model Aktif: {result.algorithm_label} ({result.parameters_label}) | "
            f"Scope: {result.subset_label} | "
            f"Dievaluasi: {result.evaluated_cases:,} cases, "
            f"{result.evaluated_events:,} events, "
            f"{result.evaluated_activities:,} aktivitas | "
            f"Waktu Discovery: {result.discovery_time_sec:.4f} dtk | "
            f"PM4Py {result.pm4py_version}"
        )

        s = result.summary
        im_str = ", ".join(s.initial_marking_labels) if s.initial_marking_labels else "-"
        fm_str = ", ".join(s.final_marking_labels) if s.final_marking_labels else "-"
        self.lbl_net_summary.setText(
            f"Struktur Petri Net: Places: {s.places_count} | "
            f"Transitions: {s.transitions_count} "
            f"(Visible: {s.visible_transitions_count}, Silent τ: {s.silent_transitions_count}) | "
            f"Arcs: {s.arcs_count} | IM: [{im_str}] | FM: [{fm_str}]"
        )

        slug = f"{Path(result.dataset_filename).stem}_{result.config.algorithm.value}"
        self.petri_viewer.set_petri_net(
            svg_bytes=result.svg_bytes,
            png_bytes=result.png_bytes,
            renderer_backend=result.renderer_backend,
            render_error=result.render_error,
            default_base_name=slug,
        )

        self.reset_evaluation_only(
            "Model siap dievaluasi. Klik 'Evaluate Soundness & Quality' untuk memeriksa "
            "soundness dan keempat dimensi kualitas."
        )
        self._sync_controls()

    def set_discovery_failed(self, err_code: str, msg: str) -> None:
        """Clear stale results and show explicit failure message when discovery fails."""
        self._current_discovery = None
        self._current_evaluation = None
        self.lbl_run_meta.setText(f"Discovery Gagal ({err_code})")
        self.lbl_net_summary.setText(
            "Struktur Petri Net: Places: - | Transitions: - | Arcs: - | IM: - | FM: -"
        )
        self.petri_viewer.clear(f"Process discovery gagal ({err_code}):\n{msg}")
        self.reset_evaluation_only(f"Evaluasi tidak tersedia karena discovery gagal ({err_code}).")
        self._sync_controls()

    def set_evaluation_result(self, eval_result: ModelEvaluationResult) -> None:
        """Display F11 Soundness and F12 4 quality metrics."""
        self._current_evaluation = eval_result
        self._render_soundness(eval_result.soundness)
        self._render_metric_card(eval_result.fitness, self.val_fitness, self.sub_fitness)
        self._render_metric_card(eval_result.precision, self.val_precision, self.sub_precision)
        self._render_metric_card(
            eval_result.generalization, self.val_generalization, self.sub_generalization
        )
        self._render_metric_card(eval_result.simplicity, self.val_simplicity, self.sub_simplicity)

        self.lbl_eval_footer.setText(
            f"Evaluasi selesai dalam {eval_result.total_eval_time_sec:.2f} detik "
            f"(PM4Py {eval_result.pm4py_version}). "
            "Metrik yang gagal ditampilkan sebagai 'N/A' beserta penyebabnya."
        )
        self._sync_controls()

    def set_evaluation_failed(self, err_code: str, msg: str) -> None:
        """Show explicit failure state without reusing previous evaluation values."""
        self.reset_evaluation_only(f"Evaluasi gagal ({err_code}): {msg}")
        self.badge_soundness.setText("N/A")
        self.badge_soundness.setStyleSheet(
            "background-color: #FEF3C7; color: #B45309; font-weight: bold; "
            "padding: 3px 10px; border-radius: 4px; font-size: 11.5px; border: none;"
        )
        for lbl_val, lbl_sub in (
            (self.val_fitness, self.sub_fitness),
            (self.val_precision, self.sub_precision),
            (self.val_generalization, self.sub_generalization),
            (self.val_simplicity, self.sub_simplicity),
        ):
            lbl_val.setText("N/A")
            lbl_val.setStyleSheet(
                'font-size: 20px; font-weight: 600; color: #B45309; border: none; '
                'font-family: "SF Mono", "Menlo", monospace;'
            )
            lbl_sub.setText(f"Gagal ({err_code}): {msg}")
            lbl_sub.setStyleSheet("font-size: 11px; color: #B91C1C; border: none;")
        self._sync_controls()

    def _render_soundness(self, snd: SoundnessResult) -> None:
        self.lbl_soundness_fn.setText(
            f"pm4py.check_soundness(net, im, fm) · Waktu: {snd.duration_sec:.2f} dtk"
        )
        if snd.status == SoundnessStatus.SOUND:
            self.badge_soundness.setText("Sound")
            self.badge_soundness.setStyleSheet(
                "background-color: #DCFCE7; color: #15803D; font-weight: bold; "
                "padding: 3px 10px; border-radius: 4px; font-size: 11.5px; border: none;"
            )
        elif snd.status == SoundnessStatus.NOT_SOUND:
            self.badge_soundness.setText("Not Sound")
            self.badge_soundness.setStyleSheet(
                "background-color: #FEE2E2; color: #B91C1C; font-weight: bold; "
                "padding: 3px 10px; border-radius: 4px; font-size: 11.5px; border: none;"
            )
        else:
            self.badge_soundness.setText("N/A")
            self.badge_soundness.setStyleSheet(
                "background-color: #FEF3C7; color: #B45309; font-weight: bold; "
                "padding: 3px 10px; border-radius: 4px; font-size: 11.5px; border: none;"
            )

        diag_parts: list[str] = []
        if snd.summary_text:
            diag_parts.append(snd.summary_text)
        if snd.error_reason:
            diag_parts.append(f"Penyebab: {snd.error_reason}")
        self.txt_soundness_diag.setText("\n".join(diag_parts) or "-")

    def _render_metric_card(
        self,
        metric: MetricResult,
        lbl_val: QLabel,
        lbl_sub: QLabel,
    ) -> None:
        if metric.value is None:
            lbl_val.setText("N/A")
            lbl_val.setStyleSheet(
                'font-size: 20px; font-weight: 600; color: #B45309; border: none; '
                'font-family: "SF Mono", "Menlo", monospace;'
            )
            lbl_sub.setText(f"Penyebab: {metric.error_reason or 'Gagal dihitung'}")
            lbl_sub.setStyleSheet("font-size: 11px; color: #B91C1C; border: none;")
            return

        lbl_val.setText(f"{metric.value:.4f}")
        lbl_val.setStyleSheet(
            'font-size: 20px; font-weight: 600; color: #0F172A; border: none; '
            'font-family: "SF Mono", "Menlo", monospace;'
        )

        sub_parts: list[str] = [f"Waktu: {metric.duration_sec:.2f} dtk"]
        if metric.name == "Fitness" and metric.details:
            avg_tf = metric.details.get("average_trace_fitness")
            fit_pct = metric.details.get("percentage_of_fitting_traces")
            if avg_tf is not None:
                sub_parts.append(f"avg_trace: {avg_tf:.4f}")
            if fit_pct is not None:
                sub_parts.append(f"fit_traces: {fit_pct:.1f}%")
        lbl_sub.setText(" | ".join(sub_parts))
        lbl_sub.setStyleSheet("font-size: 11px; color: #475569; border: none;")

    def _on_export_report_clicked(self) -> None:
        if self._current_discovery is None:
            QMessageBox.warning(
                self,
                "Belum Ada Model",
                "Jalankan Process Discovery terlebih dahulu sebelum mengekspor laporan.",
            )
            return

        algo_slug = self._current_discovery.config.algorithm.value
        ds_stem = Path(self._current_discovery.dataset_filename).stem
        default_name = f"report_{ds_stem}_{algo_slug}.json"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Simpan Laporan Eksperimen (JSON)",
            default_name,
            "JSON Files (*.json);;All Files (*)",
        )
        if not out_path:
            return

        try:
            saved = export_discovery_report_json(
                self._current_discovery,
                self._current_evaluation,
                Path(out_path),
            )
            QMessageBox.information(
                self,
                "Ekspor Berhasil",
                f"Laporan eksperimen berhasil disimpan ke:\n{saved}",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Gagal Ekspor Laporan",
                f"Gagal menyimpan laporan JSON:\n\n{exc}",
            )
