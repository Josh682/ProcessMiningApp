"""Process Discovery (Alpha, Heuristics & Inductive Miner), Petri Net & Single-Model Evaluation."""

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

from core.exporter import COMPARISON_ALGORITHMS, export_discovery_report_json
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
    """Process discovery page for Alpha, Heuristics & Inductive Miner and single-model eval."""

    request_run_discovery = Signal(object)       # DiscoveryConfig
    request_run_all_discovery = Signal(object)   # list[DiscoveryConfig]
    request_run_evaluation = Signal(object, int)  # (DiscoveryResult, soundness_timeout_sec)
    request_run_all_evaluation = Signal(object, int)  # (list[DiscoveryResult], timeout_sec)
    request_open_comparison = Signal()
    history_updated = Signal(object)             # dict[DiscoveryAlgorithm, (Disc, Eval | None)]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dataset: LoadedDataset | None = None
        self._current_discovery: DiscoveryResult | None = None
        self._current_evaluation: ModelEvaluationResult | None = None
        self._history_by_algo: dict[
            DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]
        ] = {}
        self._is_busy: bool = False

        self._init_ui()
        self._sync_controls()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(10)

        # Header
        title_lbl = QLabel("Process Discovery & Evaluasi Kualitas Model")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 600; color: #0F172A;")
        main_layout.addWidget(title_lbl)

        desc_lbl = QLabel(
            "Bangun model Petri net dari event log aktif menggunakan Alpha Miner, Heuristics "
            "Miner, atau Inductive Miner, lalu bandingkan struktur, soundness, dan kualitasnya."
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
        ctrl_layout.setContentsMargins(14, 10, 14, 10)
        ctrl_layout.setSpacing(8)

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
        self.combo_algorithm.addItem(
            "Heuristics Miner (Default)", DiscoveryAlgorithm.HEURISTICS_MINER
        )
        self.combo_algorithm.setMinimumWidth(215)
        self.combo_algorithm.currentIndexChanged.connect(self._on_algorithm_changed)
        row1.addWidget(self.combo_algorithm)

        self.lbl_noise = QLabel("Noise:")
        self.lbl_noise.setStyleSheet("font-weight: bold; color: #1E293B; border: none;")
        row1.addWidget(self.lbl_noise)

        self.spin_noise = QDoubleSpinBox()
        self.spin_noise.setRange(0.0, 1.0)
        self.spin_noise.setSingleStep(0.05)
        self.spin_noise.setDecimals(2)
        self.spin_noise.setValue(0.0)
        self.spin_noise.setToolTip(
            "Parameter Inductive Miner (0.00 = default PM4Py tanpa filtering noise)."
        )
        self.spin_noise.valueChanged.connect(self._update_param_status_banner)
        row1.addWidget(self.spin_noise)

        lbl_timeout = QLabel("Timeout:")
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

        self.chk_subset = QCheckBox("Subset Case:")
        self.chk_subset.setToolTip(
            "Utamakan Full Event Log. Aktifkan hanya jika eksperimen penuh terkendala; "
            "subset berbasis case bersifat deterministik dan identik untuk ketiga algoritma."
        )
        self.chk_subset.toggled.connect(self._on_subset_toggled)
        row1.addWidget(self.chk_subset)

        self.spin_subset_cases = QSpinBox()
        self.spin_subset_cases.setRange(5, 100000)
        self.spin_subset_cases.setValue(100)
        self.spin_subset_cases.setSuffix(" cases")
        self.spin_subset_cases.setEnabled(False)
        row1.addWidget(self.spin_subset_cases)

        row1.addStretch()
        ctrl_layout.addLayout(row1)

        # Heuristics Miner parameters row (visible when Heuristics Miner is selected)
        self.heuristics_params_widget = QWidget()
        heu_layout = QHBoxLayout(self.heuristics_params_widget)
        heu_layout.setContentsMargins(0, 0, 0, 0)
        heu_layout.setSpacing(10)

        lbl_dep = QLabel("Dependency Thresh:")
        lbl_dep.setStyleSheet("font-weight: 600; color: #334155;")
        heu_layout.addWidget(lbl_dep)

        self.spin_heu_dep = QDoubleSpinBox()
        self.spin_heu_dep.setRange(0.0, 1.0)
        self.spin_heu_dep.setSingleStep(0.05)
        self.spin_heu_dep.setDecimals(2)
        self.spin_heu_dep.setValue(0.50)
        self.spin_heu_dep.setToolTip("Default PM4Py: 0.50")
        self.spin_heu_dep.valueChanged.connect(self._update_param_status_banner)
        heu_layout.addWidget(self.spin_heu_dep)

        lbl_and = QLabel("AND Thresh:")
        lbl_and.setStyleSheet("font-weight: 600; color: #334155;")
        heu_layout.addWidget(lbl_and)

        self.spin_heu_and = QDoubleSpinBox()
        self.spin_heu_and.setRange(0.0, 1.0)
        self.spin_heu_and.setSingleStep(0.05)
        self.spin_heu_and.setDecimals(2)
        self.spin_heu_and.setValue(0.65)
        self.spin_heu_and.setToolTip("Default PM4Py: 0.65")
        self.spin_heu_and.valueChanged.connect(self._update_param_status_banner)
        heu_layout.addWidget(self.spin_heu_and)

        lbl_loop2 = QLabel("Loop-2 Thresh:")
        lbl_loop2.setStyleSheet("font-weight: 600; color: #334155;")
        heu_layout.addWidget(lbl_loop2)

        self.spin_heu_loop2 = QDoubleSpinBox()
        self.spin_heu_loop2.setRange(0.0, 1.0)
        self.spin_heu_loop2.setSingleStep(0.05)
        self.spin_heu_loop2.setDecimals(2)
        self.spin_heu_loop2.setValue(0.50)
        self.spin_heu_loop2.setToolTip("Default PM4Py: 0.50")
        self.spin_heu_loop2.valueChanged.connect(self._update_param_status_banner)
        heu_layout.addWidget(self.spin_heu_loop2)

        self.btn_reset_heu_defaults = QPushButton("Reset Default PM4Py")
        self.btn_reset_heu_defaults.setStyleSheet(
            "QPushButton { background-color: #F8FAFC; color: #334155; border: 1px solid #CBD5E1; "
            "border-radius: 4px; padding: 3px 8px; font-size: 11px; font-weight: 600; }"
        )
        self.btn_reset_heu_defaults.clicked.connect(self._reset_heuristics_defaults)
        heu_layout.addWidget(self.btn_reset_heu_defaults)
        heu_layout.addStretch()

        ctrl_layout.addWidget(self.heuristics_params_widget)

        row2 = QHBoxLayout()
        row2.setSpacing(8)

        self.btn_run_discovery = QPushButton("Run Discovery")
        self.btn_run_discovery.setStyleSheet(
            "QPushButton { background-color: #2563EB; color: #FFFFFF; font-weight: bold; "
            "padding: 7px 14px; border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #1D4ED8; } "
            "QPushButton:disabled { background-color: #E2E8F0; color: #94A3B8; }"
        )
        self.btn_run_discovery.clicked.connect(self._on_run_discovery_clicked)
        row2.addWidget(self.btn_run_discovery)

        self.btn_run_all_discovery = QPushButton("Run All 3 Miners")
        self.btn_run_all_discovery.setToolTip(
            "Jalankan Alpha Miner, Heuristics Miner, dan Inductive Miner secara berurutan."
        )
        self.btn_run_all_discovery.setStyleSheet(
            "QPushButton { background-color: #EFF6FF; color: #1D4ED8; font-weight: 600; "
            "border: 1px solid #93C5FD; padding: 7px 12px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #DBEAFE; } "
            "QPushButton:disabled { background-color: #F8FAFC; color: #94A3B8; "
            "border-color: #E2E8F0; }"
        )
        self.btn_run_all_discovery.clicked.connect(self._on_run_all_clicked)
        row2.addWidget(self.btn_run_all_discovery)

        self.btn_evaluate = QPushButton("Evaluate Soundness && Quality")
        self.btn_evaluate.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #0F172A; font-weight: 600; "
            "border: 1px solid #CBD5E1; padding: 7px 14px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #F1F5F9; border-color: #94A3B8; } "
            "QPushButton:disabled { background-color: #F8FAFC; color: #94A3B8; "
            "border-color: #E2E8F0; }"
        )
        self.btn_evaluate.clicked.connect(self._on_evaluate_clicked)
        row2.addWidget(self.btn_evaluate)

        self.btn_evaluate_all = QPushButton("Evaluate All Models")
        self.btn_evaluate_all.setToolTip(
            "Jalankan evaluasi Soundness + Fitness + Precision + Generalization + Simplicity "
            "secara berurutan untuk semua model yang sudah ditemukan "
            "(Alpha, Heuristics, Inductive)."
        )
        self.btn_evaluate_all.setStyleSheet(
            "QPushButton { background-color: #EEF2FF; color: #3730A3; font-weight: 600; "
            "border: 1px solid #C7D2FE; padding: 7px 12px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #E0E7FF; border-color: #A5B4FC; } "
            "QPushButton:disabled { background-color: #F8FAFC; color: #94A3B8; "
            "border-color: #E2E8F0; }"
        )
        self.btn_evaluate_all.clicked.connect(self._on_evaluate_all_clicked)
        row2.addWidget(self.btn_evaluate_all)

        self.btn_open_comparison = QPushButton("Buka Perbandingan 3 Algoritma →")
        self.btn_open_comparison.setStyleSheet(
            "QPushButton { background-color: #F0FDF4; color: #166534; font-weight: 600; "
            "border: 1px solid #BBF7D0; padding: 7px 12px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #DCFCE7; border-color: #86EFAC; } "
            "QPushButton:disabled { background-color: #F8FAFC; color: #94A3B8; "
            "border-color: #E2E8F0; }"
        )
        self.btn_open_comparison.clicked.connect(self.request_open_comparison.emit)
        row2.addWidget(self.btn_open_comparison)

        row2.addStretch()

        self.btn_export_report = QPushButton("Export Report JSON")
        self.btn_export_report.setStyleSheet(
            "QPushButton { background-color: #F8FAFC; color: #0F172A; font-weight: 600; "
            "border: 1px solid #CBD5E1; padding: 7px 10px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #F1F5F9; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        self.btn_export_report.clicked.connect(self._on_export_report_clicked)
        row2.addWidget(self.btn_export_report)

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.setStyleSheet(
            "QPushButton { background-color: #F8FAFC; color: #475569; "
            "border: 1px solid #CBD5E1; padding: 7px 10px; border-radius: 6px; } "
            "QPushButton:hover { background-color: #F1F5F9; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        self.btn_clear.clicked.connect(self.clear_results)
        row2.addWidget(self.btn_clear)

        ctrl_layout.addLayout(row2)

        self.lbl_param_status = QLabel("Parameter: Default PM4Py")
        self.lbl_param_status.setWordWrap(True)
        ctrl_layout.addWidget(self.lbl_param_status)

        self.lbl_subset_warning = QLabel(
            "Mode Subset Aktif: Pastikan jumlah case identik saat membandingkan "
            "Alpha Miner, Heuristics Miner, dan Inductive Miner."
        )
        self.lbl_subset_warning.setStyleSheet(
            "background-color: #FEF3C7; color: #92400E; font-size: 11.5px; font-weight: 600; "
            "padding: 6px 10px; border-radius: 4px; border: 1px solid #F59E0B;"
        )
        self.lbl_subset_warning.setVisible(False)
        ctrl_layout.addWidget(self.lbl_subset_warning)

        main_layout.addWidget(ctrl_card)

        # Metadata & Petri Net Summary Banner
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

        # Main Split View: Left Petri Net Viewer | Right Soundness & 4 Quality Metrics
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setStyleSheet("QSplitter::handle { background-color: #CBD5E1; width: 3px; }")

        self.petri_viewer = PetriNetViewerWidget()
        splitter.addWidget(self.petri_viewer)

        eval_panel = QFrame()
        eval_panel.setMinimumWidth(420)
        eval_panel.setStyleSheet(
            "QFrame { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; }"
        )
        eval_panel_layout = QVBoxLayout(eval_panel)
        eval_panel_layout.setContentsMargins(10, 10, 10, 10)
        eval_panel_layout.setSpacing(8)

        eval_panel_title = QLabel("Evaluasi Soundness & 4 Kualitas Model")
        eval_panel_title.setStyleSheet(
            "font-size: 13.5px; font-weight: 600; color: #0F172A; border: none;"
        )
        eval_panel_layout.addWidget(eval_panel_title)

        # Soundness & 4 Quality Metrics scroll area
        eval_scroll = QScrollArea()
        eval_scroll.setWidgetResizable(True)
        eval_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        eval_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        eval_container = QWidget()
        eval_layout = QVBoxLayout(eval_container)
        eval_layout.setContentsMargins(2, 2, 2, 2)
        eval_layout.setSpacing(8)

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

        self.lbl_soundness_fn = QLabel("pm4py.check_soundness(net, im, fm) · Waktu: -")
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
        eval_panel_layout.addWidget(eval_scroll, stretch=1)
        splitter.addWidget(eval_panel)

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

    def _reset_heuristics_defaults(self) -> None:
        self.spin_heu_dep.setValue(0.50)
        self.spin_heu_and.setValue(0.65)
        self.spin_heu_loop2.setValue(0.50)

    def _on_algorithm_changed(self) -> None:
        self._sync_controls()

    def _on_subset_toggled(self, checked: bool) -> None:
        self.spin_subset_cases.setEnabled(checked and not self._is_busy)
        self.lbl_subset_warning.setVisible(checked)

    def _update_param_status_banner(self) -> None:
        algo = self.combo_algorithm.currentData()
        is_default = True
        if algo == DiscoveryAlgorithm.ALPHA_MINER:
            msg = "Parameter aktif: Default PM4Py (Alpha Miner standar)."
        elif algo == DiscoveryAlgorithm.INDUCTIVE_MINER:
            noise = self.spin_noise.value()
            is_default = abs(noise - 0.0) < 1e-9
            if is_default:
                msg = "Parameter aktif: Default PM4Py (noise_threshold = 0.00)."
            else:
                msg = (
                    f"Perhatian: Menggunakan parameter berbeda dari default PM4Py — "
                    f"noise_threshold = {noise:.2f} (default PM4Py: 0.00)."
                )
        else:
            dep = self.spin_heu_dep.value()
            and_t = self.spin_heu_and.value()
            l2 = self.spin_heu_loop2.value()
            is_default = (
                abs(dep - 0.50) < 1e-9 and abs(and_t - 0.65) < 1e-9 and abs(l2 - 0.50) < 1e-9
            )
            if is_default:
                msg = (
                    "Parameter aktif: Default PM4Py "
                    "(dependency=0.50, and=0.65, loop_two=0.50)."
                )
            else:
                msg = (
                    f"Perhatian: Menggunakan parameter berbeda dari default PM4Py — "
                    f"dep={dep:.2f}, and={and_t:.2f}, loop_two={l2:.2f} "
                    f"(default PM4Py: 0.50, 0.65, 0.50)."
                )

        self.lbl_param_status.setText(msg)
        if is_default:
            self.lbl_param_status.setStyleSheet(
                "font-size: 11.5px; color: #334155; background-color: #F8FAFC; "
                "padding: 4px 8px; border-radius: 4px; border: 1px solid #E2E8F0;"
            )
        else:
            self.lbl_param_status.setStyleSheet(
                "font-size: 11.5px; font-weight: 600; color: #92400E; "
                "background-color: #FEF3C7; padding: 4px 8px; border-radius: 4px; "
                "border: 1px solid #F59E0B;"
            )

    def _sync_controls(self) -> None:
        has_ds = self._dataset is not None and not self._dataset.raw_df.empty
        algo = self.combo_algorithm.currentData()
        is_inductive = algo == DiscoveryAlgorithm.INDUCTIVE_MINER
        is_heuristics = algo == DiscoveryAlgorithm.HEURISTICS_MINER

        self.combo_algorithm.setEnabled(not self._is_busy)
        self.spin_noise.setEnabled(is_inductive and not self._is_busy)
        self.lbl_noise.setEnabled(is_inductive and not self._is_busy)

        self.heuristics_params_widget.setVisible(is_heuristics)
        self.spin_heu_dep.setEnabled(is_heuristics and not self._is_busy)
        self.spin_heu_and.setEnabled(is_heuristics and not self._is_busy)
        self.spin_heu_loop2.setEnabled(is_heuristics and not self._is_busy)
        self.btn_reset_heu_defaults.setEnabled(is_heuristics and not self._is_busy)

        self.spin_soundness_timeout.setEnabled(not self._is_busy)
        self.chk_subset.setEnabled(has_ds and not self._is_busy)
        self.spin_subset_cases.setEnabled(
            has_ds and self.chk_subset.isChecked() and not self._is_busy
        )

        self.btn_run_discovery.setEnabled(has_ds and not self._is_busy)
        self.btn_run_all_discovery.setEnabled(has_ds and not self._is_busy)
        self.btn_evaluate.setEnabled(
            has_ds and self._current_discovery is not None and not self._is_busy
        )
        self.btn_evaluate_all.setEnabled(
            has_ds and bool(self._history_by_algo) and not self._is_busy
        )
        self.btn_open_comparison.setEnabled(bool(self._history_by_algo) and not self._is_busy)
        self.btn_export_report.setEnabled(
            self._current_discovery is not None and not self._is_busy
        )
        self.btn_clear.setEnabled(
            (self._current_discovery is not None or bool(self._history_by_algo))
            and not self._is_busy
        )

        self._update_param_status_banner()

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

    def build_current_config(
        self, algorithm_override: DiscoveryAlgorithm | None = None
    ) -> DiscoveryConfig:
        """Build DiscoveryConfig from current UI inputs (optionally for a specific algorithm)."""
        if algorithm_override is not None:
            algo = algorithm_override
        else:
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
        dep = (
            float(self.spin_heu_dep.value())
            if algo == DiscoveryAlgorithm.HEURISTICS_MINER
            else 0.5
        )
        and_t = (
            float(self.spin_heu_and.value())
            if algo == DiscoveryAlgorithm.HEURISTICS_MINER
            else 0.65
        )
        loop2 = (
            float(self.spin_heu_loop2.value())
            if algo == DiscoveryAlgorithm.HEURISTICS_MINER
            else 0.5
        )
        use_subset = self.chk_subset.isChecked()
        subset_limit = int(self.spin_subset_cases.value()) if use_subset else None
        return DiscoveryConfig(
            algorithm=algo,
            noise_threshold=noise,
            dependency_threshold=dep,
            and_threshold=and_t,
            loop_two_threshold=loop2,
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
        self.reset_for_new_discovery()
        self.request_run_discovery.emit(config)

    def _on_run_all_clicked(self) -> None:
        if self._dataset is None or self._dataset.raw_df.empty:
            QMessageBox.warning(
                self,
                "Belum Ada Dataset",
                "Silakan impor file event log XES terlebih dahulu.",
            )
            return

        configs = [
            self.build_current_config(algo)
            for algo, _ in COMPARISON_ALGORITHMS
        ]
        self.reset_for_new_discovery()
        self.request_run_all_discovery.emit(configs)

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

    def trigger_evaluate_all(self) -> None:
        """Public trigger for batch evaluation (invoked from DiscoveryPage or ComparisonPage)."""
        self._on_evaluate_all_clicked()

    def _on_evaluate_all_clicked(self) -> None:
        if self._dataset is None or self._dataset.raw_df.empty or not self._history_by_algo:
            QMessageBox.warning(
                self,
                "Belum Ada Model",
                "Jalankan minimal satu Process Discovery (atau Run All 3 Miners) "
                "terlebih dahulu sebelum evaluasi batch.",
            )
            return
        models = [
            self._history_by_algo[algo][0]
            for algo, _ in COMPARISON_ALGORITHMS
            if algo in self._history_by_algo
        ]
        if not models:
            return
        timeout_sec = int(self.spin_soundness_timeout.value())
        self.reset_evaluation_only("Menjalankan evaluasi batch untuk semua model...")
        self.request_run_all_evaluation.emit(models, timeout_sec)

    def activate_discovery_for_evaluation(self, result: DiscoveryResult) -> None:
        """Ensure UI active model & combo match the model currently queued for evaluation."""
        entry = self._history_by_algo.get(result.config.algorithm)
        cached_eval = entry[1] if entry is not None and entry[0] is result else None
        if self._current_discovery is not result:
            idx = self.combo_algorithm.findData(result.config.algorithm)
            if idx >= 0:
                self.combo_algorithm.setCurrentIndex(idx)
            self._display_discovery_result(result, cached_eval)
        self.reset_evaluation_only(
            f"Sedang mengevaluasi model {result.algorithm_label}..."
        )

    def reset_for_new_discovery(self) -> None:
        """Clear active discovery & evaluation cards before starting new discovery."""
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
        self._history_by_algo.clear()
        self.lbl_run_meta.setText(
            "Model Aktif: Belum ada — Impor file XES lalu jalankan Process Discovery."
        )
        self.lbl_net_summary.setText(
            "Struktur Petri Net: Places: - | Transitions: - | Arcs: - | IM: - | FM: -"
        )
        self.petri_viewer.clear()
        self.reset_evaluation_only()
        self.history_updated.emit({})
        self._sync_controls()

    def _display_discovery_result(
        self,
        result: DiscoveryResult,
        cached_eval: ModelEvaluationResult | None = None,
    ) -> None:
        self._current_discovery = result
        self._current_evaluation = cached_eval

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

        if cached_eval is not None:
            self.set_evaluation_result(cached_eval)
        else:
            self.reset_evaluation_only(
                "Model siap dievaluasi. Klik 'Evaluate Soundness & Quality' untuk memeriksa "
                "soundness dan keempat dimensi kualitas."
            )
            self._sync_controls()

    def activate_cached_model(self, algo: DiscoveryAlgorithm) -> None:
        """Display cached discovery & evaluation result for the chosen algorithm."""
        entry = self._history_by_algo.get(algo)
        if entry is None:
            return
        disc_res, eval_res = entry
        idx = self.combo_algorithm.findData(algo)
        if idx >= 0:
            self.combo_algorithm.setCurrentIndex(idx)
        self._display_discovery_result(disc_res, eval_res)

    def set_discovery_result(self, result: DiscoveryResult) -> None:
        """Display newly discovered Petri net, metadata, cache for comparison, and reset eval."""
        self._history_by_algo[result.config.algorithm] = (result, None)
        self.history_updated.emit(dict(self._history_by_algo))
        self._display_discovery_result(result, None)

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

    def set_evaluation_result(
        self,
        eval_result: ModelEvaluationResult,
        discovery_result: DiscoveryResult | None = None,
    ) -> None:
        """Display F11 Soundness and F12 4 quality metrics."""
        target_disc = discovery_result or self._current_discovery
        if target_disc is not None:
            self._history_by_algo[target_disc.config.algorithm] = (
                target_disc,
                eval_result,
            )
            self.history_updated.emit(dict(self._history_by_algo))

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

    def set_evaluation_failed(
        self,
        err_code: str,
        msg: str,
        discovery_result: DiscoveryResult | None = None,
    ) -> None:
        """Show explicit failure state without reusing previous evaluation values."""
        _ = discovery_result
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
