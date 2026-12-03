"""F10: Interactive Petri net viewer widget with zoom/pan/fit and PNG/SVG export."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QWheelEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QGraphicsSvgItem
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.petri_net_renderer import export_petri_net_image


class _ZoomableGraphicsView(QGraphicsView):
    """QGraphicsView with mouse-wheel zoom and hand-drag panning."""

    zoom_changed = Signal(float)

    def __init__(self, scene: QGraphicsScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self._zoom_factor: float = 1.0
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor("#FFFFFF"))
        self.setStyleSheet(
            "QGraphicsView { background-color: #FFFFFF; border: 1px solid #CBD5E1; "
            "border-radius: 6px; }"
        )

    def current_zoom(self) -> float:
        """Return current horizontal scale factor."""
        return float(self.transform().m11())

    def apply_zoom_step(self, factor: float) -> None:
        """Scale view multiplicatively within [0.05x, 12.0x] bounds."""
        current = self.current_zoom()
        target = current * factor
        if target < 0.05 or target > 12.0:
            return
        self.scale(factor, factor)
        self._zoom_factor = self.current_zoom()
        self.zoom_changed.emit(self._zoom_factor)

    def reset_zoom_100(self) -> None:
        """Reset zoom transform to 100% (1:1)."""
        self.resetTransform()
        self._zoom_factor = 1.0
        self.zoom_changed.emit(1.0)

    def fit_scene(self) -> None:
        """Fit entire scene contents within viewport preserving aspect ratio."""
        rect = self.scene().sceneRect()
        if rect.isEmpty():
            return
        self.resetTransform()
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom_factor = self.current_zoom()
        self.zoom_changed.emit(self._zoom_factor)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        """Zoom smoothly on mouse wheel scroll."""
        delta = event.angleDelta().y()
        if delta > 0:
            self.apply_zoom_step(1.15)
            event.accept()
            return
        if delta < 0:
            self.apply_zoom_step(1.0 / 1.15)
            event.accept()
            return
        super().wheelEvent(event)


class PetriNetViewerWidget(QWidget):
    """Interactive Petri net canvas with Zoom/Fit controls and PNG/SVG export (F10)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svg_bytes: bytes | None = None
        self._png_bytes: bytes | None = None
        self._svg_renderer: QSvgRenderer | None = None
        self._default_base_name: str = "petri_net"

        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Toolbar bar
        toolbar = QFrame()
        toolbar.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 6px; }"
        )
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(10, 6, 10, 6)
        tb_layout.setSpacing(6)

        title_lbl = QLabel("Visualisasi Petri Net")
        title_lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #0F172A; border: none;")
        tb_layout.addWidget(title_lbl)

        tb_layout.addStretch()

        btn_style = (
            "QPushButton { background-color: #F8FAFC; color: #0F172A; "
            "border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px 10px; "
            "font-size: 12px; font-weight: 600; } "
            "QPushButton:hover { background-color: #E2E8F0; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )

        self.btn_zoom_out = QPushButton("−")
        self.btn_zoom_out.setToolTip("Zoom Out")
        self.btn_zoom_out.setFixedWidth(30)
        self.btn_zoom_out.setStyleSheet(btn_style)
        self.btn_zoom_out.clicked.connect(self.zoom_out)
        tb_layout.addWidget(self.btn_zoom_out)

        self.lbl_zoom = QLabel("100%")
        self.lbl_zoom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_zoom.setMinimumWidth(48)
        self.lbl_zoom.setStyleSheet(
            "font-size: 12px; font-weight: bold; color: #334155; border: none;"
        )
        tb_layout.addWidget(self.lbl_zoom)

        self.btn_zoom_in = QPushButton("+")
        self.btn_zoom_in.setToolTip("Zoom In")
        self.btn_zoom_in.setFixedWidth(30)
        self.btn_zoom_in.setStyleSheet(btn_style)
        self.btn_zoom_in.clicked.connect(self.zoom_in)
        tb_layout.addWidget(self.btn_zoom_in)

        self.btn_fit = QPushButton("Fit")
        self.btn_fit.setToolTip("Sesuaikan ukuran Petri net ke area tampilan")
        self.btn_fit.setStyleSheet(btn_style)
        self.btn_fit.clicked.connect(self.fit_to_view)
        tb_layout.addWidget(self.btn_fit)

        self.btn_reset_zoom = QPushButton("100%")
        self.btn_reset_zoom.setToolTip("Reset skala ke 100%")
        self.btn_reset_zoom.setStyleSheet(btn_style)
        self.btn_reset_zoom.clicked.connect(self.reset_zoom)
        tb_layout.addWidget(self.btn_reset_zoom)

        self.btn_export_png = QPushButton("Export PNG")
        self.btn_export_png.setStyleSheet(btn_style)
        self.btn_export_png.clicked.connect(self.export_png_dialog)
        tb_layout.addWidget(self.btn_export_png)

        self.btn_export_svg = QPushButton("Export SVG")
        self.btn_export_svg.setStyleSheet(btn_style)
        self.btn_export_svg.clicked.connect(self.export_svg_dialog)
        tb_layout.addWidget(self.btn_export_svg)

        layout.addWidget(toolbar)

        # Stacked Canvas: Placeholder vs GraphicsView
        self.canvas_stack = QStackedWidget()

        placeholder_frame = QFrame()
        placeholder_frame.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px dashed #CBD5E1; border-radius: 6px; }"
        )
        ph_layout = QVBoxLayout(placeholder_frame)
        ph_layout.setContentsMargins(24, 24, 24, 24)
        ph_layout.addStretch()

        self.lbl_placeholder = QLabel(
            "Belum ada model Petri net.\nPilih algoritma di panel atas lalu klik 'Run Discovery'."
        )
        self.lbl_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_placeholder.setWordWrap(True)
        self.lbl_placeholder.setStyleSheet(
            "font-size: 13px; color: #64748B; border: none;"
        )
        ph_layout.addWidget(self.lbl_placeholder)
        ph_layout.addStretch()

        self.scene = QGraphicsScene(self)
        self.graphics_view = _ZoomableGraphicsView(self.scene, self)
        self.graphics_view.zoom_changed.connect(self._on_zoom_changed)

        self.canvas_stack.addWidget(placeholder_frame)  # Index 0
        self.canvas_stack.addWidget(self.graphics_view)  # Index 1
        layout.addWidget(self.canvas_stack, stretch=1)

        # Bottom Legend Hint + Renderer Status
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        legend_lbl = QLabel(
            "Petunjuk: Drag untuk menggeser, Scroll/+ /− untuk zoom. "
            "Lingkaran = Place | Kotak berlabel = Transition | Kotak gelap = Silent (τ)."
        )
        legend_lbl.setStyleSheet("font-size: 11px; color: #64748B;")
        legend_lbl.setWordWrap(True)
        bottom_row.addWidget(legend_lbl, stretch=1)

        self.lbl_renderer = QLabel("Renderer: -")
        self.lbl_renderer.setStyleSheet(
            "font-size: 11px; color: #475569; background-color: #F1F5F9; "
            "padding: 2px 8px; border-radius: 4px;"
        )
        bottom_row.addWidget(self.lbl_renderer)
        layout.addLayout(bottom_row)

        self.clear()

    def _on_zoom_changed(self, factor: float) -> None:
        self.lbl_zoom.setText(f"{round(factor * 100)}%")

    def _set_controls_enabled(self, has_graphic: bool, has_svg: bool, has_png: bool) -> None:
        self.btn_zoom_in.setEnabled(has_graphic)
        self.btn_zoom_out.setEnabled(has_graphic)
        self.btn_fit.setEnabled(has_graphic)
        self.btn_reset_zoom.setEnabled(has_graphic)
        self.btn_export_svg.setEnabled(has_svg)
        self.btn_export_png.setEnabled(has_png or has_svg)

    def clear(
        self,
        message: str = (
            "Belum ada model Petri net.\n"
            "Pilih algoritma di panel atas lalu klik 'Run Discovery'."
        ),
    ) -> None:
        """Clear active graphic and reset viewer to placeholder state."""
        self.scene.clear()
        self.scene.setSceneRect(0, 0, 0, 0)
        self._svg_bytes = None
        self._png_bytes = None
        self._svg_renderer = None
        self.lbl_zoom.setText("100%")
        self.lbl_renderer.setText("Renderer: -")
        self.lbl_placeholder.setText(message)
        self.canvas_stack.setCurrentIndex(0)
        self._set_controls_enabled(False, False, False)

    def set_petri_net(
        self,
        svg_bytes: bytes | None,
        png_bytes: bytes | None,
        renderer_backend: str = "",
        render_error: str | None = None,
        default_base_name: str = "petri_net",
    ) -> None:
        """Render SVG/PNG Petri net bytes inside the interactive zoomable canvas."""
        self.clear("Memuat visualisasi Petri net...")
        self._default_base_name = default_base_name
        self._svg_bytes = svg_bytes
        self._png_bytes = png_bytes
        self.lbl_renderer.setText(f"Renderer: {renderer_backend or '-'}")

        if render_error:
            self.clear(f"Visualisasi Petri net gagal dirender:\n{render_error}")
            return

        if svg_bytes:
            renderer = QSvgRenderer(QByteArray(svg_bytes), self)
            if renderer.isValid():
                self._svg_renderer = renderer
                svg_item = QGraphicsSvgItem()
                svg_item.setSharedRenderer(renderer)
                self.scene.addItem(svg_item)
                bounds = svg_item.boundingRect()
                self.scene.setSceneRect(bounds)
                self.canvas_stack.setCurrentIndex(1)
                self._set_controls_enabled(True, True, png_bytes is not None)
                self.fit_to_view()
                QTimer.singleShot(0, self.fit_to_view)
                return

        if png_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(png_bytes, "PNG"):
                pix_item = QGraphicsPixmapItem(pixmap)
                self.scene.addItem(pix_item)
                self.scene.setSceneRect(pix_item.boundingRect())
                self.canvas_stack.setCurrentIndex(1)
                self._set_controls_enabled(True, svg_bytes is not None, True)
                self.fit_to_view()
                QTimer.singleShot(0, self.fit_to_view)
                return

        self.clear("Model berhasil dibuat, namun data gambar Petri net kosong atau tidak valid.")

    def zoom_in(self) -> None:
        """Zoom in by 20%."""
        self.graphics_view.apply_zoom_step(1.2)

    def zoom_out(self) -> None:
        """Zoom out by 20%."""
        self.graphics_view.apply_zoom_step(1.0 / 1.2)

    def reset_zoom(self) -> None:
        """Reset canvas zoom to 100%."""
        self.graphics_view.reset_zoom_100()

    def fit_to_view(self) -> None:
        """Fit entire Petri net into visible viewport."""
        self.graphics_view.fit_scene()

    def _build_png_bytes(self) -> bytes | None:
        """Return native PNG bytes or rasterize active SVG via QSvgRenderer at 2x scale."""
        if self._png_bytes:
            return self._png_bytes
        if self._svg_renderer is None or not self._svg_renderer.isValid():
            return None

        default_size = self._svg_renderer.defaultSize()
        w = max(800, default_size.width() * 2)
        h = max(400, default_size.height() * 2)
        image = QImage(w, h, QImage.Format.Format_ARGB32)
        image.fill(QColor("#FFFFFF"))
        painter = QPainter(image)
        self._svg_renderer.render(painter)
        painter.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, b"PNG")
        return bytes(buf.data().data())

    def export_svg_dialog(self) -> None:
        """Prompt user and export Petri net as SVG."""
        if not self._svg_bytes:
            QMessageBox.warning(self, "Belum Ada SVG", "Gambar SVG belum tersedia untuk diekspor.")
            return

        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Simpan Visualisasi Petri Net (SVG)",
            f"{self._default_base_name}.svg",
            "SVG Files (*.svg);;All Files (*)",
        )
        if not out_path:
            return
        self._write_export_file(self._svg_bytes, Path(out_path))

    def export_png_dialog(self) -> None:
        """Prompt user and export Petri net as PNG."""
        png_data = self._build_png_bytes()
        if not png_data:
            QMessageBox.warning(self, "Belum Ada PNG", "Gambar PNG belum tersedia untuk diekspor.")
            return

        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Simpan Visualisasi Petri Net (PNG)",
            f"{self._default_base_name}.png",
            "PNG Files (*.png);;All Files (*)",
        )
        if not out_path:
            return
        self._write_export_file(png_data, Path(out_path))

    def _write_export_file(self, payload: bytes, output_path: Path) -> None:
        try:
            saved = export_petri_net_image(payload, output_path)
            QMessageBox.information(
                self,
                "Ekspor Berhasil",
                f"Gambar Petri net berhasil disimpan ke:\n{saved}",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Gagal Ekspor Gambar",
                f"Tidak dapat menyimpan gambar Petri net:\n\n{exc}",
            )

    def get_exportable_png_bytes(self) -> bytes | None:
        """Public helper for tests or headless verification."""
        return self._build_png_bytes()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._svg_renderer = None
        super().closeEvent(event)
