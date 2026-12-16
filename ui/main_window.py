"""Main window shell and thread orchestrator for Process Mining Studio."""

from __future__ import annotations

import sys
from enum import StrEnum
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pm4py
import PySide6
from PySide6.QtCore import QObject, QThread
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.models import (
    DiscoveryAlgorithm,
    DiscoveryConfig,
    DiscoveryResult,
    LoadedDataset,
    ModelEvaluationResult,
)
from core.petri_net_renderer import find_graphviz_dot
from ui.pages.case_explorer_page import CaseExplorerPage
from ui.pages.comparison_page import ModelComparisonPage
from ui.pages.discovery_page import DiscoveryPage
from ui.pages.filter_page import FilterBuilderPage
from ui.pages.overview_page import OverviewPage
from ui.theme import apply_light_theme
from ui.workers import DiscoveryWorker, EvaluationWorker, ImportWorker


class AppState(StrEnum):
    """Global Application State Machine states."""

    EMPTY_IDLE = "EMPTY_IDLE"
    LOADING_XES = "LOADING_XES"
    DATASET_READY = "DATASET_READY"
    RUNNING_DISCOVERY = "RUNNING_DISCOVERY"
    RUNNING_EVALUATION = "RUNNING_EVALUATION"


class AboutDialog(QDialog):
    """Reproducibility and environment diagnostic information dialog."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("About — Process Mining Studio")
        self.setFixedSize(560, 440)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel("Process Mining Studio")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #0F172A;")
        layout.addWidget(title)

        subtitle = QLabel(
            "General-Purpose Event Log Analytics, Process Discovery & Quality Evaluation (PM4Py)"
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("font-size: 12px; color: #475569;")
        layout.addWidget(subtitle)

        dot_path = find_graphviz_dot()
        graphviz_status = (
            f"Terdeteksi ({dot_path})" if dot_path else "Tidak ditemukan (SVG Fallback)"
        )

        # Diagnostics text
        self.info_text = (
            f"=== Platform & Environment Diagnostics ===\n"
            f"Python Runtime: {sys.version.split()[0]} ({sys.platform})\n"
            f"PM4Py Version: {pm4py.__version__}\n"
            f"Pandas Version: {pd.__version__}\n"
            f"NumPy Version: {np.__version__}\n"
            f"PySide6 (Qt) Version: {PySide6.__version__}\n"
            f"Graphviz (dot): {graphviz_status}\n"
            f"Architecture: 64-bit Offline Engine\n"
            f"Single-Parse In-Memory Cache: Active\n"
            f"Deterministic Sorting (_orig_idx): Enforced\n"
        )

        text_edit = QTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setText(self.info_text)
        text_edit.setFont(QFont("monospace", 11))
        text_edit.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 6px; padding: 8px;"
        )
        layout.addWidget(text_edit)

        btn_layout = QHBoxLayout()
        btn_copy = QPushButton("Salin Info Lingkungan")
        btn_copy.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; "
            "padding: 6px 14px; border-radius: 6px;"
        )
        btn_copy.clicked.connect(self._copy_to_clipboard)
        btn_layout.addWidget(btn_copy)

        btn_close = QPushButton("Tutup")
        btn_close.setStyleSheet(
            "background-color: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1; "
            "padding: 6px 14px; border-radius: 6px;"
        )
        btn_close.clicked.connect(self.accept)
        btn_layout.addWidget(btn_close)

        layout.addLayout(btn_layout)

    def _copy_to_clipboard(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard:
            clipboard.setText(self.info_text)
            QMessageBox.information(self, "Disalin", "Informasi lingkungan disalin ke clipboard.")


class MainWindow(QMainWindow):
    """Primary UI Shell and worker thread orchestrator."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(
            "Process Mining Studio — Event Log Analytics & Process Discovery (PM4Py)"
        )
        self.setMinimumSize(1200, 760)
        self.resize(1380, 860)

        # Internal Session State
        self._state: AppState = AppState.EMPTY_IDLE
        self._dataset: LoadedDataset | None = None

        # Worker & Concurrency management
        self._active_thread: QThread | None = None
        self._active_worker: QObject | None = None
        self._discovery_queue: list[DiscoveryConfig] = []
        self._evaluation_queue: list[tuple[DiscoveryResult, int]] = []
        self._evaluating_discovery: DiscoveryResult | None = None
        self._batch_eval_active: bool = False

        self._init_ui()
        apply_light_theme(self)
        self._apply_state(AppState.EMPTY_IDLE)

    def _init_ui(self) -> None:
        central_widget = QWidget()
        central_widget.setObjectName("centralWidget")
        central_widget.setStyleSheet(
            "QWidget#centralWidget { background-color: #F8FAFC; color: #0F172A; }"
        )
        self.setCentralWidget(central_widget)

        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. Top Header Bar (Height: 56px)
        header_bar = self._create_header_bar()
        root_layout.addWidget(header_bar)

        # 2. Main Body: Sidebar + Stacked Content Pages
        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # Left Sidebar (Width: 230px)
        self.sidebar = self._create_sidebar()
        body_layout.addWidget(self.sidebar)

        # Content Area (QStackedWidget)
        self.stacked_widget = QStackedWidget()
        self.stacked_widget.setObjectName("stackedWidget")
        self.stacked_widget.setStyleSheet(
            "QStackedWidget#stackedWidget { background-color: #F8FAFC; color: #0F172A; }"
        )

        self.page_overview = OverviewPage()
        self.page_discovery = DiscoveryPage()
        self.page_comparison = ModelComparisonPage()
        self.page_case_explorer = CaseExplorerPage()
        self.page_filter_builder = FilterBuilderPage()

        self.stacked_widget.addWidget(self.page_overview)        # Index 0
        self.stacked_widget.addWidget(self.page_discovery)       # Index 1
        self.stacked_widget.addWidget(self.page_comparison)      # Index 2
        self.stacked_widget.addWidget(self.page_case_explorer)   # Index 3
        self.stacked_widget.addWidget(self.page_filter_builder)  # Index 4

        # Wire Drill-Down Navigation Signals to Case Explorer
        self.page_overview.request_case_drilldown.connect(self._handle_drilldown)
        self.page_filter_builder.request_case_drilldown.connect(self._handle_drilldown)

        # Wire Process Discovery, Comparison & Evaluation Signals
        self.page_discovery.request_run_discovery.connect(self._start_discovery)
        self.page_discovery.request_run_all_discovery.connect(self._start_batch_discovery)
        self.page_discovery.request_run_evaluation.connect(self._start_evaluation)
        self.page_discovery.request_run_all_evaluation.connect(self._start_batch_evaluation)
        self.page_discovery.request_open_comparison.connect(lambda: self._navigate_to_page(2))
        self.page_discovery.history_updated.connect(self._sync_comparison_page)
        self.page_comparison.request_view_model.connect(self._on_view_compared_model)
        self.page_comparison.request_evaluate_all.connect(self.page_discovery.trigger_evaluate_all)

        body_layout.addWidget(self.stacked_widget, stretch=1)
        root_layout.addLayout(body_layout, stretch=1)

        # 3. Bottom Status Bar (Height: 32px)
        status_bar = self._create_bottom_status_bar()
        root_layout.addWidget(status_bar)

        self._navigate_to_page(0)

    def _create_header_bar(self) -> QWidget:
        header = QFrame()
        header.setFixedHeight(56)
        header.setStyleSheet(
            "background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0; padding: 0 16px;"
        )
        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(12)

        # Import XES Button
        self.btn_import = QPushButton("Import XES")
        self.btn_import.setStyleSheet(
            "QPushButton { background-color: #2563EB; color: white; font-weight: bold; "
            "padding: 8px 16px; border-radius: 6px; font-size: 13px; } "
            "QPushButton:hover { background-color: #1D4ED8; } "
            "QPushButton:disabled { background-color: #E2E8F0; color: #94A3B8; }"
        )
        self.btn_import.clicked.connect(self._on_import_clicked)
        layout.addWidget(self.btn_import)

        # File Label
        self.lbl_file = QLabel("File: Tidak ada dataset")
        self.lbl_file.setStyleSheet("color: #334155; font-size: 13px; font-weight: 500;")
        layout.addWidget(self.lbl_file)

        # Status Badge
        self.badge_status = QLabel("NO DATASET")
        self.badge_status.setStyleSheet(
            "background-color: #F1F5F9; color: #475569; font-weight: bold; "
            "padding: 4px 10px; border-radius: 4px; font-size: 11px;"
        )
        layout.addWidget(self.badge_status)

        layout.addStretch()

        self.btn_about = QPushButton("About")
        self.btn_about.setStyleSheet(
            "QPushButton { background-color: #F8FAFC; color: #475569; "
            "border: 1px solid #CBD5E1; padding: 8px 12px; border-radius: 6px; font-size: 13px; } "
            "QPushButton:hover { background-color: #F1F5F9; }"
        )
        self.btn_about.clicked.connect(self._on_about_clicked)
        layout.addWidget(self.btn_about)

        return header

    def _create_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setFixedWidth(240)
        sidebar.setStyleSheet(
            "background-color: #F8FAFC; border-right: 1px solid #E2E8F0; padding: 12px 8px;"
        )
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 16, 12, 16)
        layout.setSpacing(4)

        self.nav_buttons: list[QPushButton] = []
        self._nav_buttons_by_index: dict[int, QPushButton] = {}

        btn_style = (
            "QPushButton { text-align: left; padding: 0 12px; border-radius: 6px; "
            "font-size: 13px; color: #334155; border: none; font-weight: 500; } "
            "QPushButton:hover { background-color: #F1F5F9; color: #0F172A; } "
            "QPushButton:checked { background-color: #EFF6FF; color: #1D4ED8; "
            "font-weight: 600; border-left: 3px solid #2563EB; }"
        )

        def _add_section(title_text: str, items: list[tuple[str, int]], top_gap: int) -> None:
            sec_lbl = QLabel(title_text)
            sec_lbl.setStyleSheet(
                f"font-size: 11px; font-weight: 600; color: #64748B; "
                f"padding-left: 12px; margin-top: {top_gap}px; margin-bottom: 4px;"
            )
            layout.addWidget(sec_lbl)
            for text, index in items:
                btn = QPushButton(text)
                btn.setCheckable(True)
                btn.setFixedHeight(36)
                btn.setStyleSheet(btn_style)
                btn.clicked.connect(lambda checked, idx=index: self._navigate_to_page(idx))
                self.nav_buttons.append(btn)
                self._nav_buttons_by_index[index] = btn
                layout.addWidget(btn)

        _add_section(
            "Menu Utama",
            [
                ("Overview && Status Log", 0),
                ("Process Discovery", 1),
                ("Perbandingan 3 Algoritma", 2),
                ("Case Explorer", 3),
                ("Filter Builder (Disco)", 4),
            ],
            top_gap=4,
        )

        layout.addStretch()

        if 0 in self._nav_buttons_by_index:
            self._nav_buttons_by_index[0].setChecked(True)

        return sidebar

    def _create_bottom_status_bar(self) -> QWidget:
        status_bar = QFrame()
        status_bar.setFixedHeight(32)
        status_bar.setStyleSheet(
            "background-color: #FFFFFF; border-top: 1px solid #E2E8F0; padding: 0 16px;"
        )
        layout = QHBoxLayout(status_bar)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(16)

        self.lbl_status = QLabel("Status: Ready (Belum ada dataset)")
        self.lbl_status.setStyleSheet("font-size: 12px; color: #475569;")
        layout.addWidget(self.lbl_status, stretch=2)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(12)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet(
            "QProgressBar { background-color: #E2E8F0; border-radius: 6px; } "
            "QProgressBar::chunk { background-color: #2563EB; border-radius: 6px; }"
        )
        layout.addWidget(self.progress_bar, stretch=3)

        self.lbl_quick_stats = QLabel("Cases: - | Events: -")
        self.lbl_quick_stats.setStyleSheet("font-size: 12px; color: #64748B; font-weight: 500;")
        layout.addWidget(self.lbl_quick_stats)

        return status_bar

    def _navigate_to_page(self, index: int) -> None:
        """Switch active page in stacked widget and update sidebar selection."""
        self.stacked_widget.setCurrentIndex(index)
        for idx, btn in self._nav_buttons_by_index.items():
            btn.setChecked(idx == index)

    def _apply_state(self, new_state: AppState) -> None:
        """Enforce single-active-worker and button states per state machine."""
        self._state = new_state

        if new_state == AppState.EMPTY_IDLE:
            self.badge_status.setText("NO DATASET")
            self.badge_status.setStyleSheet(
                "background-color: #F1F5F9; color: #475569; font-weight: bold; "
                "padding: 4px 10px; border-radius: 4px; font-size: 11px;"
            )
            self.btn_import.setEnabled(True)
            self.page_discovery.set_busy(False)
            self.page_comparison.set_busy(False, has_dataset=False)
            self.progress_bar.setValue(0)
            self.lbl_status.setText("Status: Ready (Belum ada dataset)")
            self.lbl_quick_stats.setText("Cases: - | Events: -")

        elif new_state == AppState.LOADING_XES:
            self.badge_status.setText("LOADING XES...")
            self.badge_status.setStyleSheet(
                "background-color: #EFF6FF; color: #1D4ED8; font-weight: bold; "
                "padding: 4px 10px; border-radius: 4px; font-size: 11px;"
            )
            self.btn_import.setEnabled(False)
            self.page_discovery.set_busy(True)
            self.page_comparison.set_busy(True, has_dataset=self._dataset is not None)

        elif new_state == AppState.DATASET_READY:
            self.badge_status.setText("READY")
            self.badge_status.setStyleSheet(
                "background-color: #DCFCE7; color: #15803D; font-weight: bold; "
                "padding: 4px 10px; border-radius: 4px; font-size: 11px;"
            )
            self.btn_import.setEnabled(True)
            self.page_discovery.set_busy(False)
            self.page_comparison.set_busy(False, has_dataset=self._dataset is not None)
            self.progress_bar.setValue(100)
            self.lbl_status.setText("Status: Dataset berhasil dimuat. Siap dieksplorasi.")

        elif new_state == AppState.RUNNING_DISCOVERY:
            self.badge_status.setText("DISCOVERY...")
            self.badge_status.setStyleSheet(
                "background-color: #EFF6FF; color: #1D4ED8; font-weight: bold; "
                "padding: 4px 10px; border-radius: 4px; font-size: 11px;"
            )
            self.btn_import.setEnabled(False)
            self.page_discovery.set_busy(True)
            self.page_comparison.set_busy(True, has_dataset=self._dataset is not None)

        elif new_state == AppState.RUNNING_EVALUATION:
            self.badge_status.setText("EVALUATING...")
            self.badge_status.setStyleSheet(
                "background-color: #EFF6FF; color: #1D4ED8; font-weight: bold; "
                "padding: 4px 10px; border-radius: 4px; font-size: 11px;"
            )
            self.btn_import.setEnabled(False)
            self.page_discovery.set_busy(True)
            self.page_comparison.set_busy(True, has_dataset=self._dataset is not None)

    def _on_import_clicked(self) -> None:
        """Handle Import XES button click with file picker dialog."""
        if self._active_thread is not None and self._active_thread.isRunning():
            return

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Pilih File Event Log XES (.xes / .xes.gz)",
            "",
            "XES Files (*.xes *.xes.gz);;All Files (*)",
        )
        if not file_path:
            return

        self._start_import(file_path)

    def _start_import(self, file_path: str) -> None:
        """Start asynchronous import in background QThread."""
        self._apply_state(AppState.LOADING_XES)
        self.lbl_file.setText(f"File: {Path(file_path).name}")

        self._active_thread = QThread()
        self._active_worker = ImportWorker(file_path)
        self._active_worker.moveToThread(self._active_thread)

        # Connect signals
        self._active_thread.started.connect(self._active_worker.run)
        self._active_worker.progress_updated.connect(self._on_worker_progress)
        self._active_worker.import_succeeded.connect(self._on_import_succeeded)
        self._active_worker.import_failed.connect(self._on_import_failed)

        # Thread lifecycle cleanup
        self._active_worker.import_succeeded.connect(self._active_thread.quit)
        self._active_worker.import_failed.connect(self._active_thread.quit)
        self._active_thread.finished.connect(self._cleanup_active_thread)

        self._active_thread.start()

    def _on_worker_progress(self, percent: int, msg: str) -> None:
        self.progress_bar.setValue(percent)
        self.lbl_status.setText(f"Status: {msg}")

    def _on_import_succeeded(self, dataset: LoadedDataset) -> None:
        """Handle successful import: update session state and populate Overview."""
        self._dataset = dataset
        self.lbl_file.setText(f"File: {dataset.overview.dataset_filename}")

        # Populate Overview, Discovery, Case Explorer, and Filter Builder
        self.page_overview.load_dataset(dataset)
        self.page_discovery.set_dataset(dataset)
        self.page_case_explorer.set_dataset(dataset)
        self.page_filter_builder.set_dataset(dataset)

        # Update status bar stats
        ov = dataset.overview
        unique_acts = (
            ov.unique_activities if ov.unique_activities > 0 else len(dataset.activity_freq_df)
        )
        self.lbl_quick_stats.setText(
            f"Cases: {ov.total_cases:,} | Events: {ov.total_events:,} | Acts: {unique_acts:,}"
        )

        # Navigate to Overview page
        self._navigate_to_page(0)
        self._apply_state(AppState.DATASET_READY)

    def _on_import_failed(self, err_code: str, user_msg: str) -> None:
        """Handle import failure with friendly error dialog."""
        QMessageBox.critical(
            self,
            f"Gagal Mengimpor ({err_code})",
            f"Terjadi kesalahan saat memproses file event log:\n\n{user_msg}",
        )
        if self._dataset is not None:
            self._apply_state(AppState.DATASET_READY)
        else:
            self.lbl_file.setText("File: Tidak ada dataset")
            self._apply_state(AppState.EMPTY_IDLE)

    def _start_batch_discovery(self, configs: list[DiscoveryConfig]) -> None:
        """Queue and execute multiple discovery configs sequentially."""
        if self._dataset is None or not configs:
            return
        if self._active_thread is not None and self._active_thread.isRunning():
            return
        self._discovery_queue = list(configs[1:])
        self._start_discovery(configs[0])

    def _start_discovery(self, config: DiscoveryConfig) -> None:
        """Start asynchronous Stage 2 process discovery in background QThread."""
        if self._dataset is None:
            return
        if self._active_thread is not None and self._active_thread.isRunning():
            return

        self._apply_state(AppState.RUNNING_DISCOVERY)

        self._active_thread = QThread()
        self._active_worker = DiscoveryWorker(self._dataset, config)
        self._active_worker.moveToThread(self._active_thread)

        self._active_thread.started.connect(self._active_worker.run)
        self._active_worker.progress_updated.connect(self._on_worker_progress)
        self._active_worker.discovery_succeeded.connect(self._on_discovery_succeeded)
        self._active_worker.discovery_failed.connect(self._on_discovery_failed)

        self._active_worker.discovery_succeeded.connect(self._active_thread.quit)
        self._active_worker.discovery_failed.connect(self._active_thread.quit)
        self._active_thread.finished.connect(self._cleanup_active_thread)

        self._active_thread.start()

    def _on_discovery_succeeded(self, result: DiscoveryResult) -> None:
        """Display process discovery result and restore ready state."""
        self.page_discovery.set_discovery_result(result)
        self._apply_state(AppState.DATASET_READY)
        self.lbl_status.setText(
            f"Status: Discovery {result.algorithm_label} selesai "
            f"({result.discovery_time_sec:.3f} dtk)."
        )

    def _on_discovery_failed(self, err_code: str, user_msg: str) -> None:
        """Clear stale discovery outputs and display failure dialog."""
        self._discovery_queue.clear()
        self._evaluation_queue.clear()
        self._evaluating_discovery = None
        self._batch_eval_active = False
        self.page_discovery.set_discovery_failed(err_code, user_msg)
        QMessageBox.critical(
            self,
            f"Gagal Process Discovery ({err_code})",
            f"Terjadi kesalahan saat menjalankan process discovery:\n\n{user_msg}",
        )
        self._apply_state(AppState.DATASET_READY)
        self.lbl_status.setText(f"Status: Process discovery gagal ({err_code}).")

    def _start_batch_evaluation(
        self, models: list[DiscoveryResult], timeout_sec: int
    ) -> None:
        """Queue and execute soundness & quality evaluation sequentially across models."""
        if self._dataset is None or not models:
            return
        if self._active_thread is not None and self._active_thread.isRunning():
            return
        self._evaluation_queue = [(model, timeout_sec) for model in models[1:]]
        self._batch_eval_active = True
        self._start_evaluation(models[0], timeout_sec)

    def _start_evaluation(self, discovery_result: DiscoveryResult, timeout_sec: int) -> None:
        """Start asynchronous soundness & quality evaluation in background QThread."""
        if self._dataset is None:
            return
        if self._active_thread is not None and self._active_thread.isRunning():
            return

        self._evaluating_discovery = discovery_result
        self.page_discovery.activate_discovery_for_evaluation(discovery_result)
        self._apply_state(AppState.RUNNING_EVALUATION)

        self._active_thread = QThread()
        self._active_worker = EvaluationWorker(
            self._dataset,
            discovery_result,
            soundness_timeout_sec=float(timeout_sec),
        )
        self._active_worker.moveToThread(self._active_thread)

        self._active_thread.started.connect(self._active_worker.run)
        self._active_worker.progress_updated.connect(self._on_worker_progress)
        self._active_worker.evaluation_succeeded.connect(self._on_evaluation_succeeded)
        self._active_worker.evaluation_failed.connect(self._on_evaluation_failed)

        self._active_worker.evaluation_succeeded.connect(self._active_thread.quit)
        self._active_worker.evaluation_failed.connect(self._active_thread.quit)
        self._active_thread.finished.connect(self._cleanup_active_thread)

        self._active_thread.start()

    def _on_evaluation_succeeded(self, eval_result: ModelEvaluationResult) -> None:
        """Display Stage 2 soundness and 4 quality metrics."""
        evaluated = self._evaluating_discovery
        self._evaluating_discovery = None
        self.page_discovery.set_evaluation_result(
            eval_result, discovery_result=evaluated
        )
        if self._evaluation_queue and self._dataset is not None:
            algo_name = evaluated.algorithm_label if evaluated is not None else "Model"
            self.lbl_status.setText(
                f"Status: Evaluasi {algo_name} selesai "
                f"({eval_result.total_eval_time_sec:.2f} dtk); "
                f"melanjutkan ({len(self._evaluation_queue)} model tersisa)..."
            )
            return

        if self._batch_eval_active:
            self._batch_eval_active = False
            self._navigate_to_page(2)

        self._apply_state(AppState.DATASET_READY)
        self.lbl_status.setText(
            f"Status: Evaluasi soundness & kualitas model selesai "
            f"({eval_result.total_eval_time_sec:.2f} dtk)."
        )

    def _on_evaluation_failed(self, err_code: str, user_msg: str) -> None:
        """Clear stale evaluation values and show informative error message."""
        evaluated = self._evaluating_discovery
        self._evaluating_discovery = None
        self._evaluation_queue.clear()
        self._batch_eval_active = False
        self.page_discovery.set_evaluation_failed(
            err_code, user_msg, discovery_result=evaluated
        )
        QMessageBox.critical(
            self,
            f"Gagal Evaluasi Model ({err_code})",
            f"Terjadi kesalahan saat mengevaluasi soundness/kualitas model:\n\n{user_msg}",
        )
        self._apply_state(AppState.DATASET_READY)
        self.lbl_status.setText(f"Status: Evaluasi model gagal ({err_code}).")

    def _sync_comparison_page(
        self,
        history: dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]],
    ) -> None:
        is_busy = self._state in (
            AppState.LOADING_XES,
            AppState.RUNNING_DISCOVERY,
            AppState.RUNNING_EVALUATION,
        )
        self.page_comparison.set_history(
            history,
            has_dataset=self._dataset is not None,
            is_busy=is_busy,
        )

    def _on_view_compared_model(self, algo: DiscoveryAlgorithm) -> None:
        """Activate a cached model on DiscoveryPage and switch view there."""
        self.page_discovery.activate_cached_model(algo)
        self._navigate_to_page(1)

    def _handle_drilldown(
        self, case_id: str, context_label: str, evidence_indices: Any
    ) -> None:
        """Route 1-click drilldown directly to Case Explorer."""
        self._navigate_to_page(3)  # Switch to Case Explorer
        indices_set: set[int] | None = None
        if evidence_indices:
            indices_set = set(evidence_indices)
        self.page_case_explorer.load_case_with_evidence(
            case_id, context_label=context_label, highlight_indices=indices_set
        )

    def _on_about_clicked(self) -> None:
        """Show About / Environment diagnostics dialog."""
        dlg = AboutDialog(self)
        dlg.exec()

    def _cleanup_active_thread(self) -> None:
        """Clean up finished worker and thread, then start any queued discovery job."""
        if self._active_worker:
            self._active_worker.deleteLater()
            self._active_worker = None
        if self._active_thread:
            self._active_thread.deleteLater()
            self._active_thread = None
        if self._discovery_queue and self._dataset is not None:
            next_cfg = self._discovery_queue.pop(0)
            self._start_discovery(next_cfg)
        elif self._evaluation_queue and self._dataset is not None:
            next_disc, next_timeout = self._evaluation_queue.pop(0)
            self._start_evaluation(next_disc, next_timeout)

    def closeEvent(self, event: Any) -> None:
        """Ensure clean thread termination on application window close."""
        self._discovery_queue.clear()
        self._evaluation_queue.clear()
        self._evaluating_discovery = None
        self._batch_eval_active = False
        if self._active_worker is not None and hasattr(self._active_worker, "cancel"):
            self._active_worker.cancel()
        if self._active_thread is not None and self._active_thread.isRunning():
            self._active_thread.requestInterruption()
            self._active_thread.quit()
            self._active_thread.wait(5000)
        event.accept()
