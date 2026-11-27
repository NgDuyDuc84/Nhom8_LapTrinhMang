"""Bảng và vùng chi tiết thiết bị; chỉ xử lý trình bày và tương tác UI."""
from PySide6.QtCore import Qt, QTimer, Signal, QRect
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QFrame, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QVBoxLayout, QHeaderView, QPlainTextEdit,
)

from extras.device_identity import device_title, manufacturer_label
from extras.mac_random import is_randomized
from ui.device_columns import DeviceColumn as Col
from ui.theme import LightTable, TOKENS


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

    def configure_columns(self):
        header = self.horizontalHeader()
        header.setMinimumSectionSize(TOKENS["expander_width"])
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(Col.NAME, QHeaderView.Stretch)
        for column, width in ((Col.TRUSTED, TOKENS["trust_width"]), (Col.EXPAND, TOKENS["expander_width"])):
            header.setSectionResizeMode(column, QHeaderView.Fixed)
            self.setColumnWidth(column, width)


def detail_fields(device):
    """Chỉ trình bày thông tin có thật, không tạo nhãn thay thế cho dữ liệu thiếu."""
    fields = []
    if device.ip:
        fields.append(("Địa chỉ IP", device.ip))
    if device.mac:
        fields.append(("Địa chỉ MAC (Physical address)", device.mac))
    if device.manufacturer or (device.vendor and device.vendor != "Unknown" and not is_randomized(device.mac)):
        fields.append(("Nhà sản xuất", manufacturer_label(device)))
    identity = device.hostname or device.discovered_name
    parts = [identity] if identity and identity != device_title(device) else []
    if device.services:
        parts.append(", ".join(device.services))
    if parts:
        fields.append(("Tên máy / dịch vụ", " · ".join(parts)))
    if device.first_seen:
        fields.append(("Thấy lần đầu", device.first_seen.strftime("%d/%m/%Y %H:%M:%S")))
    fields.append(("Ghi chú", device.note or "Chưa có ghi chú"))
    return fields


class DeviceDetailsWidget(QFrame):
    edit_note_requested = Signal()
    height_changed = Signal()

    def __init__(self, device, parent=None):
        super().__init__(parent)
        self.setObjectName("deviceDetails")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._rows = {}
        self._fields = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(TOKENS["space_14"], TOKENS["space_4"], TOKENS["space_14"], TOKENS["space_4"])
        self._layout.setSpacing(TOKENS["space_0"])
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
                line.setContentsMargins(TOKENS["space_0"], TOKENS["space_4"], TOKENS["space_0"], TOKENS["space_4"])
                line.setSpacing(TOKENS["space_16"])
                caption = QLabel(key)
                caption.setObjectName("detailCaption")
                button = None
                if key == "Ghi chú":
                    # Nội dung chiếm toàn hàng, có cuộn riêng và dùng lại hộp thoại lưu hiện có.
                    note_layout = QVBoxLayout()
                    note_header = QHBoxLayout()
                    edit = QPushButton("Sửa ghi chú")
                    edit.setObjectName("detailCopy")
                    edit.clicked.connect(self.edit_note_requested.emit)
                    note_header.addWidget(caption)
                    note_header.addStretch()
                    note_header.addWidget(edit)
                    note_layout.addLayout(note_header)
                    value = QPlainTextEdit()
                    value.setObjectName("detailNote")
                    value.setReadOnly(True)
                    value.setLineWrapMode(QPlainTextEdit.WidgetWidth)
                    value.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                    value.setMaximumHeight(TOKENS["note_max_height"])
                    value.setMinimumHeight(TOKENS["note_min_height"])
                    note_layout.addWidget(value)
                    line.addLayout(note_layout)
                else:
                    caption.setMinimumWidth(TOKENS["detail_caption_width"])
                    value = QLabel()
                    value.setObjectName("detailValue")
                    value.setTextFormat(Qt.PlainText)
                    value.setTextInteractionFlags(Qt.TextSelectableByMouse)
                    value.setWordWrap(True)
                    value.setMinimumWidth(0)
                    value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                    line.addWidget(caption)
                    line.addWidget(value, 1)
                    if key in ("Địa chỉ IP", "Địa chỉ MAC (Physical address)"):
                        button = QPushButton("Sao chép")
                        button.setObjectName("detailCopy")
                        button.setAccessibleName(f"Sao chép {key}")
                        timer = QTimer(button)
                        timer.setSingleShot(True)
                        timer.timeout.connect(lambda b=button: b.setText("Sao chép"))
                        button.clicked.connect(lambda checked=False, v=value, b=button, t=timer: self._copy(v, b, t))
                        line.addWidget(button)
                self._layout.addWidget(row)
                row.show()
                self._rows[key] = (value, button)
        for key, text in fields:
            value, _ = self._rows[key]
            if key == "Ghi chú":
                if value.toPlainText() != text:
                    position = value.verticalScrollBar().value()
                    value.setPlainText(text)
                    value.verticalScrollBar().setValue(position)
                empty = not bool(device.note)
                if value.property("empty") != empty:
                    value.setProperty("empty", empty)
                    value.style().unpolish(value)
                    value.style().polish(value)
            else:
                value.setText(text)
            value.setToolTip(text)
        self._fields = fields
        self._fit_note_height()
        self._layout.activate()

    def _fit_note_height(self):
        if "Ghi chú" not in self._rows:
            return
        value, _ = self._rows["Ghi chú"]
        bounds = value.fontMetrics().boundingRect(
            QRect(0, 0, max(1, value.viewport().width()), 100000), Qt.TextWordWrap, value.toPlainText())
        height = min(TOKENS["note_max_height"], max(TOKENS["note_min_height"], bounds.height() + TOKENS["space_8"]))
        if value.height() != height:
            value.setFixedHeight(height)
            self._layout.invalidate()
            self._layout.activate()
            self.height_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_note_height()

    @staticmethod
    def _copy(value, button, timer):
        QApplication.clipboard().setText(value.text())
        button.setText("Đã chép")
        timer.start(1500)
