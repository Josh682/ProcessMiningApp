"""F11 & F12: Model soundness verification and 4-dimension quality evaluation via PM4Py.

Pure Python domain layer — Zero Qt / GUI imports!
"""

from __future__ import annotations

import math
import os
import pickle
import subprocess
import sys
import time
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import NonCallableMock

import pandas as pd
import pm4py

from core.models import (
    MetricResult,
    ModelEvaluationResult,
    SoundnessResult,
    SoundnessStatus,
)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _is_mocked(obj: Any) -> bool:
    """Return True when a PM4Py callable has been patched by unit tests."""
    return isinstance(obj, NonCallableMock) or hasattr(obj, "assert_called")


def _parse_soundness_raw(raw: Any) -> tuple[bool, dict[str, Any]]:
    """Safely unpack PM4Py check_soundness output without treating a tuple as True."""
    if isinstance(raw, tuple):
        if len(raw) == 0:
            raise ValueError("pm4py.check_soundness() mengembalikan tuple kosong.")
        is_sound = bool(raw[0])
        if len(raw) > 1 and isinstance(raw[1], dict):
            diagnostics = raw[1]
        elif len(raw) > 1:
            diagnostics = {"raw_diagnostics": raw[1:]}
        else:
            diagnostics = {}
        return is_sound, diagnostics

    if isinstance(raw, bool):
        return raw, {}

    raise ValueError(
        f"Tipe keluaran pm4py.check_soundness() tidak dikenali: {type(raw).__name__}"
    )


def _normalize_diagnostics_dict(raw_diag: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Normalize PM4Py Woflan diagnostic dictionary keys and produce readable summary text."""
    normalized: dict[str, Any] = {}
    for k, v in raw_diag.items():
        key_str = str(getattr(k, "value", k))
        normalized[key_str] = v

    lines: list[str] = []
    diag_msgs = normalized.get("diagnostic_messages")
    if isinstance(diag_msgs, (list, tuple)) and diag_msgs:
        for msg in diag_msgs:
            lines.append(f"• {msg}")

    # Surface key structural findings if not already clear from diagnostic_messages
    dead_tasks = normalized.get("dead_tasks")
    if isinstance(dead_tasks, (list, set, tuple)) and dead_tasks:
        lines.append(f"• Dead tasks terdeteksi: {len(dead_tasks)} transisi")

    uncovered_s = normalized.get("uncovered_places_s_component")
    if isinstance(uncovered_s, (list, set, tuple)) and uncovered_s:
        lines.append(f"• Place tidak tercakup S-component: {len(uncovered_s)} place")

    if not lines:
        lines.append("Pemeriksaan soundness selesai tanpa pesan diagnostik tambahan.")

    return normalized, "\n".join(lines)


def _run_soundness_in_subprocess(
    net: Any,
    im: Any,
    fm: Any,
    timeout_sec: float,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Execute pm4py.check_soundness in an isolated child process with cancel/timeout support."""
    payload = pickle.dumps((net, im, fm))
    env = os.environ.copy()
    existing_pypath = env.get("PYTHONPATH", "")
    root_str = str(_PROJECT_ROOT)
    if root_str not in existing_pypath.split(os.pathsep):
        env["PYTHONPATH"] = (
            f"{root_str}{os.pathsep}{existing_pypath}" if existing_pypath else root_str
        )

    proc = subprocess.Popen(
        [sys.executable, "-m", "core._soundness_subprocess"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=root_str,
        env=env,
    )

    assert proc.stdin is not None
    assert proc.stdout is not None
    assert proc.stderr is not None

    try:
        proc.stdin.write(payload)
        proc.stdin.close()

        deadline = time.monotonic() + timeout_sec
        while proc.poll() is None:
            if cancel_check is not None and cancel_check():
                proc.kill()
                proc.wait(timeout=2)
                raise InterruptedError("Pemeriksaan soundness dibatalkan oleh pengguna.")
            if time.monotonic() >= deadline:
                proc.kill()
                proc.wait(timeout=2)
                places_cnt = len(getattr(net, "places", []))
                trans_cnt = len(getattr(net, "transitions", []))
                arcs_cnt = len(getattr(net, "arcs", []))
                raise TimeoutError(
                    f"Pemeriksaan pm4py.check_soundness() melebihi batas waktu "
                    f"({timeout_sec:.0f}s) pada analisis reachability/coverability graph "
                    f"(P={places_cnt}, T={trans_cnt}, A={arcs_cnt})."
                )
            time.sleep(0.15)

        stdout_bytes = proc.stdout.read()
        stderr_bytes = proc.stderr.read()

        if proc.returncode != 0:
            err_detail = stderr_bytes.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                err_detail or f"Subprocess soundness berhenti dengan exit code {proc.returncode}."
            )

        raw = pickle.loads(stdout_bytes)
        return _parse_soundness_raw(raw)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)


def check_model_soundness(
    net: Any,
    initial_marking: Any,
    final_marking: Any,
    timeout_sec: float | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> SoundnessResult:
    """Run pm4py.check_soundness(net, im, fm) and normalize boolean + diagnostics.

    Never reads a tuple truthiness directly; unpacks (is_sound, diagnostics).
    Returns SoundnessStatus.NA with error_reason on failure or timeout.
    """
    t0 = time.perf_counter()
    if net is None:
        return SoundnessResult(
            status=SoundnessStatus.NA,
            raw_is_sound=None,
            summary_text="Model Petri net tidak tersedia.",
            error_reason="Objek Petri net bernilai None.",
            duration_sec=0.0,
        )

    try:
        if timeout_sec is not None and not _is_mocked(pm4py.check_soundness):
            is_sound, raw_diag = _run_soundness_in_subprocess(
                net,
                initial_marking,
                final_marking,
                timeout_sec=timeout_sec,
                cancel_check=cancel_check,
            )
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                raw = pm4py.check_soundness(net, initial_marking, final_marking)
            is_sound, raw_diag = _parse_soundness_raw(raw)

        diagnostics, summary_text = _normalize_diagnostics_dict(raw_diag)
        status = SoundnessStatus.SOUND if is_sound else SoundnessStatus.NOT_SOUND
        return SoundnessResult(
            status=status,
            raw_is_sound=is_sound,
            diagnostics=diagnostics,
            summary_text=summary_text,
            error_reason=None,
            duration_sec=time.perf_counter() - t0,
        )
    except Exception as exc:
        return SoundnessResult(
            status=SoundnessStatus.NA,
            raw_is_sound=None,
            diagnostics={},
            summary_text="Pemeriksaan soundness gagal atau tidak selesai sebelum batas waktu.",
            error_reason=f"{type(exc).__name__}: {exc}",
            duration_sec=time.perf_counter() - t0,
        )


def _validate_metric_float(name: str, raw_val: Any) -> float:
    """Validate that a returned PM4Py metric value is a finite number."""
    val = float(raw_val)
    if not math.isfinite(val):
        raise ValueError(f"Nilai metrik {name} bukan bilangan berhingga: {raw_val}")
    return val


def _evaluate_fitness(
    eval_df: pd.DataFrame, net: Any, im: Any, fm: Any
) -> MetricResult:
    t0 = time.perf_counter()
    try:
        raw = pm4py.fitness_token_based_replay(eval_df, net, im, fm)
        if not isinstance(raw, dict) or "log_fitness" not in raw:
            raise ValueError(f"Keluaran fitness_token_based_replay tidak valid: {raw!r}")
        log_fitness = _validate_metric_float("Fitness", raw["log_fitness"])
        details = {
            k: float(v)
            for k, v in raw.items()
            if isinstance(v, (int, float)) and math.isfinite(float(v))
        }
        return MetricResult(
            name="Fitness",
            value=log_fitness,
            details=details,
            error_reason=None,
            duration_sec=time.perf_counter() - t0,
        )
    except Exception as exc:
        return MetricResult(
            name="Fitness",
            value=None,
            details={},
            error_reason=f"{type(exc).__name__}: {exc}",
            duration_sec=time.perf_counter() - t0,
        )


def _evaluate_precision(
    eval_df: pd.DataFrame, net: Any, im: Any, fm: Any
) -> MetricResult:
    t0 = time.perf_counter()
    try:
        raw = pm4py.precision_token_based_replay(eval_df, net, im, fm)
        val = _validate_metric_float("Precision", raw)
        return MetricResult(
            name="Precision",
            value=val,
            details={},
            error_reason=None,
            duration_sec=time.perf_counter() - t0,
        )
    except Exception as exc:
        return MetricResult(
            name="Precision",
            value=None,
            details={},
            error_reason=f"{type(exc).__name__}: {exc}",
            duration_sec=time.perf_counter() - t0,
        )


def _evaluate_generalization(
    eval_df: pd.DataFrame, net: Any, im: Any, fm: Any
) -> MetricResult:
    t0 = time.perf_counter()
    try:
        raw = pm4py.generalization_tbr(eval_df, net, im, fm)
        val = _validate_metric_float("Generalization", raw)
        return MetricResult(
            name="Generalization",
            value=val,
            details={},
            error_reason=None,
            duration_sec=time.perf_counter() - t0,
        )
    except Exception as exc:
        return MetricResult(
            name="Generalization",
            value=None,
            details={},
            error_reason=f"{type(exc).__name__}: {exc}",
            duration_sec=time.perf_counter() - t0,
        )


def _evaluate_simplicity(net: Any, im: Any, fm: Any) -> MetricResult:
    t0 = time.perf_counter()
    try:
        raw = pm4py.simplicity_petri_net(net, im, fm)
        val = _validate_metric_float("Simplicity", raw)
        return MetricResult(
            name="Simplicity",
            value=val,
            details={},
            error_reason=None,
            duration_sec=time.perf_counter() - t0,
        )
    except Exception as exc:
        return MetricResult(
            name="Simplicity",
            value=None,
            details={},
            error_reason=f"{type(exc).__name__}: {exc}",
            duration_sec=time.perf_counter() - t0,
        )


def evaluate_model_quality(
    eval_df: pd.DataFrame,
    net: Any,
    initial_marking: Any,
    final_marking: Any,
    soundness_timeout_sec: float | None = 20.0,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> ModelEvaluationResult:
    """Evaluate Soundness (F11) and Fitness, Precision, Generalization, Simplicity (F12).

    Each dimension runs independently; failures yield N/A (`value=None`) with error_reason
    instead of substituting 0.
    """
    t0 = time.perf_counter()

    def _emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    def _na_metric(name: str, reason: str) -> MetricResult:
        return MetricResult(name=name, value=None, error_reason=reason, duration_sec=0.0)

    _emit(10, "Menghitung Simplicity (arc degree)...")
    simplicity = _evaluate_simplicity(net, initial_marking, final_marking)
    if cancel_check is not None and cancel_check():
        raise InterruptedError("Evaluasi dibatalkan.")

    _emit(25, "Menghitung Fitness (Token-Based Replay)...")
    fitness = _evaluate_fitness(eval_df, net, initial_marking, final_marking)
    if cancel_check is not None and cancel_check():
        raise InterruptedError("Evaluasi dibatalkan.")

    _emit(45, "Menghitung Generalization (Token-Based Replay)...")
    generalization = _evaluate_generalization(eval_df, net, initial_marking, final_marking)
    if cancel_check is not None and cancel_check():
        raise InterruptedError("Evaluasi dibatalkan.")

    _emit(65, "Menghitung Precision (Token-Based Replay)...")
    precision = _evaluate_precision(eval_df, net, initial_marking, final_marking)
    if cancel_check is not None and cancel_check():
        raise InterruptedError("Evaluasi dibatalkan.")

    _emit(85, "Memeriksa Soundness model (pm4py.check_soundness)...")
    soundness = check_model_soundness(
        net,
        initial_marking,
        final_marking,
        timeout_sec=soundness_timeout_sec,
        cancel_check=cancel_check,
    )

    _emit(100, "Evaluasi kualitas model selesai.")
    return ModelEvaluationResult(
        soundness=soundness,
        fitness=fitness if fitness is not None else _na_metric("Fitness", "Tidak dihitung"),
        precision=precision if precision is not None else _na_metric("Precision", "Tidak dihitung"),
        generalization=(
            generalization
            if generalization is not None
            else _na_metric("Generalization", "Tidak dihitung")
        ),
        simplicity=(
            simplicity if simplicity is not None else _na_metric("Simplicity", "Tidak dihitung")
        ),
        pm4py_version=str(getattr(pm4py, "__version__", "unknown")),
        total_eval_time_sec=time.perf_counter() - t0,
    )
