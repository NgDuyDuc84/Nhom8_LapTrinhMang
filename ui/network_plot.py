"""Biểu đồ lịch sử chỉ đọc, cố định thời gian và giới hạn RTT theo bậc."""
import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel
from pyqtgraph import AxisItem, PlotWidget

from ui.theme import TOKENS


def nice_rtt_upper(values):
    finite = [value for value in values if value is not None and math.isfinite(value) and value >= 0]
    if not finite:
        return 100
    needed = max(10, max(finite) * 1.2)
    magnitude = 10 ** math.floor(math.log10(needed))
    return next(step * magnitude for step in (1, 2, 5, 10) if step * magnitude >= needed)


class NumericAxis(AxisItem):
    def tickStrings(self, values, scale, spacing):
        labels = []
        for value in values:
            if not math.isfinite(value):
                labels.append("")
                continue
            rounded = round(value, 1)
            labels.append("0" if rounded == 0 else f"{rounded:.1f}".rstrip("0").rstrip("."))
        return labels


class HistoryPlot(PlotWidget):
    def __init__(self, parent=None, *, kind="rtt"):
        super().__init__(parent, background=TOKENS["surface"], axisItems={
            "left": NumericAxis("left"), "bottom": NumericAxis("bottom"),
        })
        self.setMinimumHeight(TOKENS["plot_min_height"])
        self.setMouseEnabled(x=False, y=False)
        self.setMenuEnabled(False)
        self.getPlotItem().hideButtons()
        self.disableAutoRange()
        self.setLimits(xMin=-30, xMax=0, minXRange=30, maxXRange=30, yMin=0)
        self.setXRange(-30, 0, padding=0)
        self.empty_label = QLabel("Đang thu thập dữ liệu…", self.viewport())
        self.empty_label.setObjectName("plotEmpty")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._upper = 100
        self.setYRange(0, self._upper, padding=0)
        for orientation in ("left", "bottom"):
            axis = self.getAxis(orientation)
            axis.enableAutoSIPrefix(False)
            axis.setPen(TOKENS["border"])
            axis.setTextPen(TOKENS["secondary"])
        self.getAxis("bottom").setTickSpacing(major=5, minor=5)
        self.setLabel("left", "Mất gói (%)" if kind == "loss" else "RTT (ms)", color=TOKENS["secondary"])
        self.setLabel("bottom", "Thời gian (phút so với hiện tại)", color=TOKENS["secondary"])
        self.showGrid(True, True, alpha=TOKENS["plot_grid_alpha"])

    def update_rtt_scale(self, values):
        upper = nice_rtt_upper(values)
        if upper != self._upper:
            self._upper = upper
            self.setYRange(0, upper, padding=0)

    def set_empty(self, empty):
        self.empty_label.setGeometry(self.viewport().rect())
        self.empty_label.setVisible(empty)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "empty_label"):
            self.empty_label.setGeometry(self.viewport().rect())

    def wheelEvent(self, event):
        # Không giao wheel cho GraphicsView/ViewBox: Qt có thể chuyển nó cho vùng cuộn cha.
        event.ignore()
