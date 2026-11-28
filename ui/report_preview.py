"""Xem trước báo cáo dùng lại các hàm đọc hiện có, không sửa dữ liệu hay luồng xuất PDF."""
from datetime import timedelta
import math
from PySide6.QtCore import QObject, QRunnable, Signal, Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget, QTableWidgetItem, QHeaderView, QAbstractItemView
from core.network_context import network_scope
from db import repository
from ui.diagnostic_tools import TraceTable
from ui.history_views import read_route_range
from ui.formatting import fmt_ms, verdict_label
from ui.theme import LightTable, TOKENS


def read_ping_range(target, start, end):
    rows = repository.get_pings(target, start, end, limit=20000)
    if len(rows) < 20000:
        return rows
    if end - start <= timedelta(microseconds=1):
        raise ValueError("Có quá nhiều mẫu cùng mốc thời gian để xem trước qua API đọc hiện tại.")
    middle = start + (end-start) / 2
    return read_ping_range(target, start, middle) + read_ping_range(target, middle + timedelta(microseconds=1), end)


def read_preview(network, start, end):
    if end < start or end-start > timedelta(days=31):
        raise ValueError("Khoảng báo cáo phải hợp lệ và tối đa 31 ngày.")
    if network is None:
        return {"pings": {}, "diagnoses": [], "routes": []}
    with network_scope(network):
        return {"pings": {target: read_ping_range(target, start, end) for target in ("router", "isp", "external")},
                "diagnoses": repository.get_diagnoses(start, end), "routes": read_route_range(start, end)}


class PreviewSignals(QObject):
    ready = Signal(int, object)


class PreviewJob(QRunnable):
    def __init__(self, request, network, start, end):
        super().__init__()
        self.request, self.network, self.start, self.end = request, network, start, end
        self.signals = PreviewSignals()

    def run(self):
        try:
            result = read_preview(self.network, self.start, self.end)
        except Exception as exc:
            result = {"error": str(exc)}
        self.signals.ready.emit(self.request, result)


class ReportStatus(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTextFormat(Qt.PlainText)

    def setPlainText(self, text):
        self.setText(text)
        self.setToolTip(text)
        self.setVisible(bool(text))

    def toPlainText(self):
        return self.text()


class ReportPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS["space_8"])
        self.empty = QLabel("Chưa có dữ liệu trong khoảng này")
        self.empty.setObjectName("subtitle")
        layout.addWidget(self.empty)
        self.content = QWidget()
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        content.addWidget(QLabel("Tóm tắt ping"))
        self.summary = LightTable(3, 4)
        self.summary.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.summary.setHorizontalHeaderLabels(["MỐC", "RTT TRUNG BÌNH (ms)", "MẤT GÓI", "SỐ MẪU"])
        self.summary.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.summary.verticalHeader().setDefaultSectionSize(TOKENS["tool_row_height"])
        self.summary.setFixedHeight(TOKENS["report_summary_height"])
        content.addWidget(self.summary)
        self.diagnosis = QLabel()
        self.diagnosis.setWordWrap(True)
        content.addWidget(self.diagnosis)
        content.addWidget(QLabel("Traceroute gần nhất trong khoảng đã chọn"))
        self.route = TraceTable()
        self.route.setMinimumHeight(TOKENS["report_route_height"])
        content.addWidget(self.route, 1)
        layout.addWidget(self.content, 1)
        self.content.hide()

    def set_data(self, data):
        if data.get("error"):
            self.empty.setText(data["error"])
            self.empty.show()
            self.content.hide()
            return
        pings = data.get("pings", {})
        diagnoses, routes = data.get("diagnoses", []), data.get("routes", [])
        available = any(pings.values()) or diagnoses or routes
        self.empty.setText("Chưa có dữ liệu trong khoảng này")
        self.empty.setVisible(not bool(available))
        self.content.setVisible(bool(available))
        for row, (target, name) in enumerate((("router", "Router"), ("isp", "Hop sau gateway"), ("external", "Internet"))):
            samples = [sample for sample in pings.get(target, []) if sample.status in {"ok", "timeout"}]
            replies = [sample.rtt_ms for sample in samples if sample.rtt_ms is not None and math.isfinite(sample.rtt_ms)]
            average = sum(replies)/len(replies) if replies else None
            loss = f"{sum(sample.loss_pct for sample in samples)/len(samples):.1f}%" if samples else "—"
            for column, value in enumerate((name, fmt_ms(average, unit=False), loss, str(len(samples)))):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.summary.setItem(row, column, item)
        last = diagnoses[-1] if diagnoses else None
        self.diagnosis.setText(f"{verdict_label(last.verdict)} · {last.text}" if last else "Chưa có kết quả chẩn đoán trong khoảng này")
        self.route.set_hops(routes[-1]["hops"] if routes else [])
