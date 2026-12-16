"""QThread workers for background XES import and analytics execution."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from core.dfg import build_dfg_model
from core.dfg_renderer import render_dfg_from_model
from core.discovery import prepare_pm4py_event_dataframe, run_process_discovery
from core.evaluator import evaluate_model_quality
from core.metrics import build_loaded_dataset
from core.models import (
    DiscoveryConfig,
    DiscoveryResult,
    LoadedDataset,
    ProcessMiningError,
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

            self.progress_updated.emit(72, "Membangun Directly-Follows Graph (DFG)...")
            dfg_model = build_dfg_model(dataset)

            if self._is_cancelled:
                return

            self.progress_updated.emit(88, "Merender Process Map (DFG) gaya Disco...")
            try:
                initial_dfg_render = render_dfg_from_model(dfg_model)
            except Exception:  # noqa: BLE001
                initial_dfg_render = None

            if self._is_cancelled:
                return

            dataset = replace(
                dataset,
                dfg_model=dfg_model,
                initial_dfg_render=initial_dfg_render,
            )

            self.progress_updated.emit(100, "Dataset & DFG siap.")
            self.import_succeeded.emit(dataset)

        except ProcessMiningError as err:
            self.import_failed.emit(err.code, err.user_message)
        except Exception as exc:  # noqa: BLE001
            self.import_failed.emit("ERR_IMPORT_UNKNOWN", f"Terjadi kesalahan tak terduga: {exc}")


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

            if self.config.algorithm.value == "alpha":
                algo_name = "Alpha Miner"
            elif self.config.algorithm.value == "heuristics":
                algo_name = (
                    f"Heuristics Miner (dep={self.config.dependency_threshold:.2f}, "
                    f"and={self.config.and_threshold:.2f})"
                )
            else:
                algo_name = f"Inductive Miner (noise={self.config.noise_threshold:.2f})"
            self.progress_updated.emit(20, f"Menyiapkan event log untuk {algo_name}...")
            if self._is_cancelled:
                return

            self.progress_updated.emit(45, f"Menjalankan {algo_name} via PM4Py & merender model...")
            result = run_process_discovery(self.dataset, self.config, render=True)
            if self._is_cancelled:
                return

            self.progress_updated.emit(100, f"{algo_name} selesai.")
            self.discovery_succeeded.emit(result)

        except ProcessMiningError as err:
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
        except ProcessMiningError as err:
            msg = err.user_message if not err.detail else f"{err.user_message}\n{err.detail}"
            self.evaluation_failed.emit(err.code, msg)
        except Exception as exc:  # noqa: BLE001
            self.evaluation_failed.emit(
                "ERR_EVALUATION_UNKNOWN",
                f"Terjadi kesalahan saat mengevaluasi model: {exc}",
            )
