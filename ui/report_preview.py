"""Xem trước báo cáo dùng lại các hàm đọc hiện có, không sửa dữ liệu hay luồng xuất PDF."""
from datetime import datetime, timedelta
import math
from PySide6.QtCore import QObject, QRunnable, Signal, Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QHBoxLayout, QFrame, QWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QSizePolicy
from core.network_context import network_scope
from core.simulation_summary import read_simulation_summary
from db import repository
from ui.diagnostic_tools import TraceTable
from ui.history_views import read_route_range
from ui.formatting import fmt_ms, verdict_label
from ui.theme import LightTable, TOKENS, badge_stylesheet
from ui.report_widgets import ReportTableDelegate, numeric_font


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
                "diagnoses": repository.get_diagnoses(start, end), "routes": read_route_range(start, end),
                "simulation": read_simulation_summary(start, end)}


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


class SimulationSummary(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)
        self.table = LightTable(0, 4)
        self.table.setHorizontalHeaderLabels(["THỜI ĐIỂM", "SỰ KIỆN MÔ PHỎNG", "KẾT QUẢ QUAN SÁT", "CẢNH BÁO MỚI"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(TOKENS["tool_row_height"])
        self.table.setMinimumHeight(160)
        self.table.setMaximumHeight(240)
        layout.addWidget(self.table)
        self.hide()

    def set_data(self, summary):
        self.setVisible(bool(summary))
        if not summary:
            self.table.setRowCount(0)
            return
        self.caption.setText(f"Tổng kết mô phỏng trong khoảng đã chọn · {summary['scenario_count']} kịch bản · "
                             f"{summary['recoveries']} lần phục hồi · {summary['alert_count']} cảnh báo · "
                             f"{summary['sample_count']} mẫu ping")
        events = summary["events"][-100:]
        self.caption.setToolTip(f"Hiện {len(events)}/{len(summary['events'])} sự kiện gần nhất; PDF gồm toàn bộ sự kiện trong khoảng đã chọn.")
        self.table.setRowCount(len(events))
        for row, event in enumerate(events):
            values = (datetime.fromisoformat(event["ts"]).strftime("%H:%M:%S"), event["label"],
                      f"Phát hiện {event['alert_count']} cảnh báo" if event["alert_count"] else verdict_label(event["verdict"]),
                      str(event["alert_count"]))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(event["diagnosis"] + ("\n" + event["detail"] if event["detail"] else ""))
                self.table.setItem(row, column, item)


class ReportPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS["space_8"])
        self.simulation_summary = SimulationSummary()
        layout.addWidget(self.simulation_summary)
        self.empty = QLabel("Chưa có dữ liệu trong khoảng này")
        self.empty.setObjectName("subtitle")
        layout.addWidget(self.empty)
        self.content = QWidget()
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(10)
        self.summary_card, summary_layout, summary_header = self._card("Tóm tắt ping")
        self.status_chip = QLabel()
        self.status_chip.setTextFormat(Qt.PlainText)
        self.status_chip.setFixedHeight(24)
        summary_header.addWidget(self.status_chip, 0, Qt.AlignVCenter)
        self.summary = LightTable(3, 4)
        self.summary.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.summary.setHorizontalHeaderLabels(["MỐC", "RTT TRUNG BÌNH (ms)", "MẤT GÓI", "SỐ MẪU"])
        self.summary.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._style_table(self.summary, numeric_columns=(1, 2, 3))
        self.summary.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.summary.setFixedHeight(36 + 3 * TOKENS["report_row_height"])
        summary_layout.addWidget(self.summary)
        content.addWidget(self.summary_card)
        self.diagnosis = QLabel()
        self.diagnosis.setTextFormat(Qt.PlainText)
        self.diagnosis.setProperty("reportSubtitle", True)
        self.diagnosis.setWordWrap(True)
        content.addWidget(self.diagnosis)
        self.route_card, route_layout, _ = self._card("Traceroute gần nhất", "trong khoảng đã chọn")
        self.route_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.route = TraceTable()
        self.route.setProperty("reportTrace", True)
        self._style_table(self.route, numeric_columns=(0, 2))
        self.route.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.route.setColumnWidth(0, 72)
        self.route.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.route.setColumnWidth(2, 160)
        self.route.setColumnWidth(3, 220)
        self.route.setMinimumHeight(76)
        route_layout.addWidget(self.route, 1)
        content.addWidget(self.route_card, 1)
        content.addStretch(0)
        layout.addWidget(self.content, 1)
        self.content.hide()

    @staticmethod
    def _card(title, subtitle=None):
        card = QFrame()
        card.setObjectName("reportCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(1, 1, 1, 8)
        layout.setSpacing(0)
        heading = QWidget()
        heading.setFixedHeight(40)
        header = QHBoxLayout(heading)
        header.setContentsMargins(14, 0, 14, 0)
        header.setSpacing(6)
        label = QLabel(title)
        label.setProperty("reportTitle", True)
        header.addWidget(label)
        if subtitle:
            caption = QLabel(subtitle)
            caption.setProperty("reportSubtitle", True)
            header.addWidget(caption)
        header.addStretch()
        layout.addWidget(heading)
        return card, layout, header

    @staticmethod
    def _style_table(table, numeric_columns):
        table.setItemDelegate(ReportTableDelegate(table))
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setAlternatingRowColors(False)
        table.verticalHeader().setDefaultSectionSize(TOKENS["report_row_height"])
        table.horizontalHeader().setFixedHeight(36)
        for column in numeric_columns:
            table.horizontalHeaderItem(column).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def set_data(self, data):
        self.simulation_summary.set_data(data.get("simulation"))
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
                if column > 0:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    item.setFont(numeric_font())
                self.summary.setItem(row, column, item)
        last = diagnoses[-1] if diagnoses else None
        self.status_chip.setText(verdict_label(last.verdict) if last else verdict_label("unknown"))
        tone = "success" if last and last.verdict == "ok" else "danger" if last and last.verdict != "unknown" else "offline"
        self.status_chip.setStyleSheet(badge_stylesheet(tone, compact=True))
        self.diagnosis.setText(last.text if last else "Chưa có kết quả chẩn đoán trong khoảng này")
        self.route.set_hops(routes[-1]["hops"] if routes else [])
        for row in range(self.route.rowCount()):
            for column in (0, 2):
                item = self.route.item(row, column)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                item.setFont(numeric_font())
        self.route_card.setMaximumHeight(40 + 36 + max(1, self.route.rowCount()) * TOKENS["report_row_height"]
                                        + 9 + 2 * self.route_card.frameWidth())
