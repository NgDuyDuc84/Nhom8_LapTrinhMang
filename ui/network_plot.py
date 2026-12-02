"""Lịch sử RTT chỉ đọc: khoảng xem, trục Y độc lập và giá trị dưới con trỏ."""
from bisect import bisect_left
from datetime import timedelta
import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel, QToolTip
from pyqtgraph import AxisItem, InfiniteLine, PlotWidget

from ui.theme import TOKENS


def nice_rtt_upper(values):
    finite = [value for value in values if value is not None and math.isfinite(value) and value >= 0]
    if not finite:
        return 100
    needed = max(10, max(finite) * 1.2)
    magnitude = 10 ** math.floor(math.log10(needed))
    return next(step * magnitude for step in (1, 2, 5, 10) if step * magnitude >= needed)


def rtt_bounds(values):
    finite = [v for v in values if v is not None and math.isfinite(v) and v >= 0]
    if not finite:
        return 0, 100
    low, high = min(finite), max(finite)
    margin = max((high - low) * .15, high * .02, .5)
    return max(0, math.floor((low - margin) * 10) / 10), math.ceil((high + margin) * 10) / 10


def history_window(history, selected, stamp):
    if selected is not None:
        return float(selected)
    ages = [(stamp - s.ts).total_seconds() for samples in history.values() for s in samples
            if 0 <= (stamp - s.ts).total_seconds() <= 1800]
    return min(30, max(1, max(ages, default=0) / 60))


def history_series(samples, stamp, minutes):
    samples = sorted((s for s in samples if -minutes * 60 <= (s.ts - stamp).total_seconds() <= 0),
                     key=lambda s: s.ts)
    xx, yy, losses = [], [], []
    previous = None
    for sample in samples:
        x = (sample.ts - stamp).total_seconds() / 60
        if previous and ((sample.ts - previous.ts).total_seconds() > 10
                         or sample.session_id != previous.session_id or sample.address != previous.address):
            xx.append(x - .001 / 60)
            yy.append(float("nan"))
            losses.append(float("nan"))
        valid = sample.status in {"ok", "timeout"}
        value = sample.rtt_ms
        xx.append(x)
        yy.append(value if valid and value is not None and math.isfinite(value) and value >= 0 else float("nan"))
        losses.append(sample.loss_pct if valid and math.isfinite(sample.loss_pct) else float("nan"))
        previous = sample
    return xx, yy, losses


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


class RelativeTimeAxis(AxisItem):
    def tickStrings(self, values, scale, spacing):
        labels = []
        for value in values:
            seconds = round(abs(value) * 60)
            if not seconds:
                labels.append("Hiện tại")
            else:
                minutes, seconds = divmod(seconds, 60)
                labels.append(f"-{minutes} phút {seconds} giây" if minutes and seconds
                              else f"-{minutes} phút" if minutes else f"-{seconds} giây")
        return labels


class HistoryPlot(PlotWidget):
    hovered = Signal(str)

    def __init__(self, parent=None, *, kind="rtt"):
        super().__init__(parent, background=TOKENS["surface"], axisItems={
            "left": NumericAxis("left"), "bottom": RelativeTimeAxis("bottom"),
        })
        self.setMinimumHeight(170)
        self.setMouseEnabled(x=False, y=False)
        self.setMenuEnabled(False)
        self.getPlotItem().hideButtons()
        self.disableAutoRange()
        self._minutes = None
        self._bounds = (0, 100)
        self._hover_series = []
        self._stamp = None
        self.set_time_window(1)
        self.setLimits(yMin=0)
        self.empty_label = QLabel("Đang thu thập dữ liệu…", self.viewport())
        self.empty_label.setObjectName("plotEmpty")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setYRange(*self._bounds, padding=0)
        for orientation in ("left", "bottom"):
            axis = self.getAxis(orientation)
            axis.enableAutoSIPrefix(False)
            axis.setPen(TOKENS["border"])
            axis.setTextPen(TOKENS["secondary"])
            axis.setStyle(tickFont=QFont("Segoe UI", 8))
        self.setLabel("left", "Mất gói (%)" if kind == "loss" else "RTT (ms)", color=TOKENS["secondary"])
        self.setLabel("bottom", "Thời gian (phút so với hiện tại)", color=TOKENS["secondary"])
        self.showGrid(False, True, alpha=TOKENS["plot_grid_alpha"])
        self._cursor = InfiniteLine(angle=90, movable=False, pen=TOKENS["muted"])
        self.addItem(self._cursor, ignoreBounds=True)
        self._cursor.hide()
        self.scene().sigMouseMoved.connect(self._mouse_moved)

    def update_rtt_scale(self, values):
        bounds = rtt_bounds(values)
        if bounds != self._bounds:
            self._bounds = bounds
            self.setYRange(*bounds, padding=0)

    def set_time_window(self, minutes):
        minutes = min(30, max(1, float(minutes)))
        if minutes == self._minutes:
            return
        self._minutes = minutes
        self.setLimits(xMin=-minutes, xMax=0, minXRange=minutes, maxXRange=minutes)
        self.setXRange(-minutes, 0, padding=0)
        step = minutes / 4
        self.getAxis("bottom").setTickSpacing(major=step, minor=step)

    def set_hover_series(self, series, stamp):
        self._hover_series = series
        self._stamp = stamp
        self._cursor.hide()

    def hover_text_at(self, x):
        if self._stamp is None:
            return "Chưa có dữ liệu tại vị trí này."
        values = []
        nearest_time, nearest_distance = None, float("inf")
        for name, xx, yy in self._hover_series:
            index = bisect_left(xx, x)
            candidates = [i for i in (index - 1, index) if 0 <= i < len(xx)]
            if not candidates:
                continue
            index = min(candidates, key=lambda i: abs(xx[i] - x))
            distance = abs(xx[index] - x)
            if distance > 5 / 60:
                continue
            value = f"{yy[index]:.1f} ms" if math.isfinite(yy[index]) else "không có phản hồi / thiếu mẫu"
            values.append(f"{name}: {value}")
            if distance < nearest_distance:
                nearest_distance, nearest_time = distance, xx[index]
        if not values:
            return "Chưa có dữ liệu tại vị trí này."
        moment = self._stamp + timedelta(minutes=nearest_time)
        return f"{moment:%H:%M:%S}  ·  " + "  ·  ".join(values)

    def _mouse_moved(self, point):
        if not self.getViewBox().sceneBoundingRect().contains(point):
            self._cursor.hide()
            return
        x = self.getViewBox().mapSceneToView(point).x()
        self._cursor.setPos(x)
        self._cursor.show()
        text = self.hover_text_at(x)
        self.hovered.emit(text)
        QToolTip.showText(self.viewport().mapToGlobal(self.mapFromScene(point)), text, self)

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
