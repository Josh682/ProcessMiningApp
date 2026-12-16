"""Pure Python filtering engine for generic Disco-style log exploration.

Zero Qt/GUI imports are permitted in this module.
Supports 6 filter types: Attribute (values, prefix, numeric range; case or event level),
Endpoints, Performance, Follower, Timeframe (UTC or original timezone), and Variant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

import numpy as np
import pandas as pd

from core.loader import format_tz_offset_summary
from core.metrics import compute_activity_frequency, compute_case_summary
from core.models import LoadedDataset, LogOverview


class FilterType(StrEnum):
    """Supported filter types matching Fluxicon Disco's taxonomy."""

    ATTRIBUTE = "Attribute"
    ENDPOINTS = "Endpoints"
    PERFORMANCE = "Performance"
    FOLLOWER = "Follower"
    TIMEFRAME = "Timeframe"
    VARIANT = "Variant"


class FilterMode(StrEnum):
    """Filtering operation mode."""

    KEEP_CASES = "KEEP_CASES"  # Keep matching cases / events
    DROP_CASES = "DROP_CASES"  # Discard matching cases / events


class FilterScope(StrEnum):
    """Granularity of an Attribute filter rule."""

    CASE_LEVEL = "CASE_LEVEL"    # Keep/drop whole cases containing matching events
    EVENT_LEVEL = "EVENT_LEVEL"  # Keep/drop matching event rows; drop empty cases


class AttributeMatchMode(StrEnum):
    """Matching mode for AttributeFilterRule."""

    EXACT_VALUES = "EXACT_VALUES"
    PREFIX = "PREFIX"
    NUMERIC_RANGE = "NUMERIC_RANGE"


class FollowerType(StrEnum):
    """Relationship between two activities in a trace."""

    DIRECTLY_FOLLOWS = "DIRECTLY_FOLLOWS"  # Event B directly succeeds Event A
    EVENTUALLY_FOLLOWS = "EVENTUALLY_FOLLOWS"  # Event B appears anywhere after Event A


class TimeframeMode(StrEnum):
    """Time evaluation mode for Timeframe filter."""

    STARTED_IN_TIMEFRAME = "STARTED_IN_TIMEFRAME"
    COMPLETED_IN_TIMEFRAME = "COMPLETED_IN_TIMEFRAME"
    ACTIVE_IN_TIMEFRAME = "ACTIVE_IN_TIMEFRAME"


class TimeframeTimezoneMode(StrEnum):
    """Timezone basis for evaluating Timeframe filters."""

    UTC = "UTC"
    ORIGINAL_LOCAL = "ORIGINAL_LOCAL"


class VariantMatchMode(StrEnum):
    """Selection mode for VariantFilterRule."""

    TOP_K = "TOP_K"
    SELECTED_VARIANTS = "SELECTED_VARIANTS"


@dataclass
class BaseFilterRule:
    """Base dataclass for all filtering rules."""

    filter_type: FilterType
    mode: FilterMode = FilterMode.KEEP_CASES
    is_enabled: bool = True

    def describe(self) -> str:
        """Return a human-readable summary of this filter rule."""
        raise NotImplementedError


@dataclass
class AttributeFilterRule(BaseFilterRule):
    """Filter cases or events by attribute values, prefix, or numeric range."""

    attribute_name: str = "concept:name"
    selected_values: tuple[str, ...] = ()
    filter_scope: FilterScope = FilterScope.CASE_LEVEL
    match_mode: AttributeMatchMode = AttributeMatchMode.EXACT_VALUES
    value_prefix: str = ""
    min_value: float | None = None
    max_value: float | None = None

    def __init__(
        self,
        attribute_name: str = "concept:name",
        selected_values: tuple[str, ...] | list[str] = (),
        mode: FilterMode = FilterMode.KEEP_CASES,
        is_enabled: bool = True,
        filter_scope: FilterScope = FilterScope.CASE_LEVEL,
        match_mode: AttributeMatchMode = AttributeMatchMode.EXACT_VALUES,
        value_prefix: str = "",
        min_value: float | None = None,
        max_value: float | None = None,
    ) -> None:
        super().__init__(
            filter_type=FilterType.ATTRIBUTE,
            mode=FilterMode(mode),
            is_enabled=is_enabled,
        )
        self.attribute_name = attribute_name
        self.selected_values = tuple(selected_values)
        self.filter_scope = FilterScope(filter_scope)
        self.match_mode = AttributeMatchMode(match_mode)
        self.value_prefix = value_prefix
        self.min_value = min_value
        self.max_value = max_value

    def describe(self) -> str:
        action = "Keep" if self.mode == FilterMode.KEEP_CASES else "Drop"
        is_ev = self.filter_scope == FilterScope.EVENT_LEVEL
        target = "events" if is_ev else "cases"
        scope_tag = "[Event-Level]" if is_ev else "[Case-Level]"
        attr_label = "Aktivitas" if self.attribute_name == "concept:name" else self.attribute_name

        if self.match_mode == AttributeMatchMode.PREFIX:
            return f"{scope_tag} {action} {target} with {attr_label} prefix '{self.value_prefix}*'"

        if self.match_mode == AttributeMatchMode.NUMERIC_RANGE:
            lo = f"{self.min_value:g}" if self.min_value is not None else "-∞"
            hi = f"{self.max_value:g}" if self.max_value is not None else "+∞"
            return f"{scope_tag} {action} {target} with {attr_label} in [{lo} .. {hi}]"

        vals = ", ".join(self.selected_values[:3])
        if len(self.selected_values) > 3:
            vals += f" (+{len(self.selected_values) - 3} lainnya)"
        return f"{scope_tag} {action} {target} matching {attr_label}: [{vals}]"


@dataclass
class EndpointsFilterRule(BaseFilterRule):
    """Filter cases by start activity (first_activity) or end activity (last_activity)."""

    start_activities: tuple[str, ...] = ()
    end_activities: tuple[str, ...] = ()

    def __init__(
        self,
        start_activities: tuple[str, ...] | list[str] = (),
        end_activities: tuple[str, ...] | list[str] = (),
        mode: FilterMode = FilterMode.KEEP_CASES,
        is_enabled: bool = True,
    ) -> None:
        super().__init__(
            filter_type=FilterType.ENDPOINTS,
            mode=FilterMode(mode),
            is_enabled=is_enabled,
        )
        self.start_activities = tuple(start_activities)
        self.end_activities = tuple(end_activities)

    def describe(self) -> str:
        parts: list[str] = []
        if self.start_activities:
            parts.append(f"Mulai: [{', '.join(self.start_activities)}]")
        if self.end_activities:
            parts.append(f"Berakhir: [{', '.join(self.end_activities)}]")
        action = "Keep" if self.mode == FilterMode.KEEP_CASES else "Drop"
        return f"{action} cases with Endpoints: {' & '.join(parts)}"


@dataclass
class PerformanceFilterRule(BaseFilterRule):
    """Filter cases by duration (cycle_time_days)."""

    min_days: float = 0.0
    max_days: float = float("inf")

    def __init__(
        self,
        min_days: float = 0.0,
        max_days: float = float("inf"),
        mode: FilterMode = FilterMode.KEEP_CASES,
        is_enabled: bool = True,
    ) -> None:
        super().__init__(
            filter_type=FilterType.PERFORMANCE, mode=FilterMode(mode), is_enabled=is_enabled
        )
        self.min_days = max(0.0, float(min_days))
        self.max_days = float(max_days)

    def describe(self) -> str:
        action = "Keep" if self.mode == FilterMode.KEEP_CASES else "Drop"
        if np.isinf(self.max_days):
            return f"{action} cases with Durasi >= {self.min_days:.2f} hari"
        return f"{action} cases with Durasi: {self.min_days:.2f} s/d {self.max_days:.2f} hari"


@dataclass
class FollowerFilterRule(BaseFilterRule):
    """Filter cases where activity A is followed by activity B."""

    source_activity: str = ""
    target_activity: str = ""
    follower_type: FollowerType = FollowerType.EVENTUALLY_FOLLOWS

    def __init__(
        self,
        source_activity: str,
        target_activity: str,
        follower_type: FollowerType = FollowerType.EVENTUALLY_FOLLOWS,
        mode: FilterMode = FilterMode.KEEP_CASES,
        is_enabled: bool = True,
    ) -> None:
        super().__init__(
            filter_type=FilterType.FOLLOWER,
            mode=FilterMode(mode),
            is_enabled=is_enabled,
        )
        self.source_activity = source_activity
        self.target_activity = target_activity
        self.follower_type = FollowerType(follower_type)

    def describe(self) -> str:
        action = "Keep" if self.mode == FilterMode.KEEP_CASES else "Drop"
        rel = (
            "langsung diikuti"
            if self.follower_type == FollowerType.DIRECTLY_FOLLOWS
            else "kemudian diikuti"
        )
        return f"{action} cases: [{self.source_activity}] {rel} [{self.target_activity}]"


@dataclass
class TimeframeFilterRule(BaseFilterRule):
    """Filter cases by timestamp boundaries in UTC or original event timezone."""

    start_time_utc: datetime | None = None
    end_time_utc: datetime | None = None
    timeframe_mode: TimeframeMode = TimeframeMode.ACTIVE_IN_TIMEFRAME
    timezone_mode: TimeframeTimezoneMode = TimeframeTimezoneMode.UTC

    def __init__(
        self,
        start_time_utc: datetime | None = None,
        end_time_utc: datetime | None = None,
        timeframe_mode: TimeframeMode = TimeframeMode.ACTIVE_IN_TIMEFRAME,
        mode: FilterMode = FilterMode.KEEP_CASES,
        is_enabled: bool = True,
        timezone_mode: TimeframeTimezoneMode = TimeframeTimezoneMode.UTC,
    ) -> None:
        super().__init__(
            filter_type=FilterType.TIMEFRAME, mode=FilterMode(mode), is_enabled=is_enabled
        )
        self.start_time_utc = start_time_utc
        self.end_time_utc = end_time_utc
        self.timeframe_mode = TimeframeMode(timeframe_mode)
        self.timezone_mode = TimeframeTimezoneMode(timezone_mode)

    def describe(self) -> str:
        action = "Keep" if self.mode == FilterMode.KEEP_CASES else "Drop"
        st = self.start_time_utc.strftime("%Y-%m-%d %H:%M:%S") if self.start_time_utc else "Awal"
        et = self.end_time_utc.strftime("%Y-%m-%d %H:%M:%S") if self.end_time_utc else "Akhir"
        tz_lbl = "Asli" if self.timezone_mode == TimeframeTimezoneMode.ORIGINAL_LOCAL else "UTC"
        return (
            f"{action} cases in Timeframe ({st} s/d {et} · {tz_lbl}) "
            f"[{self.timeframe_mode.value}]"
        )


@dataclass
class VariantFilterRule(BaseFilterRule):
    """Filter cases by top-K process variants or explicit variant sequences."""

    top_k: int = 5
    selected_variants: tuple[str, ...] = ()
    variant_match_mode: VariantMatchMode = VariantMatchMode.TOP_K

    def __init__(
        self,
        top_k: int = 5,
        selected_variants: tuple[str, ...] | list[str] = (),
        variant_match_mode: VariantMatchMode = VariantMatchMode.TOP_K,
        mode: FilterMode = FilterMode.KEEP_CASES,
        is_enabled: bool = True,
    ) -> None:
        super().__init__(
            filter_type=FilterType.VARIANT,
            mode=FilterMode(mode),
            is_enabled=is_enabled,
        )
        self.top_k = max(1, int(top_k))
        self.selected_variants = tuple(selected_variants)
        self.variant_match_mode = VariantMatchMode(variant_match_mode)

    def describe(self) -> str:
        action = "Keep" if self.mode == FilterMode.KEEP_CASES else "Drop"
        if self.variant_match_mode == VariantMatchMode.TOP_K:
            return f"{action} cases in Top {self.top_k} Process Variants"
        return f"{action} cases in {len(self.selected_variants)} Selected Variant(s)"


@dataclass(frozen=True)
class FilterStepSummary:
    """Summary of data reduction at a specific filter step."""

    step_index: int
    rule_description: str
    is_enabled: bool
    cases_before: int
    cases_after: int
    events_after: int
    case_retention_pct: float


# ==============================================================================
# Variant & Diff Analysis Helpers
# ==============================================================================


def _ensure_sorted_raw(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Return deterministically sorted event rows without mutating caller DataFrame."""
    if "_orig_idx" in raw_df.columns:
        return raw_df.sort_values(
            by=["case:concept:name", "time:timestamp", "_orig_idx"],
            ascending=[True, True, True],
            kind="mergesort",
        )
    return raw_df.sort_values(
        by=["case:concept:name", "time:timestamp"],
        ascending=[True, True],
        kind="mergesort",
    )


def compute_variant_summary(
    raw_df: pd.DataFrame,
    case_summary_df: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Compute ordered process variants, frequencies, and case-to-variant map."""
    cols = [
        "variant_rank",
        "variant_name",
        "case_count",
        "case_pct",
        "trace_length",
        "event_count",
        "mean_cycle_time_days",
        "variant_trace",
    ]
    if raw_df.empty:
        return pd.DataFrame(columns=cols), {}

    ordered = _ensure_sorted_raw(raw_df)
    cases = ordered["case:concept:name"].astype(str).to_numpy()
    acts = ordered["concept:name"].astype(str).to_numpy()
    n_events = int(len(ordered))

    is_start = np.empty(n_events, dtype=bool)
    is_start[0] = True
    if n_events > 1:
        is_start[1:] = cases[1:] != cases[:-1]

    start_indices = np.flatnonzero(is_start)
    end_indices = np.empty_like(start_indices)
    end_indices[:-1] = start_indices[1:]
    end_indices[-1] = n_events

    case_ids_list: list[str] = []
    case_traces: list[str] = []
    case_lengths: list[int] = []
    case_to_variant: dict[str, str] = {}

    for s_idx, e_idx in zip(start_indices, end_indices, strict=True):
        cid = str(cases[s_idx])
        trace_str = " → ".join(str(a) for a in acts[s_idx:e_idx])
        case_ids_list.append(cid)
        case_traces.append(trace_str)
        case_lengths.append(int(e_idx - s_idx))
        case_to_variant[cid] = trace_str

    cases_var_df = pd.DataFrame(
        {
            "case_id": case_ids_list,
            "variant_trace": case_traces,
            "trace_length": case_lengths,
        }
    )

    if case_summary_df is not None and not case_summary_df.empty:
        ct_map = case_summary_df.set_index("case_id")["cycle_time_days"]
        cases_var_df["cycle_time_days"] = (
            cases_var_df["case_id"].map(ct_map).fillna(0.0).astype("float64")
        )
    else:
        cases_var_df["cycle_time_days"] = 0.0

    total_cases = int(len(cases_var_df))
    grouped = (
        cases_var_df.groupby("variant_trace", sort=False)
        .agg(
            case_count=("case_id", "size"),
            trace_length=("trace_length", "first"),
            mean_cycle_time_days=("cycle_time_days", "mean"),
        )
        .reset_index()
    )
    grouped["case_count"] = grouped["case_count"].astype("int64")
    grouped["trace_length"] = grouped["trace_length"].astype("int64")
    grouped["event_count"] = (grouped["case_count"] * grouped["trace_length"]).astype("int64")
    grouped["case_pct"] = (
        (grouped["case_count"] / float(total_cases) * 100.0).astype("float64")
        if total_cases > 0
        else 0.0
    )

    grouped = grouped.sort_values(
        by=["case_count", "variant_trace"],
        ascending=[False, True],
        kind="mergesort",
    ).reset_index(drop=True)

    grouped["variant_rank"] = np.arange(1, len(grouped) + 1, dtype=np.int64)
    grouped["variant_name"] = [f"Variant {r}" for r in grouped["variant_rank"]]

    return grouped[cols], case_to_variant


def compute_dropped_activities(orig_df: pd.DataFrame, filtered_df: pd.DataFrame) -> list[str]:
    """Return sorted activity names present in orig_df that disappeared in filtered_df."""
    if orig_df.empty:
        return []
    orig_acts = {str(a) for a in orig_df["concept:name"].dropna().unique()}
    if filtered_df.empty:
        return sorted(orig_acts)
    kept_acts = {str(a) for a in filtered_df["concept:name"].dropna().unique()}
    return sorted(orig_acts - kept_acts)


# ==============================================================================
# Filter Evaluation Engine (Pure Vectorized Pandas / NumPy)
# ==============================================================================


def evaluate_attribute_event_mask(
    raw_df: pd.DataFrame,
    rule: AttributeFilterRule,
) -> pd.Series[bool]:
    """Return a boolean mask aligned with raw_df for matching events."""
    if raw_df.empty or rule.attribute_name not in raw_df.columns:
        return pd.Series(False, index=raw_df.index, dtype=bool)

    col_series = raw_df[rule.attribute_name]
    non_na = col_series.notna()

    if rule.match_mode == AttributeMatchMode.PREFIX:
        prefix = rule.value_prefix.strip()
        if not prefix:
            return pd.Series(False, index=raw_df.index, dtype=bool)
        as_str = col_series.astype(str).str.strip()
        return non_na & as_str.str.startswith(prefix)

    if rule.match_mode == AttributeMatchMode.NUMERIC_RANGE:
        if rule.min_value is None and rule.max_value is None:
            return pd.Series(False, index=raw_df.index, dtype=bool)
        num_vals = pd.to_numeric(col_series, errors="coerce")
        mask = num_vals.notna()
        if rule.min_value is not None:
            mask &= num_vals >= float(rule.min_value)
        if rule.max_value is not None:
            mask &= num_vals <= float(rule.max_value)
        return mask.astype(bool)

    if not rule.selected_values:
        return pd.Series(False, index=raw_df.index, dtype=bool)
    selected_set = {str(v).strip() for v in rule.selected_values}
    as_str = col_series.astype(str).str.strip()
    return (non_na & as_str.isin(selected_set)).astype(bool)


def evaluate_attribute_filter(
    raw_df: pd.DataFrame,
    case_summary_df: pd.DataFrame,
    rule: AttributeFilterRule,
) -> set[str]:
    """Find case IDs matching the attribute filter criteria."""
    _ = case_summary_df
    event_mask = evaluate_attribute_event_mask(raw_df, rule)
    if not event_mask.any():
        return set()
    return set(raw_df.loc[event_mask, "case:concept:name"].dropna().astype(str).unique())


def evaluate_endpoints_filter(
    case_summary_df: pd.DataFrame,
    rule: EndpointsFilterRule,
) -> set[str]:
    """Find case IDs matching start/end activity criteria."""
    if case_summary_df.empty:
        return set()

    mask = pd.Series(True, index=case_summary_df.index)

    if rule.start_activities:
        mask &= case_summary_df["first_activity"].isin(rule.start_activities)

    if rule.end_activities:
        mask &= case_summary_df["last_activity"].isin(rule.end_activities)

    return set(case_summary_df.loc[mask, "case_id"].dropna().astype(str).unique())


def evaluate_performance_filter(
    case_summary_df: pd.DataFrame,
    rule: PerformanceFilterRule,
) -> set[str]:
    """Find case IDs falling within duration bounds."""
    if case_summary_df.empty:
        return set()

    mask = (case_summary_df["cycle_time_days"] >= rule.min_days) & (
        case_summary_df["cycle_time_days"] <= rule.max_days
    )
    return set(case_summary_df.loc[mask, "case_id"].dropna().astype(str).unique())


def evaluate_follower_filter(
    raw_df: pd.DataFrame,
    rule: FollowerFilterRule,
) -> set[str]:
    """Find case IDs where source_activity is followed by target_activity."""
    if raw_df.empty or not rule.source_activity or not rule.target_activity:
        return set()

    relevant = raw_df[raw_df["concept:name"].isin([rule.source_activity, rule.target_activity])]
    if relevant.empty:
        return set()

    matching_cases: set[str] = set()

    if rule.follower_type == FollowerType.DIRECTLY_FOLLOWS:
        sorted_events = raw_df[["case:concept:name", "concept:name"]].copy()
        is_same_case = (
            sorted_events["case:concept:name"] == sorted_events["case:concept:name"].shift(-1)
        )
        is_source = sorted_events["concept:name"] == rule.source_activity
        is_target_next = sorted_events["concept:name"].shift(-1) == rule.target_activity

        direct_matches = sorted_events[is_same_case & is_source & is_target_next]
        matching_cases = set(direct_matches["case:concept:name"].dropna().astype(str).unique())

    elif rule.follower_type == FollowerType.EVENTUALLY_FOLLOWS:
        grouped = relevant.groupby("case:concept:name", observed=True)
        for case_id, group in grouped:
            source_indices = group.index[group["concept:name"] == rule.source_activity]
            target_indices = group.index[group["concept:name"] == rule.target_activity]
            if not source_indices.empty and not target_indices.empty:
                if source_indices[0] < target_indices[-1]:
                    matching_cases.add(str(case_id))

    return matching_cases


def _to_naive_wall_clock(dt_val: datetime | None) -> pd.Timestamp | None:
    """Convert boundary datetime into timezone-naive wall-clock Timestamp."""
    if dt_val is None:
        return None
    ts = pd.Timestamp(dt_val)
    if ts.tzinfo is not None:
        return ts.tz_localize(None)
    return ts


def evaluate_timeframe_filter(
    case_summary_df: pd.DataFrame,
    rule: TimeframeFilterRule,
    raw_df: pd.DataFrame | None = None,
) -> set[str]:
    """Find case IDs falling within timeframe boundaries (UTC or original timezone)."""
    if case_summary_df.empty:
        return set()

    if rule.timezone_mode == TimeframeTimezoneMode.ORIGINAL_LOCAL and raw_df is not None:
        if raw_df.empty:
            return set()
        ordered = _ensure_sorted_raw(raw_df)
        utc_naive = pd.to_datetime(ordered["time:timestamp"], utc=True).dt.tz_localize(None)
        if "_orig_tz_offset_min" in ordered.columns:
            offset_td = pd.to_timedelta(
                ordered["_orig_tz_offset_min"].fillna(0).astype("int64"), unit="m"
            )
            local_ts = utc_naive + offset_td
        else:
            local_ts = utc_naive

        ts_frame = pd.DataFrame(
            {"case_id": ordered["case:concept:name"].astype(str), "local_ts": local_ts}
        )
        bounds_df = (
            ts_frame.groupby("case_id", sort=False)
            .agg(
                start_local=("local_ts", "first"),
                end_local=("local_ts", "last"),
                min_local=("local_ts", "min"),
                max_local=("local_ts", "max"),
            )
            .reset_index()
        )
        start_bound_local = _to_naive_wall_clock(rule.start_time_utc)
        end_bound_local = _to_naive_wall_clock(rule.end_time_utc)
        starts = bounds_df["start_local"]
        ends = bounds_df["end_local"]
        min_ev = bounds_df["min_local"]
        max_ev = bounds_df["max_local"]
        case_col = bounds_df["case_id"]
    else:
        start_bound_local = (
            pd.to_datetime(rule.start_time_utc, utc=True)
            if rule.start_time_utc is not None
            else None
        )
        end_bound_local = (
            pd.to_datetime(rule.end_time_utc, utc=True)
            if rule.end_time_utc is not None
            else None
        )
        starts = pd.to_datetime(case_summary_df["start_time"], utc=True)
        ends = pd.to_datetime(case_summary_df["end_time"], utc=True)
        min_ev = starts
        max_ev = ends
        case_col = case_summary_df["case_id"].astype(str)

    mask = pd.Series(True, index=starts.index)

    if rule.timeframe_mode == TimeframeMode.STARTED_IN_TIMEFRAME:
        if start_bound_local is not None:
            mask &= starts >= start_bound_local
        if end_bound_local is not None:
            mask &= starts <= end_bound_local

    elif rule.timeframe_mode == TimeframeMode.COMPLETED_IN_TIMEFRAME:
        if start_bound_local is not None:
            mask &= ends >= start_bound_local
        if end_bound_local is not None:
            mask &= ends <= end_bound_local

    elif rule.timeframe_mode == TimeframeMode.ACTIVE_IN_TIMEFRAME:
        if start_bound_local is not None:
            mask &= max_ev >= start_bound_local
        if end_bound_local is not None:
            mask &= min_ev <= end_bound_local

    return set(case_col.loc[mask].dropna().unique())


def evaluate_variant_filter(
    raw_df: pd.DataFrame,
    case_summary_df: pd.DataFrame,
    rule: VariantFilterRule,
) -> set[str]:
    """Find case IDs matching Top-K or explicitly selected process variants."""
    if raw_df.empty:
        return set()

    variant_df, case_to_variant = compute_variant_summary(raw_df, case_summary_df)
    if variant_df.empty:
        return set()

    if rule.variant_match_mode == VariantMatchMode.TOP_K:
        allowed_traces = set(variant_df.head(max(1, rule.top_k))["variant_trace"].astype(str))
    else:
        allowed_traces = {str(v) for v in rule.selected_variants}

    return {cid for cid, trace in case_to_variant.items() if trace in allowed_traces}


def evaluate_rule(
    raw_df: pd.DataFrame,
    case_summary_df: pd.DataFrame,
    rule: BaseFilterRule,
) -> set[str]:
    """Dispatch evaluation to appropriate filter handler."""
    if isinstance(rule, AttributeFilterRule):
        return evaluate_attribute_filter(raw_df, case_summary_df, rule)
    if isinstance(rule, EndpointsFilterRule):
        return evaluate_endpoints_filter(case_summary_df, rule)
    if isinstance(rule, PerformanceFilterRule):
        return evaluate_performance_filter(case_summary_df, rule)
    if isinstance(rule, FollowerFilterRule):
        return evaluate_follower_filter(raw_df, rule)
    if isinstance(rule, TimeframeFilterRule):
        return evaluate_timeframe_filter(case_summary_df, rule, raw_df=raw_df)
    if isinstance(rule, VariantFilterRule):
        return evaluate_variant_filter(raw_df, case_summary_df, rule)
    return set()


def apply_filter_stack(
    dataset: LoadedDataset,
    rules: list[BaseFilterRule],
) -> tuple[LoadedDataset, list[FilterStepSummary]]:
    """Sequentially apply a list of filter rules to produce a new LoadedDataset."""
    orig_total_cases = int(len(dataset.case_summary_df))
    working_raw = dataset.raw_df
    working_summary = dataset.case_summary_df
    summaries: list[FilterStepSummary] = []

    for idx, rule in enumerate(rules, start=1):
        cases_before = int(len(working_summary))

        if not rule.is_enabled:
            retention = (cases_before / orig_total_cases * 100.0) if orig_total_cases > 0 else 0.0
            summaries.append(
                FilterStepSummary(
                    step_index=idx,
                    rule_description=f"[NONAKTIF] {rule.describe()}",
                    is_enabled=False,
                    cases_before=cases_before,
                    cases_after=cases_before,
                    events_after=int(len(working_raw)),
                    case_retention_pct=retention,
                )
            )
            continue

        if isinstance(rule, AttributeFilterRule) and rule.filter_scope == FilterScope.EVENT_LEVEL:
            ev_mask = evaluate_attribute_event_mask(working_raw, rule)
            keep_mask = ev_mask if rule.mode == FilterMode.KEEP_CASES else ~ev_mask
            working_raw = working_raw[keep_mask].reset_index(drop=True)
            working_summary = compute_case_summary(working_raw)
        else:
            matching_case_ids = evaluate_rule(working_raw, working_summary, rule)
            current_case_ids = set(working_summary["case_id"].dropna().astype(str).unique())

            if rule.mode == FilterMode.KEEP_CASES:
                next_case_ids = current_case_ids.intersection(matching_case_ids)
            else:
                next_case_ids = current_case_ids.difference(matching_case_ids)

            if len(next_case_ids) != len(current_case_ids):
                working_raw = working_raw[
                    working_raw["case:concept:name"].astype(str).isin(next_case_ids)
                ].reset_index(drop=True)
                working_summary = working_summary[
                    working_summary["case_id"].astype(str).isin(next_case_ids)
                ].reset_index(drop=True)

        cases_after = int(len(working_summary))
        events_after = int(len(working_raw))
        retention = (cases_after / orig_total_cases * 100.0) if orig_total_cases > 0 else 0.0

        summaries.append(
            FilterStepSummary(
                step_index=idx,
                rule_description=rule.describe(),
                is_enabled=True,
                cases_before=cases_before,
                cases_after=cases_after,
                events_after=events_after,
                case_retention_pct=retention,
            )
        )

    total_cases = int(len(working_summary))
    total_events = int(len(working_raw))
    activity_freq_df = compute_activity_frequency(working_raw, total_cases=total_cases)

    start_time_utc: datetime = (
        working_raw["time:timestamp"].min().to_pydatetime()
        if not working_raw.empty
        else dataset.overview.start_time_utc
    )
    end_time_utc: datetime = (
        working_raw["time:timestamp"].max().to_pydatetime()
        if not working_raw.empty
        else dataset.overview.end_time_utc
    )

    mean_ct: float = (
        float(working_summary["cycle_time_days"].mean()) if not working_summary.empty else 0.0
    )
    median_ct: float = (
        float(working_summary["cycle_time_days"].median()) if not working_summary.empty else 0.0
    )
    tz_label = (
        format_tz_offset_summary(working_raw["_orig_tz_offset_min"])
        if "_orig_tz_offset_min" in working_raw.columns and not working_raw.empty
        else dataset.overview.original_tz_label
    )

    filtered_overview = LogOverview(
        dataset_filename=f"{dataset.overview.dataset_filename} (Filtered: {total_cases:,} cases)",
        total_cases=total_cases,
        total_events=total_events,
        start_time_utc=start_time_utc,
        end_time_utc=end_time_utc,
        mean_cycle_time_days=mean_ct,
        median_cycle_time_days=median_ct,
        detected_attributes=dataset.overview.detected_attributes,
        has_lifecycle=dataset.overview.has_lifecycle,
        has_resource=dataset.overview.has_resource,
        warnings=dataset.overview.warnings,
        unique_activities=int(len(activity_freq_df)),
        original_tz_label=tz_label,
    )

    filtered_dataset = LoadedDataset(
        file_path=dataset.file_path,
        overview=filtered_overview,
        raw_df=working_raw,
        case_summary_df=working_summary,
        activity_freq_df=activity_freq_df,
    )

    return filtered_dataset, summaries
