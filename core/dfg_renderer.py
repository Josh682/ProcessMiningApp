"""Disco-style DFG SVG/PNG renderer (Graphviz dot + pure-Python SVG fallback).

Pure Python domain layer — Zero Qt / GUI imports!
"""

from __future__ import annotations

import html
import math
from collections import defaultdict, deque
from typing import Any

from graphviz import Digraph

from core.dfg import filter_dfg_model
from core.models import (
    DfgActivityStats,
    DfgEdgeStats,
    DfgLayoutDirection,
    DfgMetricMode,
    DfgModel,
    DfgRenderResult,
    FilteredDfgView,
    PetriNetRenderError,
)
from core.petri_net_renderer import find_graphviz_dot


def format_duration_compact(seconds: float) -> str:
    """Format duration in seconds into concise human-readable Indonesian units."""
    sec = max(0.0, float(seconds))
    if sec <= 0.0005:
        return "0 dtk"
    if sec < 60.0:
        return f"{sec:.1f} dtk"
    if sec < 3600.0:
        return f"{sec / 60.0:.1f} mnt"
    if sec < 86400.0:
        return f"{sec / 3600.0:.1f} jam"
    return f"{sec / 86400.0:.1f} hari"


def _escape_html_text(text: str) -> str:
    """Escape XML/HTML entities safely for Graphviz HTML labels and SVG text."""
    return html.escape(text, quote=True).replace("&#x27;", "'")


def _wrap_activity_lines(name: str, max_chars: int = 24, max_lines: int = 2) -> list[str]:
    """Wrap long activity labels cleanly without exceeding max_lines."""
    clean = " ".join(name.split())
    if len(clean) <= max_chars:
        return [clean]

    words = clean.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= max_chars:
            current = f"{current} {word}"
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines - 1:
                break

    consumed = " ".join(lines)
    if consumed:
        remainder = clean[len(consumed) :].strip()
    else:
        remainder = clean

    if remainder:
        if len(remainder) > max_chars:
            remainder = remainder[: max_chars - 3].rstrip() + "..."
        lines.append(remainder)
    elif current:
        lines.append(current[:max_chars])

    return lines[:max_lines]


def _lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> str:
    """Linearly interpolate between two RGB tuples and return hex color."""
    clamped = max(0.0, min(1.0, float(t)))
    r = round(c1[0] + (c2[0] - c1[0]) * clamped)
    g = round(c1[1] + (c2[1] - c1[1]) * clamped)
    b = round(c1[2] + (c2[2] - c1[2]) * clamped)
    return f"#{r:02X}{g:02X}{b:02X}"


def _norm_ratio(value: float, min_val: float, max_val: float) -> float:
    """Normalize value to [0.0, 1.0], returning 0.5 when all values are equal."""
    if max_val <= min_val:
        return 0.5
    return max(0.0, min(1.0, (value - min_val) / (max_val - min_val)))


def _activity_metric_value(stat: DfgActivityStats, mode: DfgMetricMode) -> int:
    if mode == DfgMetricMode.CASE_FREQUENCY:
        return stat.case_count
    return stat.abs_count


def _activity_sublabel(stat: DfgActivityStats, mode: DfgMetricMode) -> str:
    if mode == DfgMetricMode.CASE_FREQUENCY:
        return f"{stat.case_count:,} cases ({stat.case_coverage_pct:.1f}%)"
    return f"{stat.abs_count:,} events"


def _edge_metric_value(stat: DfgEdgeStats, mode: DfgMetricMode) -> float:
    if mode == DfgMetricMode.CASE_FREQUENCY:
        return float(stat.case_count)
    if mode == DfgMetricMode.PERFORMANCE_MEAN:
        return stat.mean_sec
    if mode == DfgMetricMode.PERFORMANCE_MEDIAN:
        return stat.median_sec
    return float(stat.abs_count)


def _edge_label(stat: DfgEdgeStats, mode: DfgMetricMode) -> str:
    if mode == DfgMetricMode.CASE_FREQUENCY:
        return f"{stat.case_count:,}"
    if mode == DfgMetricMode.PERFORMANCE_MEAN:
        return format_duration_compact(stat.mean_sec)
    if mode == DfgMetricMode.PERFORMANCE_MEDIAN:
        return format_duration_compact(stat.median_sec)
    return f"{stat.abs_count:,}"


def _is_performance_mode(mode: DfgMetricMode) -> bool:
    return mode in (DfgMetricMode.PERFORMANCE_MEAN, DfgMetricMode.PERFORMANCE_MEDIAN)


def _activity_style(ratio: float, mode: DfgMetricMode) -> tuple[str, str, str]:
    """Return (fill_hex, border_hex, text_hex) in Fluxicon Disco palette."""
    if _is_performance_mode(mode):
        fill = _lerp_rgb((248, 250, 252), (219, 234, 254), ratio)
        border = _lerp_rgb((148, 163, 184), (37, 99, 235), ratio)
        return fill, border, "#0F172A"

    if ratio <= 0.55:
        local_t = ratio / 0.55
        fill = _lerp_rgb((239, 246, 255), (147, 197, 253), local_t)
        border = _lerp_rgb((147, 197, 253), (37, 99, 235), local_t)
        return fill, border, "#0F172A"

    local_t = (ratio - 0.55) / 0.45
    fill = _lerp_rgb((59, 130, 246), (29, 78, 216), local_t)
    border = _lerp_rgb((37, 99, 235), (30, 58, 138), local_t)
    return fill, border, "#FFFFFF"


def _edge_style(ratio: float, mode: DfgMetricMode) -> tuple[str, float]:
    """Return (color_hex, penwidth) for a DFG edge."""
    penwidth = 1.25 + 4.0 * max(0.0, min(1.0, ratio))
    if _is_performance_mode(mode):
        if ratio <= 0.5:
            color = _lerp_rgb((100, 116, 139), (217, 119, 6), ratio / 0.5)
        else:
            color = _lerp_rgb((217, 119, 6), (220, 38, 38), (ratio - 0.5) / 0.5)
        return color, penwidth

    if ratio <= 0.5:
        color = _lerp_rgb((100, 116, 139), (37, 99, 235), ratio / 0.5)
    else:
        color = _lerp_rgb((37, 99, 235), (30, 58, 138), (ratio - 0.5) / 0.5)
    return color, penwidth


def _empty_dfg_svg(message: str = "Tidak ada aktivitas pada DFG.") -> bytes:
    """Return an empty-state SVG graphic."""
    escaped = _escape_html_text(message)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="540" height="180" '
        'viewBox="0 0 540 180">'
        '<rect width="100%" height="100%" fill="#FFFFFF"/>'
        f'<text x="270" y="95" text-anchor="middle" font-family="sans-serif" '
        f'font-size="14" fill="#475569">{escaped}</text>'
        "</svg>"
    )
    return svg.encode("utf-8")


def build_dfg_digraph(view: FilteredDfgView) -> Digraph:
    """Construct a Disco-styled Graphviz Digraph for the given FilteredDfgView."""
    viz = Digraph(
        "dfg_map",
        engine="dot",
        graph_attr={
            "bgcolor": "#FFFFFF",
            "rankdir": view.rankdir.value,
            "splines": "true",
            "nodesep": "0.42",
            "ranksep": "0.52",
            "pad": "0.28",
            "fontname": "Helvetica",
        },
        node_attr={
            "fontname": "Helvetica",
        },
        edge_attr={
            "fontname": "Helvetica",
            "fontsize": "10",
            "fontcolor": "#334155",
        },
    )

    activities = view.visible_activities
    if not activities:
        return viz

    act_names = sorted(activities.keys())
    node_ids = {name: f"act_{idx}" for idx, name in enumerate(act_names)}

    act_vals = [_activity_metric_value(activities[name], view.metric_mode) for name in act_names]
    min_act = float(min(act_vals))
    max_act = float(max(act_vals))

    for name in act_names:
        act_stat = activities[name]
        ratio = _norm_ratio(
            float(_activity_metric_value(act_stat, view.metric_mode)), min_act, max_act
        )
        fill, border, text_color = _activity_style(ratio, view.metric_mode)
        lines = _wrap_activity_lines(name, max_chars=24, max_lines=2)
        title_html = "<BR/>".join(f"<B>{_escape_html_text(line)}</B>" for line in lines)
        sub_html = _escape_html_text(_activity_sublabel(act_stat, view.metric_mode))
        label_html = (
            '<<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="1" CELLPADDING="1">'
            f'<TR><TD ALIGN="CENTER"><FONT POINT-SIZE="11" COLOR="{text_color}">'
            f"{title_html}</FONT></TD></TR>"
            f'<TR><TD ALIGN="CENTER"><FONT POINT-SIZE="9.5" COLOR="{text_color}">'
            f"{sub_html}</FONT></TD></TR>"
            "</TABLE>>"
        )
        viz.node(
            node_ids[name],
            label=label_html,
            shape="box",
            style="rounded,filled",
            fillcolor=fill,
            color=border,
            penwidth="1.6",
            margin="0.16,0.09",
        )

    # Edge styling normalized across visible edges
    edge_items = sorted(view.visible_edges.items(), key=lambda item: item[0])
    if edge_items:
        edge_vals = [_edge_metric_value(e_stat, view.metric_mode) for _, e_stat in edge_items]
        min_edge = float(min(edge_vals))
        max_edge = float(max(edge_vals))
        for (src, dst), edge_stat in edge_items:
            val = _edge_metric_value(edge_stat, view.metric_mode)
            ratio = _norm_ratio(val, min_edge, max_edge)
            color, penwidth = _edge_style(ratio, view.metric_mode)
            label = _edge_label(edge_stat, view.metric_mode)
            viz.edge(
                node_ids[src],
                node_ids[dst],
                label=f" {label} ",
                color=color,
                fontcolor=color if _is_performance_mode(view.metric_mode) else "#1E293B",
                penwidth=f"{penwidth:.2f}",
                arrowsize="0.85",
            )

    # Artificial Disco Start (▶) and End (■) markers
    is_perf = _is_performance_mode(view.metric_mode)
    if view.visible_start_activities:
        viz.node(
            "__start__",
            label="▶",
            shape="circle",
            style="filled",
            fillcolor="#DCFCE7",
            color="#16A34A",
            fontcolor="#15803D",
            fontsize="14",
            penwidth="2.0",
            width="0.46",
            height="0.46",
            fixedsize="true",
        )
        sa_vals = list(view.visible_start_activities.values())
        sa_min, sa_max = float(min(sa_vals)), float(max(sa_vals))
        for act in sorted(view.visible_start_activities.keys()):
            if act not in node_ids:
                continue
            cnt = view.visible_start_activities[act]
            ratio = _norm_ratio(float(cnt), sa_min, sa_max)
            pw = 1.2 + 2.8 * ratio
            viz.edge(
                "__start__",
                node_ids[act],
                label="" if is_perf else f" {cnt:,} ",
                style="dashed",
                color="#16A34A",
                fontcolor="#15803D",
                penwidth=f"{pw:.2f}",
                arrowsize="0.8",
            )

    if view.visible_end_activities:
        viz.node(
            "__end__",
            label="■",
            shape="doublecircle",
            style="filled",
            fillcolor="#FEE2E2",
            color="#DC2626",
            fontcolor="#B91C1C",
            fontsize="12",
            penwidth="1.8",
            width="0.42",
            height="0.42",
            fixedsize="true",
        )
        ea_vals = list(view.visible_end_activities.values())
        ea_min, ea_max = float(min(ea_vals)), float(max(ea_vals))
        for act in sorted(view.visible_end_activities.keys()):
            if act not in node_ids:
                continue
            cnt = view.visible_end_activities[act]
            ratio = _norm_ratio(float(cnt), ea_min, ea_max)
            pw = 1.2 + 2.8 * ratio
            viz.edge(
                node_ids[act],
                "__end__",
                label="" if is_perf else f" {cnt:,} ",
                style="dashed",
                color="#DC2626",
                fontcolor="#B91C1C",
                penwidth=f"{pw:.2f}",
                arrowsize="0.8",
            )

    return viz


def _render_dfg_fallback_svg(view: FilteredDfgView) -> bytes:
    """Render a clean pure-Python Disco-style DFG SVG when Graphviz dot is unavailable."""
    activities = view.visible_activities
    if not activities:
        return _empty_dfg_svg("Tidak ada aktivitas untuk ditampilkan pada DFG.")

    act_names = sorted(activities.keys())
    adj: dict[str, list[str]] = defaultdict(list)
    for src, dst in sorted(view.visible_edges.keys()):
        if src != dst:
            adj[src].append(dst)

    # BFS layers starting from start_activities
    layer_of: dict[str, int] = {}
    queue: deque[str] = deque()
    seeds = sorted(a for a in view.visible_start_activities if a in activities)
    if not seeds:
        seeds = act_names[:1]

    for seed in seeds:
        layer_of[seed] = 1
        queue.append(seed)

    while queue:
        curr = queue.popleft()
        curr_layer = layer_of[curr]
        for nxt in adj.get(curr, []):
            if nxt not in layer_of:
                layer_of[nxt] = curr_layer + 1
                queue.append(nxt)

    max_act_layer = max(layer_of.values(), default=1)
    for name in act_names:
        if name not in layer_of:
            max_act_layer += 1
            layer_of[name] = max_act_layer

    end_layer = max(layer_of.values(), default=1) + 1
    layers: dict[int, list[str]] = defaultdict(list)
    if view.visible_start_activities:
        layers[0].append("__start__")
    for name in act_names:
        layers[layer_of[name]].append(name)
    if view.visible_end_activities:
        layers[end_layer].append("__end__")

    is_tb = view.rankdir == DfgLayoutDirection.TOP_BOTTOM
    box_w = 176.0
    box_h = 54.0
    col_step = 220.0 if not is_tb else 205.0
    row_step = 112.0 if is_tb else 90.0
    margin_x = 110.0
    margin_y = 68.0

    max_breadth = max((len(items) for items in layers.values()), default=1)
    num_layers = (max(layers.keys()) - min(layers.keys()) + 1) if layers else 1
    min_layer = min(layers.keys(), default=0)

    if is_tb:
        total_width = max(560.0, max_breadth * col_step + margin_x * 2)
        total_height = max(320.0, num_layers * row_step + margin_y * 2)
    else:
        total_width = max(620.0, num_layers * col_step + margin_x * 2)
        total_height = max(280.0, max_breadth * row_step + margin_y * 2)

    coords: dict[str, tuple[float, float]] = {}
    for l_idx, items in sorted(layers.items()):
        rel = l_idx - min_layer
        if is_tb:
            y = margin_y + rel * row_step
            span = (len(items) - 1) * col_step
            start_x = (total_width - span) / 2.0
            for idx, item in enumerate(items):
                coords[item] = (start_x + idx * col_step, y)
        else:
            x = margin_x + rel * col_step
            span = (len(items) - 1) * row_step
            start_y = (total_height - span) / 2.0
            for idx, item in enumerate(items):
                coords[item] = (x, start_y + idx * row_step)

    svg_parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(total_width)}" '
        f'height="{int(total_height)}" viewBox="0 0 {int(total_width)} {int(total_height)}">',
        "<defs>",
        '<marker id="dfg_arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
        '<path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#334155"/>'
        "</marker>",
        '<marker id="dfg_start_arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
        '<path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#16A34A"/>'
        "</marker>",
        '<marker id="dfg_end_arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
        '<path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#DC2626"/>'
        "</marker>",
        "</defs>",
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
    ]

    def _draw_edge(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        color: str,
        pw: float,
        label: str,
        dashed: bool = False,
        marker: str = "dfg_arrow",
    ) -> None:
        dash_attr = ' stroke-dasharray="5,4"' if dashed else ""
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy)
        if dist < 1e-3:
            return
        ux, uy = dx / dist, dy / dist
        sx, sy = x1 + ux * 26.0, y1 + uy * 26.0
        ex, ey = x2 - ux * 28.0, y2 - uy * 28.0
        is_back = (dy < -10.0) if is_tb else (dx < -10.0)
        if is_back:
            cx = (sx + ex) / 2.0 + (-55.0 if is_tb else 0.0)
            cy = (sy + ey) / 2.0 + (0.0 if is_tb else -55.0)
            svg_parts.append(
                f'<path d="M {sx:.1f} {sy:.1f} Q {cx:.1f} {cy:.1f} {ex:.1f} {ey:.1f}" '
                f'fill="none" stroke="{color}" stroke-width="{pw:.2f}"{dash_attr} '
                f'marker-end="url(#{marker})"/>'
            )
            lx, ly = (sx + 2 * cx + ex) / 4.0, (sy + 2 * cy + ey) / 4.0
        else:
            svg_parts.append(
                f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                f'stroke="{color}" stroke-width="{pw:.2f}"{dash_attr} '
                f'marker-end="url(#{marker})"/>'
            )
            lx, ly = (sx + ex) / 2.0, (sy + ey) / 2.0
        if label:
            esc_lbl = _escape_html_text(label)
            svg_parts.append(
                f'<rect x="{lx - 24:.1f}" y="{ly - 9:.1f}" width="48" height="16" '
                'rx="4" fill="#FFFFFF" fill-opacity="0.88"/>'
            )
            svg_parts.append(
                f'<text x="{lx:.1f}" y="{ly + 3:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="10" font-weight="600" '
                f'fill="{color}">{esc_lbl}</text>'
            )

    # Edges between activities
    edge_items = sorted(view.visible_edges.items(), key=lambda x: x[0])
    if edge_items:
        edge_vals = [_edge_metric_value(e_stat, view.metric_mode) for _, e_stat in edge_items]
        min_e, max_e = float(min(edge_vals)), float(max(edge_vals))
        for (src, dst), edge_stat in edge_items:
            if src not in coords or dst not in coords:
                continue
            ratio = _norm_ratio(_edge_metric_value(edge_stat, view.metric_mode), min_e, max_e)
            color, pw = _edge_style(ratio, view.metric_mode)
            lbl = _edge_label(edge_stat, view.metric_mode)
            x1, y1 = coords[src]
            x2, y2 = coords[dst]
            if src == dst:
                rx = x1 + box_w / 2.0
                ry = y1
                svg_parts.append(
                    f'<path d="M {rx:.1f} {ry - 10:.1f} C {rx + 36:.1f} {ry - 34:.1f}, '
                    f'{rx + 36:.1f} {ry + 34:.1f}, {rx:.1f} {ry + 10:.1f}" '
                    f'fill="none" stroke="{color}" stroke-width="{pw:.2f}" '
                    'marker-end="url(#dfg_arrow)"/>'
                )
                svg_parts.append(
                    f'<text x="{rx + 32:.1f}" y="{ry + 4:.1f}" font-family="sans-serif" '
                    f'font-size="10" font-weight="600" fill="{color}">'
                    f"{_escape_html_text(lbl)}</text>"
                )
            else:
                _draw_edge(x1, y1, x2, y2, color, pw, lbl)

    is_perf = _is_performance_mode(view.metric_mode)
    if "__start__" in coords:
        sx, sy = coords["__start__"]
        for act, cnt in sorted(view.visible_start_activities.items()):
            if act in coords:
                tx, ty = coords[act]
                _draw_edge(
                    sx,
                    sy,
                    tx,
                    ty,
                    "#16A34A",
                    1.6,
                    "" if is_perf else f"{cnt:,}",
                    dashed=True,
                    marker="dfg_start_arrow",
                )

    if "__end__" in coords:
        ex, ey = coords["__end__"]
        for act, cnt in sorted(view.visible_end_activities.items()):
            if act in coords:
                sx, sy = coords[act]
                _draw_edge(
                    sx,
                    sy,
                    ex,
                    ey,
                    "#DC2626",
                    1.6,
                    "" if is_perf else f"{cnt:,}",
                    dashed=True,
                    marker="dfg_end_arrow",
                )

    # Start & End markers
    if "__start__" in coords:
        sx, sy = coords["__start__"]
        svg_parts.append(
            f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="18" fill="#DCFCE7" '
            'stroke="#16A34A" stroke-width="2.2"/>'
        )
        svg_parts.append(
            f'<text x="{sx + 1:.1f}" y="{sy + 5:.1f}" text-anchor="middle" '
            'font-family="sans-serif" font-size="14" font-weight="bold" fill="#15803D">▶</text>'
        )

    if "__end__" in coords:
        ex, ey = coords["__end__"]
        svg_parts.append(
            f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="18" fill="#FEE2E2" '
            'stroke="#DC2626" stroke-width="2"/>'
        )
        svg_parts.append(
            f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="13" fill="none" '
            'stroke="#DC2626" stroke-width="1.4"/>'
        )
        svg_parts.append(
            f'<text x="{ex:.1f}" y="{ey + 4.5:.1f}" text-anchor="middle" '
            'font-family="sans-serif" font-size="12" font-weight="bold" fill="#B91C1C">■</text>'
        )

    # Activity nodes
    act_vals = [_activity_metric_value(activities[name], view.metric_mode) for name in act_names]
    min_a, max_a = float(min(act_vals)), float(max(act_vals))
    for name in act_names:
        ax, ay = coords[name]
        act_stat = activities[name]
        ratio = _norm_ratio(float(_activity_metric_value(act_stat, view.metric_mode)), min_a, max_a)
        fill, border, text_color = _activity_style(ratio, view.metric_mode)
        lines = _wrap_activity_lines(name, max_chars=22, max_lines=2)
        sub_lbl = _activity_sublabel(act_stat, view.metric_mode)

        svg_parts.append(
            f'<rect x="{ax - box_w / 2:.1f}" y="{ay - box_h / 2:.1f}" width="{box_w:.1f}" '
            f'height="{box_h:.1f}" rx="8" fill="{fill}" stroke="{border}" stroke-width="1.8"/>'
        )
        if len(lines) == 1:
            svg_parts.append(
                f'<text x="{ax:.1f}" y="{ay - 4:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="11" font-weight="bold" '
                f'fill="{text_color}">{_escape_html_text(lines[0])}</text>'
            )
            sub_y = ay + 13.0
        else:
            svg_parts.append(
                f'<text x="{ax:.1f}" y="{ay - 10:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="10.5" font-weight="bold" '
                f'fill="{text_color}">{_escape_html_text(lines[0])}</text>'
            )
            svg_parts.append(
                f'<text x="{ax:.1f}" y="{ay + 3:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="10.5" font-weight="bold" '
                f'fill="{text_color}">{_escape_html_text(lines[1])}</text>'
            )
            sub_y = ay + 17.0

        svg_parts.append(
            f'<text x="{ax:.1f}" y="{sub_y:.1f}" text-anchor="middle" '
            f'font-family="sans-serif" font-size="9.5" fill="{text_color}">'
            f"{_escape_html_text(sub_lbl)}</text>"
        )

    svg_parts.append("</svg>")
    return "\n".join(svg_parts).encode("utf-8")


def render_dfg_view(view: FilteredDfgView, include_png: bool = False) -> DfgRenderResult:
    """Render FilteredDfgView to SVG (and optional PNG) using Graphviz or fallback."""
    if not view.visible_activities:
        return DfgRenderResult(
            view=view,
            svg_bytes=_empty_dfg_svg("Tidak ada aktivitas pada DFG."),
            png_bytes=None,
            renderer_backend="Empty State",
            render_error=None,
        )

    if find_graphviz_dot() is not None:
        try:
            viz: Any = build_dfg_digraph(view)
            svg_bytes = bytes(viz.pipe(format="svg"))
            png_bytes = bytes(viz.pipe(format="png")) if include_png else None
            return DfgRenderResult(
                view=view,
                svg_bytes=svg_bytes,
                png_bytes=png_bytes,
                renderer_backend="Graphviz (dot · Disco Style)",
                render_error=None,
            )
        except Exception:
            pass

    try:
        svg_bytes = _render_dfg_fallback_svg(view)
        return DfgRenderResult(
            view=view,
            svg_bytes=svg_bytes,
            png_bytes=None,
            renderer_backend="Built-in SVG Renderer (Fallback)",
            render_error=None,
        )
    except Exception as exc:
        raise PetriNetRenderError(
            "Gagal merender visualisasi Directly-Follows Graph (DFG).",
            detail=str(exc),
        ) from exc


def render_dfg_from_model(
    model: DfgModel,
    activities_pct: int = 100,
    paths_pct: int = 0,
    metric_mode: DfgMetricMode = DfgMetricMode.ABSOLUTE_FREQUENCY,
    rankdir: DfgLayoutDirection = DfgLayoutDirection.TOP_BOTTOM,
    include_png: bool = False,
) -> DfgRenderResult:
    """Filter a DfgModel and render the resulting Disco-style DFG."""
    view = filter_dfg_model(
        model=model,
        activities_pct=activities_pct,
        paths_pct=paths_pct,
        metric_mode=metric_mode,
        rankdir=rankdir,
    )
    return render_dfg_view(view, include_png=include_png)
