"""Single Source of Truth for domain data contracts and error taxonomy."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

# Canonical Exercise Codes for Chapter 11
EXERCISE_CODES: tuple[str, ...] = (
    "11.7 A",
    "11.7 B",
    "11.7 C",
    "11.7 D",
    "11.7 E",
    "11.15",
    "11.18",
    "11.22",
)


class BPICAnalyzerError(Exception):
    """Base exception for all BPIC17 Analyzer domain errors."""

    def __init__(self, code: str, user_message: str, detail: str = "") -> None:
        self.code = code
        self.user_message = user_message
        self.detail = detail
        super().__init__(user_message if not detail else f"{user_message} ({detail})")


class XESFileNotFoundError(BPICAnalyzerError):
    """Raised when the target XES/XES.GZ file does not exist or is empty (0 bytes)."""

    def __init__(self, file_path: str | Path, detail: str = "") -> None:
        super().__init__(
            code="ERR_XES_NOT_FOUND",
            user_message=(
                f"File event log tidak ditemukan atau kosong (0 byte): {Path(file_path).name}"
            ),
            detail=detail,
        )


class InvalidXESFormatError(BPICAnalyzerError):
    """Raised when the file is corrupt, not valid XML/gzip, or fails pm4py.read_xes()."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(
            code="ERR_XES_INVALID_FORMAT",
            user_message=user_message,
            detail=detail,
        )


class EmptyEventLogError(BPICAnalyzerError):
    """Raised when a valid XES file contains zero event rows."""

    def __init__(self, user_message: str = "File XES tidak memiliki baris event.") -> None:
        super().__init__(
            code="ERR_XES_EMPTY_LOG",
            user_message=user_message,
        )


class MissingRequiredColumnsError(BPICAnalyzerError):
    """Raised when any required XES attribute is missing from the loaded event log."""

    def __init__(self, missing_columns: tuple[str, ...] | list[str]) -> None:
        self.missing_columns = tuple(sorted(missing_columns))
        cols_str = ", ".join(self.missing_columns)
        super().__init__(
            code="ERR_XES_MISSING_REQ_COLS",
            user_message=f"Atribut wajib tidak ditemukan pada file XES: {cols_str}",
        )


class MissingOptionalAttributeError(BPICAnalyzerError):
    """Raised when an exercise requires an optional attribute absent in the dataset."""

    def __init__(self, attribute_name: str, exercise_code: str) -> None:
        self.attribute_name = attribute_name
        self.exercise_code = exercise_code
        super().__init__(
            code="ERR_ANALYZER_MISSING_OPT_COL",
            user_message=(
                f"Exercise {exercise_code} tidak dapat dijalankan karena atribut "
                f"'{attribute_name}' tidak tersedia di dataset ini."
            ),
        )


class ExportPrerequisiteError(BPICAnalyzerError):
    """Raised when CSV export is attempted before analysis results exist."""

    def __init__(
        self,
        user_message: str = "Jalankan analisis terlebih dahulu sebelum mengekspor hasil ke CSV.",
    ) -> None:
        super().__init__(
            code="ERR_EXPORT_PREREQUISITE",
            user_message=user_message,
        )


class CSVExportIOError(BPICAnalyzerError):
    """Raised when writing or atomically replacing a CSV output file fails."""

    def __init__(self, output_path: str | Path, detail: str = "") -> None:
        super().__init__(
            code="ERR_EXPORT_IO_PERMISSION",
            user_message=(
                f"Gagal menulis file CSV ke '{Path(output_path).name}'. "
                "Pastikan folder memiliki izin tulis dan file tidak sedang dibuka di aplikasi lain."
            ),
            detail=detail,
        )


ProcessMiningError = BPICAnalyzerError


class DiscoveryError(BPICAnalyzerError):
    """Raised when process discovery fails to produce a valid Petri net."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(
            code="ERR_DISCOVERY_FAILED",
            user_message=user_message,
            detail=detail,
        )


class PetriNetRenderError(BPICAnalyzerError):
    """Raised when Petri net visualization or image export fails."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(
            code="ERR_PETRI_RENDER_FAILED",
            user_message=user_message,
            detail=detail,
        )


class EvaluationError(BPICAnalyzerError):
    """Raised when model evaluation cannot be executed due to invalid preconditions."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(
            code="ERR_EVALUATION_FAILED",
            user_message=user_message,
            detail=detail,
        )


@dataclass(frozen=True)
class LogOverview:
    """Basic summary statistics of the active event log for Overview page (F01, F02, F08)."""

    dataset_filename: str
    total_cases: int
    total_events: int
    start_time_utc: datetime
    end_time_utc: datetime
    mean_cycle_time_days: float
    median_cycle_time_days: float
    detected_attributes: tuple[str, ...]
    has_lifecycle: bool
    has_resource: bool
    warnings: tuple[str, ...] = ()
    unique_activities: int = 0


@dataclass(frozen=True)
class LoadedDataset:
    """In-memory read-only dataset bundle produced once per XES import."""

    file_path: Path
    overview: LogOverview
    raw_df: pd.DataFrame
    case_summary_df: pd.DataFrame
    activity_freq_df: pd.DataFrame


@dataclass
class AnalysisResult:
    """Uniform output contract for every Chapter 11 exercise analyzer."""

    exercise_code: str
    title: str
    filter_rule: str
    case_count: int
    total_cases: int
    mean_cycle_time_days: float | None
    percentage: float | None
    matched_cases_df: pd.DataFrame
    evidence_event_indices: dict[str, list[int]] = field(default_factory=dict)


class DiscoveryAlgorithm(StrEnum):
    """Supported process discovery algorithms for Stage 2 (F09)."""

    ALPHA_MINER = "alpha"
    INDUCTIVE_MINER = "inductive"


@dataclass(frozen=True)
class DiscoveryConfig:
    """Configuration for executing process discovery on the active event log."""

    algorithm: DiscoveryAlgorithm
    noise_threshold: float = 0.0
    use_subset: bool = False
    subset_case_limit: int | None = None


@dataclass(frozen=True)
class PetriNetSummary:
    """Structural summary of a discovered Petri net and its markings."""

    places_count: int
    transitions_count: int
    visible_transitions_count: int
    silent_transitions_count: int
    arcs_count: int
    initial_marking_labels: tuple[str, ...]
    final_marking_labels: tuple[str, ...]


@dataclass
class DiscoveryResult:
    """Output contract produced by Stage 2 process discovery (F09 & F10)."""

    config: DiscoveryConfig
    algorithm_label: str
    parameters_label: str
    pm4py_version: str
    dataset_filename: str
    evaluated_cases: int
    evaluated_events: int
    evaluated_activities: int
    total_dataset_cases: int
    is_subset: bool
    subset_label: str
    discovery_time_sec: float
    net: Any
    initial_marking: Any
    final_marking: Any
    summary: PetriNetSummary
    svg_bytes: bytes | None = None
    png_bytes: bytes | None = None
    renderer_backend: str = ""
    render_error: str | None = None


class SoundnessStatus(StrEnum):
    """Canonical soundness verification outcome for Stage 2 (F11)."""

    SOUND = "Sound"
    NOT_SOUND = "Not Sound"
    NA = "N/A"


@dataclass(frozen=True)
class SoundnessResult:
    """Output contract for PM4Py soundness verification (F11)."""

    status: SoundnessStatus
    raw_is_sound: bool | None
    diagnostics: dict[str, Any] = field(default_factory=dict)
    summary_text: str = ""
    error_reason: str | None = None
    duration_sec: float = 0.0


@dataclass(frozen=True)
class MetricResult:
    """Single quality dimension metric outcome (F12); value=None renders as N/A."""

    name: str
    value: float | None
    details: dict[str, Any] = field(default_factory=dict)
    error_reason: str | None = None
    duration_sec: float = 0.0


@dataclass(frozen=True)
class ModelEvaluationResult:
    """Combined Stage 2 evaluation report (F11 Soundness + F12 4 quality metrics)."""

    soundness: SoundnessResult
    fitness: MetricResult
    precision: MetricResult
    generalization: MetricResult
    simplicity: MetricResult
    pm4py_version: str
    total_eval_time_sec: float
