"""Dedicated page for comparing Alpha, Heuristics, and Inductive Miner models."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.exporter import (
    COMPARISON_ALGORITHMS,
    build_comparison_table_data,
    export_discovery_comparison_csv,
)
from core.models import DiscoveryAlgorithm, DiscoveryResult, ModelEvaluationResult

_COMPARISON_ROWS: tuple[str, ...] = (
    "Parameter",
    "Places",
    "Total Transitions",
    "Visible Transitions",
    "Silent Transitions (τ)",
    "Arcs",
    "Initial Marking (IM)",
    "Final Marking (FM)",
    "Waktu Discovery",
    "Soundness",
    "Fitness",
    "Precision",
    "Generalization",
    "Simplicity",
)


class ModelComparisonPage(QWidget):
    """Dedicated page comparing Petri net structure, soundness, and 4 quality metrics."""

    request_view_model = Signal(object)  # DiscoveryAlgorithm
    request_evaluate_all = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._history_by_algo: dict[
            DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]
        ] = {}
        self._has_dataset: bool = False
        self._is_busy: bool = False

        self._init_ui()
        self._sync_controls()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(10)

        # Header
        title_lbl = QLabel("Perbandingan 3 Algoritma Process Discovery")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 600; color: #0F172A;")
        main_layout.addWidget(title_lbl)

        desc_lbl = QLabel(
            "Bandingkan struktur Petri net (places, transitions, arcs, IM/FM), status soundness, "
            "dan keempat dimensi kualitas antara Alpha Miner, Heuristics Miner, dan Inductive "
            "Miner pada event log evaluasi yang konsisten."
        )
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("font-size: 13px; color: #475569;")
        main_layout.addWidget(desc_lbl)

        # Action Toolbar Card
        toolbar_card = QFrame()
        toolbar_card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 8px; }"
        )
        toolbar_layout = QHBoxLayout(toolbar_card)
        toolbar_layout.setContentsMargins(12, 8, 12, 8)
        toolbar_layout.setSpacing(8)

        lbl_switch = QLabel("Lihat Model di Process Discovery:")
        lbl_switch.setStyleSheet(
            "font-size: 12px; font-weight: 600; color: #334155; border: none;"
        )
        toolbar_layout.addWidget(lbl_switch)

        self._switch_buttons: dict[DiscoveryAlgorithm, QPushButton] = {}
        switch_style = (
            "QPushButton { background-color: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 6px; padding: 6px 12px; font-size: 12px; font-weight: 600; } "
            "QPushButton:hover { background-color: #E2E8F0; border-color: #94A3B8; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        for algo_enum, algo_label in COMPARISON_ALGORITHMS:
            btn = QPushButton(algo_label)
            btn.setStyleSheet(switch_style)
            btn.setEnabled(False)
            btn.setToolTip(f"Buka visualisasi Petri net {algo_label} di halaman Process Discovery.")
            btn.clicked.connect(
                lambda _checked=False, a=algo_enum: self.request_view_model.emit(a)
            )
            self._switch_buttons[algo_enum] = btn
            toolbar_layout.addWidget(btn)

        toolbar_layout.addStretch()

        self.btn_evaluate_all = QPushButton("Evaluate All Models")
        self.btn_evaluate_all.setToolTip(
            "Jalankan evaluasi Soundness + Fitness + Precision + Generalization + Simplicity "
            "untuk semua model yang sudah ditemukan."
        )
        self.btn_evaluate_all.setStyleSheet(
            "QPushButton { background-color: #EEF2FF; color: #3730A3; font-weight: 600; "
            "border: 1px solid #C7D2FE; padding: 6px 14px; border-radius: 6px; font-size: 12px; } "
            "QPushButton:hover { background-color: #E0E7FF; border-color: #A5B4FC; } "
            "QPushButton:disabled { background-color: #F8FAFC; color: #94A3B8; "
            "border-color: #E2E8F0; }"
        )
        self.btn_evaluate_all.clicked.connect(self.request_evaluate_all.emit)
        toolbar_layout.addWidget(self.btn_evaluate_all)

        self.btn_export_comparison = QPushButton("Export Tabel CSV")
        self.btn_export_comparison.setEnabled(False)
        self.btn_export_comparison.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 6px; padding: 6px 14px; font-size: 12px; font-weight: 600; } "
            "QPushButton:hover { background-color: #F1F5F9; border-color: #94A3B8; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        self.btn_export_comparison.clicked.connect(self._on_export_comparison_clicked)
        toolbar_layout.addWidget(self.btn_export_comparison)

        main_layout.addWidget(toolbar_card)

        # Scope consistency banner
        self.lbl_comp_scope = QLabel("Belum ada model pada tabel perbandingan.")
        self.lbl_comp_scope.setWordWrap(True)
        self.lbl_comp_scope.setStyleSheet(
            "font-size: 12px; color: #475569; background-color: #FFFFFF; "
            "border: 1px solid #E2E8F0; border-radius: 6px; padding: 8px 10px;"
        )
        main_layout.addWidget(self.lbl_comp_scope)

        # Full-width Comparison Table
        self.comparison_table = QTableWidget(len(_COMPARISON_ROWS), len(COMPARISON_ALGORITHMS))
        self.comparison_table.setHorizontalHeaderLabels(
            [label for _, label in COMPARISON_ALGORITHMS]
        )
        self.comparison_table.setVerticalHeaderLabels(list(_COMPARISON_ROWS))
        self.comparison_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.comparison_table.setAlternatingRowColors(True)
        self.comparison_table.setWordWrap(True)
        self.comparison_table.setStyleSheet(
            "QTableWidget { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 8px; gridline-color: #E2E8F0; }"
        )
        self.comparison_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.comparison_table.verticalHeader().setMinimumSectionSize(28)
        self.comparison_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        main_layout.addWidget(self.comparison_table, stretch=3)

        # Diagnostics / Failure Reason Notes
        lbl_notes_hdr = QLabel("Keterangan Status Soundness & Metrik Gagal (N/A):")
        lbl_notes_hdr.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        main_layout.addWidget(lbl_notes_hdr)

        self.txt_comparison_notes = QTextEdit()
        self.txt_comparison_notes.setReadOnly(True)
        self.txt_comparison_notes.setMinimumHeight(88)
        self.txt_comparison_notes.setMaximumHeight(150)
        self.txt_comparison_notes.setStyleSheet(
            "QTextEdit { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 6px; color: #334155; font-size: 12px; padding: 8px; }"
        )
        self.txt_comparison_notes.setPlainText("Belum ada hasil evaluasi.")
        main_layout.addWidget(self.txt_comparison_notes, stretch=1)

        self._refresh_table()

    def set_history(
        self,
        history: dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]],
        *,
        has_dataset: bool = True,
        is_busy: bool = False,
    ) -> None:
        """Update cached model & evaluation history and refresh comparison view."""
        self._history_by_algo = dict(history)
        self._has_dataset = has_dataset
        self._is_busy = is_busy
        self._refresh_table()
        self._sync_controls()

    def set_busy(self, is_busy: bool, has_dataset: bool = True) -> None:
        """Disable/enable comparison actions while background discovery/eval runs."""
        self._is_busy = is_busy
        self._has_dataset = has_dataset
        self._sync_controls()

    def clear(self) -> None:
        """Clear comparison history and reset UI widgets."""
        self._history_by_algo.clear()
        self._refresh_table()
        self._sync_controls()

    def _sync_controls(self) -> None:
        has_models = bool(self._history_by_algo)
        self.btn_evaluate_all.setEnabled(self._has_dataset and has_models and not self._is_busy)
        self.btn_export_comparison.setEnabled(has_models and not self._is_busy)
        for algo_enum, btn in self._switch_buttons.items():
            btn.setEnabled(algo_enum in self._history_by_algo and not self._is_busy)

    def _refresh_table(self) -> None:
        rows, notes, scope_consistent, scope_summary = build_comparison_table_data(
            self._history_by_algo
        )
        for row_idx, (_param_name, col_values) in enumerate(rows):
            for col_idx, val_text in enumerate(col_values):
                item = QTableWidgetItem(val_text)
                item.setToolTip(val_text)

                is_na = val_text.startswith("N/A")
                if row_idx in (1, 2, 3, 4, 5, 8) or (row_idx in (10, 11, 12, 13) and not is_na):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                else:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                    )

                if row_idx == 9:
                    font = item.font()
                    if val_text == "Sound":
                        item.setBackground(QColor("#DCFCE7"))
                        item.setForeground(QColor("#15803D"))
                        font.setBold(True)
                    elif val_text.startswith("Not Sound"):
                        item.setBackground(QColor("#FEE2E2"))
                        item.setForeground(QColor("#B91C1C"))
                        font.setBold(True)
                    elif is_na:
                        item.setBackground(QColor("#FEF3C7"))
                        item.setForeground(QColor("#B45309"))
                        font.setBold(True)
                    item.setFont(font)
                elif row_idx in (10, 11, 12, 13) and is_na:
                    font = item.font()
                    item.setBackground(QColor("#FEF3C7"))
                    item.setForeground(QColor("#B45309"))
                    font.setBold(True)
                    item.setFont(font)

                self.comparison_table.setItem(row_idx, col_idx, item)

        if not self._history_by_algo:
            self.lbl_comp_scope.setText("Belum ada model pada tabel perbandingan.")
            self.lbl_comp_scope.setStyleSheet(
                "font-size: 12px; color: #475569; background-color: #FFFFFF; "
                "border: 1px solid #E2E8F0; border-radius: 6px; padding: 8px 10px;"
            )
            self.txt_comparison_notes.setPlainText("Belum ada hasil evaluasi.")
            return

        self.lbl_comp_scope.setText(scope_summary)
        if scope_consistent:
            self.lbl_comp_scope.setStyleSheet(
                "font-size: 12px; color: #1E40AF; background-color: #EFF6FF; "
                "border: 1px solid #BFDBFE; border-radius: 6px; padding: 8px 10px;"
            )
        else:
            self.lbl_comp_scope.setStyleSheet(
                "font-size: 12px; color: #B45309; background-color: #FFFBEB; "
                "border: 1px solid #FDE68A; border-radius: 6px; padding: 8px 10px;"
            )

        if notes:
            self.txt_comparison_notes.setPlainText("\n".join(notes))
        else:
            any_evaluated = any(ev is not None for _, ev in self._history_by_algo.values())
            self.txt_comparison_notes.setPlainText(
                "Semua model yang dievaluasi berstatus Sound dan keempat metrik berhasil dihitung."
                if any_evaluated
                else (
                    "Model sudah ditemukan; klik 'Evaluate All Models' untuk mengevaluasi "
                    "ketiga algoritma."
                )
            )

    def _on_export_comparison_clicked(self) -> None:
        if not self._history_by_algo:
            QMessageBox.warning(
                self,
                "Belum Ada Perbandingan",
                "Jalankan minimal satu Process Discovery sebelum mengekspor tabel perbandingan.",
            )
            return

        first_disc = next(iter(self._history_by_algo.values()))[0]
        ds_stem = Path(first_disc.dataset_filename).stem
        default_name = f"perbandingan_3_algoritma_{ds_stem}.csv"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Simpan Tabel Perbandingan 3 Algoritma (CSV)",
            default_name,
            "CSV Files (*.csv);;All Files (*)",
        )
        if not out_path:
            return

        try:
            saved = export_discovery_comparison_csv(self._history_by_algo, Path(out_path))
            QMessageBox.information(
                self,
                "Ekspor Berhasil",
                f"Tabel perbandingan berhasil disimpan ke:\n{saved}",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Gagal Ekspor Tabel",
                f"Gagal menyimpan tabel perbandingan CSV:\n\n{exc}",
            )
