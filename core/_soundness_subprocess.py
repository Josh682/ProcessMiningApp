"""Isolated subprocess runner for pm4py.check_soundness() with timeout protection.

Pure Python domain helper — Zero Qt / GUI imports!
"""

from __future__ import annotations

import pickle
import sys
import warnings
from typing import Any

import pm4py


def _sanitize_diagnostic_value(val: Any) -> Any:
    """Convert complex PM4Py objects into picklable summaries for IPC."""
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, (list, tuple, set)):
        items = [_sanitize_diagnostic_value(x) for x in list(val)[:25]]
        if len(val) > 25:
            items.append(f"... (+{len(val) - 25} lainnya)")
        return items
    if isinstance(val, dict):
        return {str(getattr(k, "value", k)): _sanitize_diagnostic_value(v) for k, v in val.items()}
    # Avoid serializing large PetriNet / NetworkX graphs back over stdout
    if hasattr(val, "places") and hasattr(val, "transitions"):
        return f"PetriNet(P={len(val.places)}, T={len(val.transitions)})"
    if hasattr(val, "nodes") and hasattr(val, "edges"):
        return f"Graph(nodes={len(val.nodes)}, edges={len(val.edges)})"
    return str(val)


def main() -> int:
    """Read pickled (net, im, fm) from stdin, run check_soundness, write sanitized tuple."""
    payload = sys.stdin.buffer.read()
    net, im, fm = pickle.loads(payload)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = pm4py.check_soundness(net, im, fm)

    if isinstance(raw, tuple):
        is_sound = bool(raw[0])
        raw_diag = raw[1] if len(raw) > 1 and isinstance(raw[1], dict) else {"raw": raw[1:]}
        safe_diag = _sanitize_diagnostic_value(raw_diag)
        out: Any = (is_sound, safe_diag)
    elif isinstance(raw, bool):
        out = (raw, {})
    else:
        raise ValueError(f"Unexpected check_soundness return type: {type(raw).__name__}")

    sys.stdout.buffer.write(pickle.dumps(out))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
