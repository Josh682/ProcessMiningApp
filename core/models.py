"""Single Source of Truth for domain data contracts and error taxonomy."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

class ProcessMiningError(Exception):
    """Base exception for all Process Mining Studio domain errors."""

    def __init__(self, code: str, user_message: str, detail: str = "") -> None:
        self.code = code
        self.user_message = user_message
        self.detail = detail
        super().__init__(user_message if not detail else f"{user_message} ({detail})")


class XESFileNotFoundError(ProcessMiningError):
    """Raised when the target XES/XES.GZ file does not exist or is empty (0 bytes)."""

    def __init__(self, file_path: str | Path, detail: str = "") -> None:
        super().__init__(
            code="ERR_XES_NOT_FOUND",
            user_message=(
                f"File event log tidak ditemukan atau kosong (0 byte): {Path(file_path).name}"
            ),
            detail=detail,
        )


class InvalidXESFormatError(ProcessMiningError):
    """Raised when the file is corrupt, not valid XML/gzip, or fails pm4py.read_xes()."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(
            code="ERR_XES_INVALID_FORMAT",
            user_message=user_message,
            detail=detail,
        )


class EmptyEventLogError(ProcessMiningError):
    """Raised when a valid XES file contains zero event rows."""

    def __init__(self, user_message: str = "File XES tidak memiliki baris event.") -> None:
        super().__init__(
            code="ERR_XES_EMPTY_LOG",
            user_message=user_message,
        )


class MissingRequiredColumnsError(ProcessMiningError):
    """Raised when any required XES attribute is missing from the loaded event log."""

    def __init__(self, missing_columns: tuple[str, ...] | list[str]) -> None:
        self.missing_columns = tuple(sorted(missing_columns))
        cols_str = ", ".join(self.missing_columns)
        super().__init__(
            code="ERR_XES_MISSING_REQ_COLS",
            user_message=f"Atribut wajib tidak ditemukan pada file XES: {cols_str}",
        )


class ExportPrerequisiteError(ProcessMiningError):
    """Raised when export prerequisites are not met."""

    def __init__(
        self,
        user_message: str = "Data atau hasil evaluasi belum tersedia untuk diekspor.",
    ) -> None:
        super().__init__(
            code="ERR_EXPORT_PREREQUISITE",
            user_message=user_message,
        )


class CSVExportIOError(ProcessMiningError):
    """Raised when writing or atomically replacing an output file fails."""

    def __init__(self, output_path: str | Path, detail: str = "") -> None:
        super().__init__(
            code="ERR_EXPORT_IO_PERMISSION",
            user_message=(
                f"Gagal menulis file ke '{Path(output_path).name}'. "
                "Pastikan folder memiliki izin tulis dan file tidak sedang dibuka di aplikasi lain."
            ),
            detail=detail,
        )


class DiscoveryError(ProcessMiningError):
    """Raised when process discovery fails to produce a valid Petri net."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(
            code="ERR_DISCOVERY_FAILED",
            user_message=user_message,
            detail=detail,
        )


class PetriNetRenderError(ProcessMiningError):
    """Raised when Petri net visualization or image export fails."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(
            code="ERR_PETRI_RENDER_FAILED",
            user_message=user_message,
            detail=detail,
        )


class EvaluationError(ProcessMiningError):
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
    original_tz_label: str = "UTC"


class DfgMetricMode(StrEnum):
    """Display metric modes for the Disco-style Directly-Follows Graph."""

    ABSOLUTE_FREQUENCY = "abs_freq"
    CASE_FREQUENCY = "case_freq"
    PERFORMANCE_MEAN = "perf_mean"
    PERFORMANCE_MEDIAN = "perf_median"


class DfgLayoutDirection(StrEnum):
    """Graph layout orientation for the Directly-Follows Graph."""

    TOP_BOTTOM = "TB"
    LEFT_RIGHT = "LR"


@dataclass(frozen=True)
class DfgActivityStats:
    """Aggregated frequency and endpoint statistics for a single DFG activity."""

    activity: str
    abs_count: int
    case_count: int
    case_coverage_pct: float
    start_count: int = 0
    end_count: int = 0


@dataclass(frozen=True)
class DfgEdgeStats:
    """Aggregated frequency and transition duration statistics for a DFG edge."""

    source: str
    target: str
    abs_count: int
    case_count: int
    mean_sec: float
    median_sec: float


@dataclass(frozen=True)
class DfgModel:
    """Pre-computed Directly-Follows Graph statistics for an imported dataset."""

    dataset_filename: str
    total_cases: int
    total_events: int
    activities: dict[str, DfgActivityStats]
    edges: dict[tuple[str, str], DfgEdgeStats]
    start_activities: dict[str, int]
    end_activities: dict[str, int]


@dataclass(frozen=True)
class FilteredDfgView:
    """Disco-style filtered DFG subgraph ready for visual rendering."""

    activities_pct: int
    paths_pct: int
    metric_mode: DfgMetricMode
    rankdir: DfgLayoutDirection
    visible_activities: dict[str, DfgActivityStats]
    visible_edges: dict[tuple[str, str], DfgEdgeStats]
    visible_start_activities: dict[str, int]
    visible_end_activities: dict[str, int]
    total_activities_count: int
    total_edges_count: int


@dataclass(frozen=True)
class DfgRenderResult:
    """Rendered DFG visual payload (SVG and optional PNG bytes)."""

    view: FilteredDfgView
    svg_bytes: bytes
    png_bytes: bytes | None
    renderer_backend: str
    render_error: str | None = None


@dataclass(frozen=True)
class LoadedDataset:
    """In-memory read-only dataset bundle produced once per XES import."""

    file_path: Path
    overview: LogOverview
    raw_df: pd.DataFrame
    case_summary_df: pd.DataFrame
    activity_freq_df: pd.DataFrame
    dfg_model: DfgModel | None = None
    initial_dfg_render: DfgRenderResult | None = None


class DiscoveryAlgorithm(StrEnum):
    """Supported process discovery algorithms."""

    ALPHA_MINER = "alpha"
    INDUCTIVE_MINER = "inductive"
    HEURISTICS_MINER = "heuristics"


@dataclass(frozen=True)
class DiscoveryConfig:
    """Configuration for executing process discovery on the active event log."""

    algorithm: DiscoveryAlgorithm
    noise_threshold: float = 0.0
    dependency_threshold: float = 0.5
    and_threshold: float = 0.65
    loop_two_threshold: float = 0.5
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
