"""QThread workers for background XES import and analytics execution."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from core.analyzers import (
    analyze_exercise_11_7,
    analyze_exercise_11_15,
    analyze_exercise_11_18,
    analyze_exercise_11_22,
)
from core.discovery import prepare_pm4py_event_dataframe, run_process_discovery
from core.evaluator import evaluate_model_quality
from core.metrics import build_loaded_dataset
from core.models import (
    AnalysisResult,
    BPICAnalyzerError,
    DiscoveryConfig,
    DiscoveryResult,
    LoadedDataset,
    MissingOptionalAttributeError,
)


class ImportWorker(QObject):
    """Background worker for loading and pre-computing event logs in a separate QThread."""

    progress_updated = Signal(int, str)
    import_succeeded = Signal(object)
    import_failed = Signal(str, str)

    def __init__(self, file_path: str | Path, parent: Any = None) -> None:
        super().__init__(parent)
        self.file_path = Path(file_path)
        self._is_cancelled: bool = False

    def cancel(self) -> None:
        """Request worker cancellation."""
        self._is_cancelled = True

    def run(self) -> None:
        """Execute parsing and metrics pre-calculation."""
        try:
            if self._is_cancelled:
                return

            self.progress_updated.emit(10, f"Membuka file {self.file_path.name}...")
            if self._is_cancelled:
                return

            self.progress_updated.emit(35, "Memvalidasi atribut dan menormalisasi urutan...")
            dataset = build_loaded_dataset(self.file_path)

            if self._is_cancelled:
                return

            self.progress_updated.emit(90, "Menyusun ringkasan statistik...")
            if self._is_cancelled:
                return

            self.progress_updated.emit(100, "Dataset siap.")
            self.import_succeeded.emit(dataset)

        except BPICAnalyzerError as err:
            self.import_failed.emit(err.code, err.user_message)
        except Exception as exc:  # noqa: BLE001
            self.import_failed.emit("ERR_IMPORT_UNKNOWN", f"Terjadi kesalahan tak terduga: {exc}")


class AnalysisWorker(QObject):
    """Background worker for executing Chapter 11 analytics in a separate QThread."""

    progress_updated = Signal(int, str)
    analysis_succeeded = Signal(object)
    analysis_failed = Signal(str, str)

    def __init__(self, dataset: LoadedDataset, parent: Any = None) -> None:
        super().__init__(parent)
        self.dataset = dataset
        self._is_cancelled: bool = False

    def cancel(self) -> None:
        """Request worker cancellation."""
        self._is_cancelled = True

    def run(self) -> None:
        """Run all 8 Chapter 11 analytical exercises sequentially."""
        try:
            if self._is_cancelled:
                return

            results: dict[str, AnalysisResult] = {}

            # Step 1: Exercise 11.7 (A-E)
            self.progress_updated.emit(15, "Menghitung Exercise 11.7 (A–E)...")
            res_11_7 = analyze_exercise_11_7(self.dataset)
            results.update(res_11_7)
            if self._is_cancelled:
                return

            # Step 2: Exercise 11.15
            self.progress_updated.emit(40, "Menghitung Exercise 11.15 (Pengulangan Fraud)...")
            try:
                results["11.15"] = analyze_exercise_11_15(self.dataset)
            except MissingOptionalAttributeError as err:
                from core.analyzers import _build_empty_matched_11_15

                results["11.15"] = AnalysisResult(
                    exercise_code="11.15",
                    title="Repeated Activity (Fraud Complete >= 2) [UNAVAILABLE]",
                    filter_rule=f"[TIDAK TERSEDIA] {err.user_message}",
                    case_count=0,
                    total_cases=self.dataset.overview.total_cases,
                    mean_cycle_time_days=None,
                    percentage=0.0,
                    matched_cases_df=_build_empty_matched_11_15(),
                    evidence_event_indices={},
                )
            if self._is_cancelled:
                return

            # Step 3: Exercise 11.18
            self.progress_updated.emit(65, "Menghitung Exercise 11.18 (Pengulangan Resource)...")
            try:
                results["11.18"] = analyze_exercise_11_18(self.dataset)
            except MissingOptionalAttributeError as err:
                from core.analyzers import _build_empty_matched_11_18

                results["11.18"] = AnalysisResult(
                    exercise_code="11.18",
                    title="Repeated Activity by Same Resource [UNAVAILABLE]",
                    filter_rule=f"[TIDAK TERSEDIA] {err.user_message}",
                    case_count=0,
                    total_cases=self.dataset.overview.total_cases,
                    mean_cycle_time_days=None,
                    percentage=0.0,
                    matched_cases_df=_build_empty_matched_11_18(),
                    evidence_event_indices={},
                )
            if self._is_cancelled:
                return

            # Step 4: Exercise 11.22
            self.progress_updated.emit(85, "Menghitung Exercise 11.22 (Urutan Event)...")
            results["11.22"] = analyze_exercise_11_22(self.dataset)
            if self._is_cancelled:
                return

            self.progress_updated.emit(100, "Seluruh analisis berhasil dihitung.")
            self.analysis_succeeded.emit(results)

        except BPICAnalyzerError as err:
            self.analysis_failed.emit(err.code, err.user_message)
        except Exception as exc:  # noqa: BLE001
            self.analysis_failed.emit(
                "ERR_ANALYSIS_UNKNOWN", f"Terjadi kesalahan saat analisis: {exc}"
            )


class DiscoveryWorker(QObject):
    """Background worker for Stage 2 Process Discovery (F09) & Petri net rendering (F10)."""

    progress_updated = Signal(int, str)
    discovery_succeeded = Signal(object)
    discovery_failed = Signal(str, str)

    def __init__(
        self,
        dataset: LoadedDataset,
        config: DiscoveryConfig,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.dataset = dataset
        self.config = config
        self._is_cancelled: bool = False

    def cancel(self) -> None:
        """Request worker cancellation."""
        self._is_cancelled = True

    def run(self) -> None:
        """Execute PM4Py discovery and SVG/PNG Petri net rendering."""
        try:
            if self._is_cancelled:
                return

            algo_name = (
                "Alpha Miner"
                if self.config.algorithm.value == "alpha"
                else f"Inductive Miner (noise={self.config.noise_threshold:.2f})"
            )
            self.progress_updated.emit(20, f"Menyiapkan event log untuk {algo_name}...")
            if self._is_cancelled:
                return

            self.progress_updated.emit(45, f"Menjalankan {algo_name} via PM4Py & merender model...")
            result = run_process_discovery(self.dataset, self.config, render=True)
            if self._is_cancelled:
                return

            self.progress_updated.emit(100, f"{algo_name} selesai.")
            self.discovery_succeeded.emit(result)

        except BPICAnalyzerError as err:
            msg = err.user_message if not err.detail else f"{err.user_message}\n{err.detail}"
            self.discovery_failed.emit(err.code, msg)
        except Exception as exc:  # noqa: BLE001
            self.discovery_failed.emit(
                "ERR_DISCOVERY_UNKNOWN",
                f"Terjadi kesalahan saat menjalankan process discovery: {exc}",
            )


class EvaluationWorker(QObject):
    """Background worker for Stage 2 Soundness (F11) & 4 Quality Metrics (F12)."""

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
        self.dataset = dataset
        self.discovery_result = discovery_result
        self.soundness_timeout_sec = soundness_timeout_sec
        self._is_cancelled: bool = False

    def cancel(self) -> None:
        """Request worker cancellation."""
        self._is_cancelled = True

    def run(self) -> None:
        """Evaluate soundness and 4 quality metrics using PM4Py default evaluators."""
        try:
            if self._is_cancelled:
                return

            self.progress_updated.emit(5, "Menyiapkan event log yang konsisten untuk evaluasi...")
            eval_df, *_ = prepare_pm4py_event_dataframe(
                self.dataset, self.discovery_result.config
            )
            if self._is_cancelled:
                return

            eval_result = evaluate_model_quality(
                eval_df=eval_df,
                net=self.discovery_result.net,
                initial_marking=self.discovery_result.initial_marking,
                final_marking=self.discovery_result.final_marking,
                soundness_timeout_sec=self.soundness_timeout_sec,
                progress_cb=lambda pct, msg: self.progress_updated.emit(pct, msg),
                cancel_check=lambda: self._is_cancelled,
            )
            if self._is_cancelled:
                return

            self.evaluation_succeeded.emit(eval_result)

        except InterruptedError:
            return
        except BPICAnalyzerError as err:
            msg = err.user_message if not err.detail else f"{err.user_message}\n{err.detail}"
            self.evaluation_failed.emit(err.code, msg)
        except Exception as exc:  # noqa: BLE001
            self.evaluation_failed.emit(
                "ERR_EVALUATION_UNKNOWN",
                f"Terjadi kesalahan saat mengevaluasi model: {exc}",
            )
