"""Tests for Section C: multi-model evaluation, Soundness/N/A diagnostics, and CSV comparison."""

from __future__ import annotations

import csv
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ui.main_window as main_window_mod
from core.discovery import prepare_pm4py_event_dataframe, run_process_discovery
from core.evaluator import evaluate_model_quality
from core.exporter import build_comparison_table_data, export_discovery_comparison_csv
from core.models import (
    DiscoveryAlgorithm,
    DiscoveryConfig,
    DiscoveryResult,
    LoadedDataset,
    ModelEvaluationResult,
    SoundnessStatus,
)
from tests.conftest import make_dataset_from_records, make_record
from ui.main_window import MainWindow
from ui.pages.comparison_page import ModelComparisonPage
from ui.pages.discovery_page import DiscoveryPage


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_section_c_dataset() -> LoadedDataset:
    records = [
        # Variant 1 (2x): A -> B -> C
        make_record(1, "C1", "A_SUBMITTED", "2024-01-01T08:00:00Z"),
        make_record(2, "C1", "A_APPROVED", "2024-01-01T09:00:00Z"),
        make_record(3, "C1", "A_ACTIVATED", "2024-01-01T10:00:00Z"),
        make_record(4, "C2", "A_SUBMITTED", "2024-01-02T08:00:00Z"),
        make_record(5, "C2", "A_APPROVED", "2024-01-02T09:00:00Z"),
        make_record(6, "C2", "A_ACTIVATED", "2024-01-02T10:00:00Z"),
        # Variant 2 (2x): A -> D
        make_record(7, "C3", "A_SUBMITTED", "2024-01-03T08:00:00Z"),
        make_record(8, "C3", "A_DECLINED", "2024-01-03T09:00:00Z"),
        make_record(9, "C4", "A_SUBMITTED", "2024-01-04T08:00:00Z"),
        make_record(10, "C4", "A_DECLINED", "2024-01-04T09:00:00Z"),
    ]
    return make_dataset_from_records(records, dataset_name="BPIC2012_A.xes")


@pytest.fixture(scope="module")
def section_c_bundle() -> tuple[
    LoadedDataset,
    dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult]],
]:
    ds = _make_section_c_dataset()
    algos = (
        DiscoveryAlgorithm.ALPHA_MINER,
        DiscoveryAlgorithm.HEURISTICS_MINER,
        DiscoveryAlgorithm.INDUCTIVE_MINER,
    )
    history: dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult]] = {}
    eval_df, *_ = prepare_pm4py_event_dataframe(ds, DiscoveryConfig(algorithm=algos[0]))
    for algo in algos:
        disc = run_process_discovery(ds, DiscoveryConfig(algorithm=algo), render=False)
        ev = evaluate_model_quality(
            eval_df=eval_df,
            net=disc.net,
            initial_marking=disc.initial_marking,
            final_marking=disc.final_marking,
            soundness_timeout_sec=10.0,
        )
        history[algo] = (disc, ev)
    return ds, history


def test_section_c_three_miners_comparison_data_and_csv_export(
    tmp_path: Path,
    section_c_bundle: tuple[
        LoadedDataset,
        dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult]],
    ],
) -> None:
    """All 3 miners evaluate consistently on the same log and export cleanly to CSV."""
    _ds, raw_history = section_c_bundle
    history: dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]] = {
        algo: (disc, ev) for algo, (disc, ev) in raw_history.items()
    }

    rows, notes, scope_consistent, scope_summary = build_comparison_table_data(history)
    assert len(rows) == 14
    assert [name for name, _ in rows[-5:]] == [
        "Soundness",
        "Fitness",
        "Precision",
        "Generalization",
        "Simplicity",
    ]
    assert scope_consistent is True
    assert "BPIC2012_A.xes" in scope_summary
    assert isinstance(notes, list)

    out_csv = tmp_path / "perbandingan_3_algoritma.csv"
    saved_path = export_discovery_comparison_csv(history, out_csv)
    assert saved_path.exists()

    with saved_path.open("r", encoding="utf-8-sig", newline="") as fh:
        parsed = list(csv.reader(fh))

    assert parsed[0] == ["Parameter", "Alpha Miner", "Heuristics Miner", "Inductive Miner"]
    row_names = [r[0] for r in parsed[1:] if r]
    for expected in ("Soundness", "Fitness", "Precision", "Generalization", "Simplicity"):
        assert expected in row_names


def test_comparison_table_includes_not_sound_na_reason_and_scope_warning(
    tmp_path: Path,
    section_c_bundle: tuple[
        LoadedDataset,
        dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult]],
    ],
) -> None:
    """Not-sound diagnostics, failed metric reasons, and scope mismatches are surfaced."""
    _ds, raw_history = section_c_bundle
    alpha_disc, alpha_ev = raw_history[DiscoveryAlgorithm.ALPHA_MINER]
    heu_disc, heu_ev = raw_history[DiscoveryAlgorithm.HEURISTICS_MINER]
    ind_disc, ind_ev = raw_history[DiscoveryAlgorithm.INDUCTIVE_MINER]

    alpha_ev_mod = replace(
        alpha_ev,
        soundness=replace(
            alpha_ev.soundness,
            status=SoundnessStatus.NOT_SOUND,
            summary_text="Model tidak sound (deadlocks=1)",
            error_reason="Deadlock pada transisi akhir",
        ),
        precision=replace(
            alpha_ev.precision,
            value=None,
            error_reason="ETConformance timeout pada model non-sound",
        ),
    )
    heu_disc_mismatch = replace(heu_disc, evaluated_cases=2, subset_label="Top 2 cases")

    history: dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult | None]] = {
        DiscoveryAlgorithm.ALPHA_MINER: (alpha_disc, alpha_ev_mod),
        DiscoveryAlgorithm.HEURISTICS_MINER: (heu_disc_mismatch, heu_ev),
        DiscoveryAlgorithm.INDUCTIVE_MINER: (ind_disc, ind_ev),
    }

    rows, notes, scope_consistent, scope_summary = build_comparison_table_data(history)
    row_map = dict(rows)

    assert "Not Sound" in row_map["Soundness"][0]
    assert "Model tidak sound (deadlocks=1)" in row_map["Soundness"][0]
    assert "N/A" in row_map["Precision"][0]
    assert "ETConformance timeout" in row_map["Precision"][0]
    assert scope_consistent is False
    assert "Peringatan" in scope_summary or "berbeda" in scope_summary.lower()
    assert any("Alpha Miner" in n and "Not Sound" in n for n in notes)
    assert any("Deadlock pada transisi akhir" in n for n in notes)
    assert any("Alpha Miner" in n and "Precision" in n for n in notes)

    out_csv = tmp_path / "comparison_notes.csv"
    export_discovery_comparison_csv(history, out_csv)
    csv_text = out_csv.read_text(encoding="utf-8-sig")
    assert "Not Sound" in csv_text
    assert "ETConformance timeout" in csv_text


def test_discovery_page_section_c_ui_diagnostics_and_evaluate_all_signal(
    section_c_bundle: tuple[
        LoadedDataset,
        dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult]],
    ],
) -> None:
    """ComparisonPage displays Sound/Not Sound/N/A highlights, notes, and Evaluate All emits."""
    _get_qapp()
    ds, raw_history = section_c_bundle

    page = DiscoveryPage()
    comp_page = ModelComparisonPage()
    page.history_updated.connect(lambda h: comp_page.set_history(h, has_dataset=True))
    comp_page.request_evaluate_all.connect(page.trigger_evaluate_all)

    page.set_dataset(ds)

    for algo in (
        DiscoveryAlgorithm.ALPHA_MINER,
        DiscoveryAlgorithm.HEURISTICS_MINER,
        DiscoveryAlgorithm.INDUCTIVE_MINER,
    ):
        disc, _ = raw_history[algo]
        page.set_discovery_result(disc)

    assert page.btn_evaluate_all.isEnabled()
    assert page.btn_open_comparison.isEnabled()
    assert comp_page.btn_evaluate_all.isEnabled()
    assert comp_page.btn_export_comparison.isEnabled()

    emitted: list[tuple[list[DiscoveryResult], int]] = []
    page.request_run_all_evaluation.connect(
        lambda models, timeout: emitted.append((list(models), int(timeout)))
    )
    comp_page.btn_evaluate_all.click()
    assert len(emitted) == 1
    assert [m.config.algorithm for m in emitted[0][0]] == [
        DiscoveryAlgorithm.ALPHA_MINER,
        DiscoveryAlgorithm.HEURISTICS_MINER,
        DiscoveryAlgorithm.INDUCTIVE_MINER,
    ]

    alpha_disc, alpha_ev = raw_history[DiscoveryAlgorithm.ALPHA_MINER]
    heu_disc, heu_ev = raw_history[DiscoveryAlgorithm.HEURISTICS_MINER]
    ind_disc, ind_ev = raw_history[DiscoveryAlgorithm.INDUCTIVE_MINER]

    alpha_ev_not_sound = replace(
        alpha_ev,
        soundness=replace(
            alpha_ev.soundness,
            status=SoundnessStatus.NOT_SOUND,
            summary_text="Tidak bounded",
            error_reason="Terdapat deadlock",
        ),
        generalization=replace(
            alpha_ev.generalization,
            value=None,
            error_reason="Generalization gagal dihitung",
        ),
    )

    page.set_evaluation_result(alpha_ev_not_sound, discovery_result=alpha_disc)
    page.set_evaluation_result(heu_ev, discovery_result=heu_disc)
    page.set_evaluation_result(ind_ev, discovery_result=ind_disc)

    sound_item = comp_page.comparison_table.item(9, 0)
    assert sound_item is not None
    assert "Not Sound" in sound_item.text()
    assert sound_item.foreground().color().name().lower() == "#b91c1c"

    gen_item = comp_page.comparison_table.item(12, 0)
    assert gen_item is not None
    assert "N/A" in gen_item.text()
    assert gen_item.foreground().color().name().lower() == "#b45309"
    assert gen_item.textAlignment() == int(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )

    notes_text = comp_page.txt_comparison_notes.toPlainText()
    assert "Terdapat deadlock" in notes_text
    assert "Generalization gagal dihitung" in notes_text
    assert "BPIC2012_A.xes" in comp_page.lbl_comp_scope.text()


def test_main_window_batch_evaluation_attributes_each_model_and_switches_tab(
    monkeypatch: pytest.MonkeyPatch,
    section_c_bundle: tuple[
        LoadedDataset,
        dict[DiscoveryAlgorithm, tuple[DiscoveryResult, ModelEvaluationResult]],
    ],
) -> None:
    """MainWindow sequential batch evaluation saves each result under the evaluated algorithm."""
    _get_qapp()
    ds, raw_history = section_c_bundle

    win = MainWindow()
    win._dataset = ds
    win.page_discovery.set_dataset(ds)

    models_in_order: list[DiscoveryResult] = []
    expected_evals: dict[DiscoveryAlgorithm, ModelEvaluationResult] = {}
    for algo in (DiscoveryAlgorithm.ALPHA_MINER, DiscoveryAlgorithm.INDUCTIVE_MINER):
        disc, ev = raw_history[algo]
        eval_sec = 1.23 if algo == DiscoveryAlgorithm.ALPHA_MINER else 4.56
        ev_distinct = replace(ev, total_eval_time_sec=eval_sec)
        win.page_discovery.set_discovery_result(disc)
        models_in_order.append(disc)
        expected_evals[algo] = ev_distinct

    class FakeEvalWorker(QObject):
        progress_updated = Signal(int, str)
        evaluation_succeeded = Signal(object)
        evaluation_failed = Signal(str, str)

        def __init__(
            self,
            dataset: LoadedDataset,
            discovery_result: DiscoveryResult,
            soundness_timeout_sec: float | None = 20.0,
            parent: Any = None,
        ) -> None:
            super().__init__(parent)
            _ = (dataset, soundness_timeout_sec)
            self.discovery_result = discovery_result

        def cancel(self) -> None:
            return

        def run(self) -> None:
            self.evaluation_succeeded.emit(expected_evals[self.discovery_result.config.algorithm])

    monkeypatch.setattr(main_window_mod, "EvaluationWorker", FakeEvalWorker)

    win._start_batch_evaluation(models_in_order, 15)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if (
            not win._evaluation_queue
            and not win._batch_eval_active
            and win._active_thread is None
        ):
            break
        QTest.qWait(15)

    assert not win._evaluation_queue
    assert not win._batch_eval_active
    assert win._active_thread is None
    assert win.stacked_widget.currentIndex() == 2

    comp_sound_item = win.page_comparison.comparison_table.item(9, 0)
    assert comp_sound_item is not None and comp_sound_item.text() != "-"

    alpha_entry = win.page_discovery._history_by_algo[DiscoveryAlgorithm.ALPHA_MINER]
    ind_entry = win.page_discovery._history_by_algo[DiscoveryAlgorithm.INDUCTIVE_MINER]
    assert alpha_entry[1] is not None
    assert ind_entry[1] is not None
    assert alpha_entry[1].total_eval_time_sec == pytest.approx(1.23)
    assert ind_entry[1].total_eval_time_sec == pytest.approx(4.56)

    win.close()
