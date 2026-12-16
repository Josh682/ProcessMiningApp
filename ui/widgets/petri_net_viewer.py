"""F10: Interactive Petri net viewer widget with zoom/pan/fit and PNG/SVG export."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ui.widgets.svg_graph_viewer import InteractiveSvgViewer

_DEFAULT_PETRI_PLACEHOLDER = (
    "Belum ada model Petri net.\n"
    "Pilih algoritma di panel atas lalu klik 'Run Discovery'."
)
_DEFAULT_PETRI_LEGEND = (
    "Petunjuk: Drag untuk menggeser, Scroll/+ /− untuk zoom. "
    "Lingkaran = Place | Kotak berlabel = Transition | Kotak gelap = Silent (τ)."
)


class PetriNetViewerWidget(InteractiveSvgViewer):
    """Interactive Petri net canvas with Zoom/Fit controls and PNG/SVG export (F10)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Visualisasi Petri Net",
            empty_message=_DEFAULT_PETRI_PLACEHOLDER,
            legend_text=_DEFAULT_PETRI_LEGEND,
            export_noun="Petri Net",
            default_base_name="petri_net",
            parent=parent,
        )

    def set_petri_net(
        self,
        svg_bytes: bytes | None,
        png_bytes: bytes | None,
        renderer_backend: str = "",
        render_error: str | None = None,
        default_base_name: str = "petri_net",
    ) -> None:
        """Render SVG/PNG Petri net bytes inside the interactive zoomable canvas."""
        self.set_graphic(
            svg_bytes=svg_bytes,
            png_bytes=png_bytes,
            renderer_backend=renderer_backend,
            render_error=render_error,
            default_base_name=default_base_name,
        )
