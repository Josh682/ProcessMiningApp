"""Reusable interactive SVG/PNG viewer widget with zoom, pan, fit, and image export."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QByteArray, QEvent, QIODevice, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QNativeGestureEvent, QPainter, QPixmap, QWheelEvent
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

from core.petri_net_renderer import export_graph_image


class _ZoomableGraphicsView(QGraphicsView):
    """QGraphicsView with mouse-wheel, trackpad pinch zoom, and free hand-drag panning."""

    MIN_ZOOM: float = 0.02
    MAX_ZOOM: float = 20.0
    zoom_changed = Signal(float)

    def __init__(self, scene: QGraphicsScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self._zoom_factor: float = 1.0
        self._content_rect: QRectF = QRectF()
        self._user_zoomed: bool = False
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setInteractive(False)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor("#FFFFFF"))
        self.setStyleSheet(
            "QGraphicsView { background-color: #FFFFFF; border: 1px solid #CBD5E1; "
            "border-radius: 6px; }"
        )

    def set_content_rect(self, rect: QRectF) -> None:
        """Set active graphic bounds and expand sceneRect with pan padding."""
        self._content_rect = QRectF(rect)
        self._user_zoomed = False
        if rect.isEmpty():
            self.scene().setSceneRect(QRectF(0, 0, 0, 0))
            return
        pad = max(3000.0, max(rect.width(), rect.height()) * 3.0)
        self.scene().setSceneRect(rect.adjusted(-pad, -pad, pad, pad))

    def current_zoom(self) -> float:
        """Return current horizontal scale factor."""
        return float(self.transform().m11())

    def apply_zoom_step(self, factor: float, anchor_under_mouse: bool = False) -> None:
        """Scale view multiplicatively within [MIN_ZOOM, MAX_ZOOM] bounds."""
        if factor <= 0.0:
            return
        current = self.current_zoom()
        if current <= 0.0:
            return

        if factor > 1.0:
            target = min(self.MAX_ZOOM, max(current * factor, self.MIN_ZOOM))
            if target <= current * 1.0005:
                return
        elif factor < 1.0:
            target = max(self.MIN_ZOOM, min(current * factor, self.MAX_ZOOM))
            if target >= current * 0.9995:
                return
        else:
            return

        self.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorUnderMouse
            if anchor_under_mouse
            else QGraphicsView.ViewportAnchor.AnchorViewCenter
        )
        self.scale(target / current, target / current)
        self._user_zoomed = True
        self._zoom_factor = self.current_zoom()
        self.zoom_changed.emit(self._zoom_factor)

    def reset_zoom_100(self) -> None:
        """Reset zoom transform to 100% (1:1) and center on content."""
        self.resetTransform()
        if not self._content_rect.isEmpty():
            self.centerOn(self._content_rect.center())
        self._user_zoomed = True
        self._zoom_factor = 1.0
        self.zoom_changed.emit(1.0)

    def fit_scene(self) -> None:
        """Fit content bounds within viewport preserving aspect ratio."""
        rect = self._content_rect if not self._content_rect.isEmpty() else self.scene().sceneRect()
        if rect.isEmpty():
            return
        self.resetTransform()
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.centerOn(rect.center())
        self._zoom_factor = self.current_zoom()
        self.zoom_changed.emit(self._zoom_factor)

    def fit_scene_if_unmodified(self) -> None:
        """Deferred fit helper used after layout settles, skipped if user already zoomed."""
        if not self._user_zoomed:
            self.fit_scene()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        """Zoom smoothly on mouse wheel or trackpad two-finger scroll."""
        angle_y = event.angleDelta().y()
        pixel_y = event.pixelDelta().y()
        if angle_y != 0:
            steps = angle_y / 120.0
        elif pixel_y != 0:
            steps = pixel_y / 60.0
        else:
            super().wheelEvent(event)
            return

        factor = max(0.75, min(1.35, 1.15**steps))
        self.apply_zoom_step(factor, anchor_under_mouse=True)
        event.accept()

    def viewportEvent(self, event: QEvent) -> bool:  # noqa: N802
        """Handle macOS/trackpad pinch-to-zoom native gesture events."""
        if event.type() == QEvent.Type.NativeGesture and isinstance(event, QNativeGestureEvent):
            if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                factor = max(0.5, min(2.0, 1.0 + float(event.value())))
                self.apply_zoom_step(factor, anchor_under_mouse=True)
                event.accept()
                return True
        return super().viewportEvent(event)


class InteractiveSvgViewer(QWidget):
    """Interactive zoomable SVG/PNG graph viewer with toolbar and export support."""

    def __init__(
        self,
        title: str,
        empty_message: str,
        legend_text: str,
        export_noun: str = "Grafik",
        default_base_name: str = "graph",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._default_empty_message = empty_message
        self._legend_text = legend_text
        self._export_noun = export_noun
        self._default_base_name = default_base_name
        self._svg_bytes: bytes | None = None
        self._png_bytes: bytes | None = None
        self._svg_renderer: QSvgRenderer | None = None

        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        toolbar = QFrame()
        toolbar.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; "
            "border-radius: 6px; }"
        )
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(10, 6, 10, 6)
        tb_layout.setSpacing(6)

        self.lbl_title = QLabel(self._title)
        self.lbl_title.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #0F172A; border: none;"
        )
        tb_layout.addWidget(self.lbl_title)

        tb_layout.addStretch()

        btn_style = (
            "QPushButton { background-color: #F8FAFC; color: #0F172A; "
            "border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px 10px; "
            "font-size: 12px; font-weight: 600; } "
            "QPushButton:hover { background-color: #E2E8F0; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )
        zoom_btn_style = (
            "QPushButton { background-color: #F8FAFC; color: #0F172A; "
            "border: 1px solid #CBD5E1; border-radius: 4px; padding: 2px 0px; "
            "font-size: 14px; font-weight: bold; } "
            "QPushButton:hover { background-color: #E2E8F0; } "
            "QPushButton:disabled { color: #94A3B8; border-color: #E2E8F0; }"
        )

        self.btn_zoom_out = QPushButton("−")
        self.btn_zoom_out.setToolTip("Zoom Out")
        self.btn_zoom_out.setFixedSize(30, 26)
        self.btn_zoom_out.setStyleSheet(zoom_btn_style)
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
        self.btn_zoom_in.setFixedSize(30, 26)
        self.btn_zoom_in.setStyleSheet(zoom_btn_style)
        self.btn_zoom_in.clicked.connect(self.zoom_in)
        tb_layout.addWidget(self.btn_zoom_in)

        self.btn_fit = QPushButton("Fit")
        self.btn_fit.setToolTip(f"Sesuaikan ukuran {self._export_noun} ke area tampilan")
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

        self.canvas_stack = QStackedWidget()

        placeholder_frame = QFrame()
        placeholder_frame.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px dashed #CBD5E1; border-radius: 6px; }"
        )
        ph_layout = QVBoxLayout(placeholder_frame)
        ph_layout.setContentsMargins(24, 24, 24, 24)
        ph_layout.addStretch()

        self.lbl_placeholder = QLabel(self._default_empty_message)
        self.lbl_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_placeholder.setWordWrap(True)
        self.lbl_placeholder.setStyleSheet("font-size: 13px; color: #64748B; border: none;")
        ph_layout.addWidget(self.lbl_placeholder)
        ph_layout.addStretch()

        self.scene = QGraphicsScene(self)
        self.graphics_view = _ZoomableGraphicsView(self.scene, self)
        self.graphics_view.zoom_changed.connect(self._on_zoom_changed)

        self.canvas_stack.addWidget(placeholder_frame)  # Index 0
        self.canvas_stack.addWidget(self.graphics_view)  # Index 1
        layout.addWidget(self.canvas_stack, stretch=1)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        self.lbl_legend = QLabel(self._legend_text)
        self.lbl_legend.setStyleSheet("font-size: 11px; color: #64748B;")
        self.lbl_legend.setWordWrap(True)
        bottom_row.addWidget(self.lbl_legend, stretch=1)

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

    def clear(self, message: str | None = None) -> None:
        """Clear active graphic and reset viewer to placeholder state."""
        self.scene.clear()
        self.graphics_view.set_content_rect(QRectF())
        self.graphics_view.resetTransform()
        self._svg_bytes = None
        self._png_bytes = None
        self._svg_renderer = None
        self.lbl_zoom.setText("100%")
        self.lbl_renderer.setText("Renderer: -")
        self.lbl_placeholder.setText(
            self._default_empty_message if message is None else message
        )
        self.canvas_stack.setCurrentIndex(0)
        self._set_controls_enabled(False, False, False)

    def set_graphic(
        self,
        svg_bytes: bytes | None,
        png_bytes: bytes | None,
        renderer_backend: str = "",
        render_error: str | None = None,
        default_base_name: str | None = None,
    ) -> None:
        """Render SVG/PNG bytes inside the interactive zoomable canvas."""
        self.clear(f"Memuat visualisasi {self._export_noun}...")
        if default_base_name:
            self._default_base_name = default_base_name
        self._svg_bytes = svg_bytes
        self._png_bytes = png_bytes
        self.lbl_renderer.setText(f"Renderer: {renderer_backend or '-'}")

        if render_error:
            self.clear(f"Visualisasi {self._export_noun} gagal dirender:\n{render_error}")
            return

        if svg_bytes:
            renderer = QSvgRenderer(QByteArray(svg_bytes), self)
            if renderer.isValid():
                self._svg_renderer = renderer
                svg_item = QGraphicsSvgItem()
                svg_item.setSharedRenderer(renderer)
                svg_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self.scene.addItem(svg_item)
                bounds = svg_item.boundingRect()
                self.graphics_view.set_content_rect(bounds)
                self.canvas_stack.setCurrentIndex(1)
                self._set_controls_enabled(True, True, png_bytes is not None)
                self.fit_to_view()
                QTimer.singleShot(0, self.graphics_view.fit_scene_if_unmodified)
                return

        if png_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(png_bytes, "PNG"):
                pix_item = QGraphicsPixmapItem(pixmap)
                pix_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self.scene.addItem(pix_item)
                self.graphics_view.set_content_rect(pix_item.boundingRect())
                self.canvas_stack.setCurrentIndex(1)
                self._set_controls_enabled(True, svg_bytes is not None, True)
                self.fit_to_view()
                QTimer.singleShot(0, self.graphics_view.fit_scene_if_unmodified)
                return

        self.clear(f"Data gambar {self._export_noun} kosong atau tidak valid.")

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
        """Fit entire graph into visible viewport."""
        self.graphics_view.fit_scene()

    def _build_png_bytes(self) -> bytes | None:
        """Return native PNG bytes or rasterize active SVG via QSvgRenderer at 2x scale."""
        if self._png_bytes:
            return self._png_bytes
        if self._svg_renderer is None or not self._svg_renderer.isValid():
            return None

        default_size = self._svg_renderer.defaultSize()
        base_w = max(1, default_size.width())
        base_h = max(1, default_size.height())
        scale = min(6.0, max(2.0, 800.0 / base_w, 400.0 / base_h))
        max_dim = max(base_w, base_h)
        if max_dim * scale > 4096.0:
            scale = max(1.0, 4096.0 / max_dim)
        w = round(base_w * scale)
        h = round(base_h * scale)
        image = QImage(w, h, QImage.Format.Format_ARGB32)
        image.fill(QColor("#FFFFFF"))
        painter = QPainter(image)
        self._svg_renderer.render(painter)
        painter.end()

        byte_array = QByteArray()
        buf = QBuffer(byte_array)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")  # type: ignore[call-overload]
        return bytes(byte_array.data())

    def export_svg_dialog(self) -> None:
        """Prompt user and export graphic as SVG."""
        if not self._svg_bytes:
            QMessageBox.warning(self, "Belum Ada SVG", "Gambar SVG belum tersedia untuk diekspor.")
            return

        out_path, _ = QFileDialog.getSaveFileName(
            self,
            f"Simpan Visualisasi {self._export_noun} (SVG)",
            f"{self._default_base_name}.svg",
            "SVG Files (*.svg);;All Files (*)",
        )
        if not out_path:
            return
        self._write_export_file(self._svg_bytes, Path(out_path))

    def export_png_dialog(self) -> None:
        """Prompt user and export graphic as PNG."""
        png_data = self._build_png_bytes()
        if not png_data:
            QMessageBox.warning(self, "Belum Ada PNG", "Gambar PNG belum tersedia untuk diekspor.")
            return

        out_path, _ = QFileDialog.getSaveFileName(
            self,
            f"Simpan Visualisasi {self._export_noun} (PNG)",
            f"{self._default_base_name}.png",
            "PNG Files (*.png);;All Files (*)",
        )
        if not out_path:
            return
        self._write_export_file(png_data, Path(out_path))

    def _write_export_file(self, payload: bytes, output_path: Path) -> None:
        try:
            saved = export_graph_image(
                payload,
                output_path,
                empty_error_message=(
                    f"Tidak ada data gambar {self._export_noun} yang siap diekspor."
                ),
            )
            QMessageBox.information(
                self,
                "Ekspor Berhasil",
                f"Gambar {self._export_noun} berhasil disimpan ke:\n{saved}",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Gagal Ekspor Gambar",
                f"Tidak dapat menyimpan gambar {self._export_noun}:\n\n{exc}",
            )

    def get_exportable_png_bytes(self) -> bytes | None:
        """Public helper for tests or headless verification."""
        return self._build_png_bytes()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._svg_renderer = None
        super().closeEvent(event)
