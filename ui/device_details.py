"""Bảng và vùng chi tiết thiết bị; chỉ xử lý trình bày và tương tác UI."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QFrame, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QVBoxLayout,
)

from extras.device_identity import effective_type, manufacturer_label, type_label
from extras.mac_random import is_randomized
from ui.device_columns import DeviceColumn as Col
from ui.theme import LightTable


class DeviceTable(LightTable):
    details_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)

    def keyPressEvent(self, event):
        # Giữ phím Space để đổi Tin cậy khi ô checkbox đang có focus.
        if (event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)
                and not event.modifiers() and self.state() != QAbstractItemView.EditingState
                and not (self.currentColumn() == Col.TRUSTED and event.key() == Qt.Key_Space)):
            item = self.item(self.currentRow(), Col.NAME)
            if item and item.data(Qt.UserRole):
                self.details_requested.emit(item.data(Qt.UserRole))
                event.accept()
                return
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.columnCount() != len(Col):
            return
        # Các cột co theo viewport để chevron luôn nằm trong cửa sổ.
        fixed = {Col.TRUSTED: 72, Col.EXPAND: 40}
        weights = {Col.NAME: 1.4, Col.TYPE: 1.15, Col.MANUFACTURER: 1.1,
                   Col.STATUS: 1.6, Col.LAST_SEEN: 1.05, Col.NOTE: .7}
        available = max(0, self.viewport().width() - sum(fixed.values()))
        total = sum(weights.values())
        used = 0
        for column, weight in weights.items():
            width = int(available * weight / total)
            self.setColumnWidth(column, width)
            used += width
        for column, width in fixed.items():
            self.setColumnWidth(column, width)
        self.setColumnWidth(Col.NAME, self.columnWidth(Col.NAME) + available - used)


def detail_fields(device):
    """Chỉ trình bày thông tin có thật, không tạo nhãn thay thế cho dữ liệu thiếu."""
    fields = []
    if device.ip:
        fields.append(("Địa chỉ IP", device.ip))
    if device.mac:
        fields.append(("Địa chỉ MAC (Physical address)", device.mac))
    if device.manufacturer or (device.vendor and device.vendor != "Unknown" and not is_randomized(device.mac)):
        fields.append(("Nhà sản xuất", manufacturer_label(device)))
    if device.hostname or device.discovered_name:
        fields.append(("Tên máy", device.hostname or device.discovered_name))
    if effective_type(device) != "unknown":
        fields.append(("Loại thiết bị", type_label(device)))
    for label, stamp in (("Thấy lần đầu", device.first_seen), ("Thấy gần nhất", device.last_seen)):
        if stamp:
            fields.append((label, stamp.strftime("%d/%m/%Y %H:%M:%S")))
    return fields


class DeviceDetailsWidget(QFrame):
    def __init__(self, device, parent=None):
        super().__init__(parent)
        self.setObjectName("deviceDetails")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._rows = {}
        self._fields = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(14, 4, 14, 4)
        self._layout.setSpacing(0)
        self.update_device(device)

    def update_device(self, device):
        fields = detail_fields(device)
        if [key for key, _ in fields] != [key for key, _ in self._fields]:
            while self._layout.count():
                previous = self._layout.takeAt(0).widget()
                previous.hide()
                previous.deleteLater()
            self._rows.clear()
            for index, (key, _) in enumerate(fields):
                row = QFrame()
                row.setObjectName("detailFirstRow" if index == 0 else "detailRow")
                line = QHBoxLayout(row)
                line.setContentsMargins(0, 4, 0, 4)
                line.setSpacing(16)
                caption = QLabel(key)
                caption.setObjectName("detailCaption")
                caption.setMinimumWidth(235)
                value = QLabel()
                value.setObjectName("detailValue")
                value.setTextFormat(Qt.PlainText)
                value.setTextInteractionFlags(Qt.TextSelectableByMouse)
                value.setWordWrap(True)
                value.setMinimumWidth(0)
                value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                button = QPushButton("Sao chép")
                button.setObjectName("detailCopy")
                button.setAccessibleName(f"Sao chép {key}")
                timer = QTimer(button)
                timer.setSingleShot(True)
                timer.timeout.connect(lambda b=button: b.setText("Sao chép"))
                button.clicked.connect(lambda checked=False, v=value, b=button, t=timer: self._copy(v, b, t))
                line.addWidget(caption)
                line.addWidget(value, 1)
                line.addWidget(button)
                self._layout.addWidget(row)
                row.show()
                self._rows[key] = (value, button)
        for key, text in fields:
            value, _ = self._rows[key]
            value.setText(text)
            value.setToolTip(text)
        self._fields = fields
        self._layout.activate()

    @staticmethod
    def _copy(value, button, timer):
        QApplication.clipboard().setText(value.text())
        button.setText("Đã chép")
        timer.start(1500)
