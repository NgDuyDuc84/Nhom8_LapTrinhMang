"""Các trang đo đạc nhận dữ liệu từ signal/slot mạng hiện có."""
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QTableWidgetItem, QVBoxLayout, QWidget,
)
from ui.formatting import fmt_ms
from ui.theme import BADGES, LightTable, TOKENS


class TraceTable(LightTable):
    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels(["HOP", "ĐỊA CHỈ IP", "RTT (ms)", "GHI CHÚ"])
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.verticalHeader().setDefaultSectionSize(TOKENS["tool_row_height"])

    def set_hops(self, hops):
        self.setRowCount(len(hops))
        for row, hop in enumerate(hops):
            note = "Không phản hồi" if not hop.ip else "Độ trễ tăng" if hop.flagged else ""
            for column, value in enumerate((str(hop.ttl), hop.ip or "—", fmt_ms(hop.rtt_ms, unit=False), note)):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if hop.flagged and hop.ip:
                    item.setBackground(QColor(BADGES["warning"][0]))
                self.setItem(row, column, item)


class TracePanel(QWidget):
    def __init__(self, run, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(TOKENS["space_0"], TOKENS["space_8"], TOKENS["space_0"], TOKENS["space_0"])
        layout.setSpacing(TOKENS["space_6"])
        tools = QHBoxLayout()
        from config import SETTINGS
        self.target = QLineEdit(SETTINGS.get("external_target", "1.1.1.1"))
        self.target.setPlaceholderText("Địa chỉ đích")
        self.run_button = QPushButton("Chạy traceroute")
        self.run_button.setProperty("primary", True)
        self.run_button.clicked.connect(run)
        self.target.returnPressed.connect(run)
        self.runs = QComboBox()
        self.runs.setMinimumContentsLength(14)
        self.runs.currentIndexChanged.connect(self._select_run)
        self._history = []
        tools.addWidget(self.target, 1)
        tools.addWidget(self.run_button)
        tools.addWidget(self.runs)
        layout.addLayout(tools)
        self.status = QLabel("Chưa có lần đo traceroute.")
        self.status.setObjectName("subtitle")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = TraceTable()
        layout.addWidget(self.table, 1)

    def set_running(self, running):
        self.run_button.setEnabled(not running)
        self.target.setEnabled(not running)
        self.run_button.setText("Đang chạy…" if running else "Chạy traceroute")

    def set_history(self, records):
        self._history = list(reversed(records))
        self.runs.blockSignals(True)
        self.runs.clear()
        for record in self._history:
            self.runs.addItem(record["ts"].strftime("%d/%m %H:%M:%S"))
        self.runs.blockSignals(False)
        self._select_run(0)

    def _select_run(self, index):
        if 0 <= index < len(self._history):
            record = self._history[index]
            self.table.set_hops(record["hops"])
            self.status.setText(f"Lần đo: {record['ts']:%d/%m/%Y %H:%M:%S}")
        else:
            self.table.set_hops([])
            self.status.setText("Chưa có lần đo traceroute.")


class WifiPanel(QWidget):
    def __init__(self, run, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(TOKENS["space_0"], TOKENS["space_8"], TOKENS["space_0"], TOKENS["space_0"])
        layout.setSpacing(TOKENS["space_6"])
        tools = QHBoxLayout()
        self.status = QLabel("Chưa quét Wi-Fi.")
        self.status.setObjectName("subtitle")
        self.status.setSizePolicy(self.sizePolicy())
        self.status.setWordWrap(True)
        tools.addWidget(self.status, 1)
        self.run_button = QPushButton("Quét lại")
        self.run_button.clicked.connect(run)
        tools.addWidget(self.run_button)
        layout.addLayout(tools)
        self.table = LightTable(0, 4)
        self.table.setHorizontalHeaderLabels(["SSID", "BĂNG TẦN", "KÊNH", "TÍN HIỆU"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(TOKENS["tool_row_height"])
        layout.addWidget(self.table, 1)
        self.recommendation = QLabel()
        self.recommendation.setObjectName("subtitle")
        layout.addWidget(self.recommendation)

    def set_running(self, running):
        self.run_button.setEnabled(not running)
        self.run_button.setText("Đang quét…" if running else "Quét lại")

    def set_result(self, result):
        # Backend hiện phát chuỗi định dạng; chỉ tách các cột, không quét hay tính gợi ý lại.
        self.recommendation.clear()
        self.recommendation.setToolTip("")
        lines = str(result).splitlines()
        self.status.setText(lines[0] if lines else "Chưa có dữ liệu Wi-Fi.")
        self.status.setToolTip(str(result))
        networks = []
        for line in lines[1:]:
            parts = line.rsplit(" - ", 3)
            if len(parts) == 4 and parts[2].startswith("kênh "):
                signal = parts[3].replace(" (ước lượng)", "").replace("None dBm", "—")
                networks.append((parts[0] or "(Mạng ẩn)", "Chưa xác định" if parts[1] == "Unknown" else parts[1], parts[2].removeprefix("kênh "), signal))
            elif line.startswith("Gợi ý 2.4 GHz:"):
                self.recommendation.setText(line.split(". Ước lượng")[0])
                self.recommendation.setToolTip(line)
        self.table.setRowCount(len(networks))
        for row, network in enumerate(networks):
            for column, value in enumerate(network):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(row, column, item)
        self.set_running(False)
