"""F10: Petri net SVG/PNG rendering (PM4Py Graphviz + pure-Python fallback) and image export.

Pure Python domain layer — Zero Qt / GUI imports!
"""

from __future__ import annotations

import html
import math
import os
import shutil
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from core.models import CSVExportIOError, PetriNetRenderError

_FALLBACK_DOT_CANDIDATES: tuple[str, ...] = (
    "/opt/homebrew/bin/dot",
    "/usr/local/bin/dot",
    "/usr/bin/dot",
    "/Applications/Disco.app/Contents/MacOS/dot",
    "C:/Program Files/Graphviz/bin/dot.exe",
    "C:/Program Files (x86)/Graphviz/bin/dot.exe",
)


def find_graphviz_dot() -> str | None:
    """Locate Graphviz `dot` executable on PATH or known system installations."""
    dot_path = shutil.which("dot")
    if dot_path:
        return dot_path

    for candidate in _FALLBACK_DOT_CANDIDATES:
        cand_path = Path(candidate)
        if cand_path.is_file():
            parent_dir = str(cand_path.parent)
            current_path = os.environ.get("PATH", "")
            if parent_dir not in current_path.split(os.pathsep):
                os.environ["PATH"] = (
                    f"{parent_dir}{os.pathsep}{current_path}" if current_path else parent_dir
                )
            return str(cand_path)

    return None


def is_graphviz_available() -> bool:
    """Return True if Graphviz `dot` executable is discoverable."""
    return find_graphviz_dot() is not None


def _marking_count_map(marking: Any) -> dict[Any, int]:
    """Convert a PM4Py Marking or dict into a {place: count} mapping."""
    if marking is None:
        return {}
    return dict(marking.items()) if hasattr(marking, "items") else {}


def _render_petri_net_fallback_svg(net: Any, initial_marking: Any, final_marking: Any) -> bytes:
    """Render a readable layered left-to-right SVG directly from a PM4Py Petri net.

    Used only when Graphviz (`dot`) is unavailable on the host system.
    """
    places = list(getattr(net, "places", []))
    transitions = list(getattr(net, "transitions", []))
    arcs = list(getattr(net, "arcs", []))

    if not places and not transitions:
        svg_empty = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="520" height="160" '
            'viewBox="0 0 520 160">'
            '<rect width="100%" height="100%" fill="#FFFFFF"/>'
            '<text x="260" y="85" text-anchor="middle" font-family="sans-serif" '
            'font-size="14" fill="#475569">Petri net kosong (0 place, 0 transition).</text>'
            "</svg>"
        )
        return svg_empty.encode("utf-8")

    im_map = _marking_count_map(initial_marking)
    fm_map = _marking_count_map(final_marking)

    adj: dict[Any, list[Any]] = defaultdict(list)
    for arc in arcs:
        adj[arc.source].append(arc.target)

    # Compute layered X coordinates via BFS from initial marking (fallback to source nodes)
    all_nodes: list[Any] = places + transitions
    in_degree: dict[Any, int] = dict.fromkeys(all_nodes, 0)
    for arc in arcs:
        if arc.target in in_degree:
            in_degree[arc.target] += 1

    layer_of: dict[Any, int] = {}
    queue: deque[Any] = deque()

    seeds = [p for p in places if p in im_map]
    if not seeds:
        seeds = [n for n in all_nodes if in_degree.get(n, 0) == 0]
    if not seeds:
        seeds = all_nodes[:1]

    for seed in seeds:
        layer_of[seed] = 0
        queue.append(seed)

    while queue:
        curr = queue.popleft()
        curr_layer = layer_of[curr]
        for nxt in adj.get(curr, []):
            if nxt not in layer_of:
                layer_of[nxt] = curr_layer + 1
                queue.append(nxt)

    # Assign remaining disconnected components
    max_layer = max(layer_of.values(), default=0)
    for node in all_nodes:
        if node not in layer_of:
            max_layer += 1
            layer_of[node] = max_layer

    layers: dict[int, list[Any]] = defaultdict(list)
    for node in all_nodes:
        layers[layer_of[node]].append(node)

    # Deterministic ordering inside each layer
    for layer_idx in layers:
        layers[layer_idx].sort(
            key=lambda n: (0 if n in places else 1, str(getattr(n, "label", "") or n.name))
        )

    col_spacing = 175.0
    row_spacing = 92.0
    margin_x = 90.0
    margin_y = 75.0
    max_rows = max((len(nodes) for nodes in layers.values()), default=1)
    total_height = max(240.0, max_rows * row_spacing + margin_y * 2)
    total_width = max(560.0, (max(layers.keys(), default=0) + 1) * col_spacing + margin_x * 2)

    coords: dict[Any, tuple[float, float]] = {}
    for layer_idx, nodes in sorted(layers.items()):
        x = margin_x + layer_idx * col_spacing
        block_h = (len(nodes) - 1) * row_spacing
        start_y = (total_height - block_h) / 2.0
        for row_idx, node in enumerate(nodes):
            coords[node] = (x, start_y + row_idx * row_spacing)

    svg_parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(total_width)}" '
        f'height="{int(total_height)}" viewBox="0 0 {int(total_width)} {int(total_height)}">',
        "<defs>",
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '<path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#334155"/>',
        "</marker>",
        "</defs>",
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
    ]

    # Draw directed arcs first
    for arc in arcs:
        if arc.source not in coords or arc.target not in coords:
            continue
        x1, y1 = coords[arc.source]
        x2, y2 = coords[arc.target]
        dx = x2 - x1
        dy = y2 - y1
        dist = math.hypot(dx, dy)
        if dist < 1e-6:
            continue
        ux, uy = dx / dist, dy / dist

        start_pad = 22.0 if arc.source in places else 30.0
        end_pad = 24.0 if arc.target in places else 32.0
        sx, sy = x1 + ux * start_pad, y1 + uy * start_pad
        ex, ey = x2 - ux * end_pad, y2 - uy * end_pad

        if dx < 0:
            # Backward arc curve above/below to avoid straight overlap
            cx = (sx + ex) / 2.0
            cy = min(sy, ey) - 48.0
            svg_parts.append(
                f'<path d="M {sx:.1f} {sy:.1f} Q {cx:.1f} {cy:.1f} {ex:.1f} {ey:.1f}" '
                'fill="none" stroke="#475569" stroke-width="1.5" marker-end="url(#arrow)"/>'
            )
        else:
            svg_parts.append(
                f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                'stroke="#475569" stroke-width="1.5" marker-end="url(#arrow)"/>'
            )

    # Draw places (circles)
    for place in places:
        px, py = coords[place]
        is_init = place in im_map
        is_final = place in fm_map

        fill = "#DCFCE7" if is_init else ("#FFEDD5" if is_final else "#FFFFFF")
        stroke = "#15803D" if is_init else ("#C2410C" if is_final else "#0F172A")
        svg_parts.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="20" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="2"/>'
        )
        if is_final:
            svg_parts.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="15" fill="none" '
                f'stroke="{stroke}" stroke-width="1.5"/>'
            )
        if is_init:
            tokens = im_map[place]
            if tokens == 1:
                svg_parts.append(
                    f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5.5" fill="#15803D"/>'
                )
            else:
                svg_parts.append(
                    f'<text x="{px:.1f}" y="{py + 4:.1f}" text-anchor="middle" '
                    f'font-family="sans-serif" font-size="12" font-weight="bold" '
                    f'fill="#15803D">{tokens}</text>'
                )
        elif is_final:
            tokens = fm_map[place]
            lbl = "FM" if tokens == 1 else f"FM:{tokens}"
            svg_parts.append(
                f'<text x="{px:.1f}" y="{py + 3.5:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="9" font-weight="bold" '
                f'fill="#9A3412">{html.escape(lbl)}</text>'
            )

    # Draw transitions (rectangles)
    for trans in transitions:
        tx, ty = coords[trans]
        label = getattr(trans, "label", None)
        if label is None:
            # Silent tau transition
            svg_parts.append(
                f'<rect x="{tx - 10:.1f}" y="{ty - 20:.1f}" width="20" height="40" '
                'rx="3" fill="#0F172A" stroke="#0F172A" stroke-width="1.5"/>'
            )
        else:
            label_str = str(label)
            disp = label_str if len(label_str) <= 22 else label_str[:19] + "..."
            w = max(92.0, min(160.0, len(disp) * 7.2 + 18.0))
            h = 38.0
            svg_parts.append(
                f'<rect x="{tx - w / 2:.1f}" y="{ty - h / 2:.1f}" width="{w:.1f}" '
                f'height="{h:.1f}" rx="5" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.8"/>'
            )
            svg_parts.append(
                f'<text x="{tx:.1f}" y="{ty + 4:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="11" font-weight="600" '
                f'fill="#0F172A">{html.escape(disp)}</text>'
            )

    svg_parts.append("</svg>")
    return "\n".join(svg_parts).encode("utf-8")


def render_petri_net_assets(
    net: Any,
    initial_marking: Any,
    final_marking: Any,
) -> tuple[bytes, bytes | None, str]:
    """Render a PM4Py Petri net to SVG (and PNG when Graphviz is available).

    Returns
    -------
    tuple[bytes, bytes | None, str]
        (svg_bytes, png_bytes_or_none, renderer_backend_label)
    """
    if net is None:
        raise PetriNetRenderError("Petri net tidak tersedia untuk divisualisasikan.")

    if find_graphviz_dot() is not None:
        try:
            from pm4py.visualization.petri_net import visualizer as pn_visualizer

            gviz = pn_visualizer.apply(
                net,
                initial_marking,
                final_marking,
                parameters={
                    "format": "svg",
                    "set_rankdir": "LR",
                    "bgcolor": "white",
                    "font_size": "12",
                },
            )
            svg_bytes = bytes(gviz.pipe(format="svg"))
            png_bytes = bytes(gviz.pipe(format="png"))
            return svg_bytes, png_bytes, "PM4Py Graphviz (dot)"
        except Exception:
            # Graceful fallback to pure-Python SVG if Graphviz execution fails
            pass

    try:
        svg_bytes = _render_petri_net_fallback_svg(net, initial_marking, final_marking)
        return svg_bytes, None, "Built-in SVG Renderer (Fallback)"
    except Exception as exc:
        raise PetriNetRenderError(
            "Gagal merender visualisasi Petri net.",
            detail=str(exc),
        ) from exc


def export_graph_image(
    image_bytes: bytes,
    output_path: str | Path,
    empty_error_message: str = "Tidak ada data gambar grafik yang siap diekspor.",
) -> Path:
    """Atomically export rendered SVG or PNG bytes to disk."""
    if not image_bytes:
        raise PetriNetRenderError(empty_error_message)

    target_path = Path(output_path).resolve()
    temp_path = target_path.with_name(f"{target_path.name}.tmp")

    try:
        temp_path.write_bytes(image_bytes)
        os.replace(temp_path, target_path)
    except (PermissionError, OSError) as exc:
        if temp_path.exists():
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise CSVExportIOError(target_path, detail=str(exc)) from exc

    return target_path


def export_petri_net_image(image_bytes: bytes, output_path: str | Path) -> Path:
    """Atomically export rendered Petri net SVG or PNG bytes to disk."""
    return export_graph_image(
        image_bytes,
        output_path,
        empty_error_message="Tidak ada data gambar Petri net yang siap diekspor.",
    )
