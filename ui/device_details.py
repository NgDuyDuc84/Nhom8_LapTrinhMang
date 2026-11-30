"""Bảng và vùng chi tiết thiết bị; chỉ xử lý trình bày và tương tác UI."""
from PySide6.QtCore import Qt, QTimer, Signal, QRect
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QFrame, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QVBoxLayout, QHeaderView, QPlainTextEdit, QWidget, QGridLayout,
)

from extras.device_identity import device_title, manufacturer_label
from extras.mac_random import is_randomized
from ui.device_columns import DeviceColumn as Col
from ui.theme import LightTable, TOKENS
from ui.presence import PresenceStrip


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
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(Col.NAME, QHeaderView.Stretch)
        for column, width in (
            (Col.TYPE, 200),
            (Col.STATUS, 190),
            (Col.LAST_SEEN, 170),
            (Col.TRUSTED, TOKENS["trust_width"]),
            (Col.EXPAND, TOKENS["expander_width"]),
        ):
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
    history_requested = Signal()
    gateway_requested = Signal()

    def __init__(self, device, parent=None):
        super().__init__(parent)
        self.setObjectName("deviceDetails")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._rows, self._row_widgets = {}, {}
        self._fields = []
        self._fitting_rows = False
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(TOKENS["space_8"], TOKENS["space_4"], TOKENS["space_8"], TOKENS["space_4"])
        self._outer.setSpacing(TOKENS["space_4"])
        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(TOKENS["space_16"])
        self._grid.setVerticalSpacing(0)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1)
        self._outer.addLayout(self._grid)
        self.history_area = QWidget()
        history = QHBoxLayout(self.history_area)
        history.setContentsMargins(0, 0, 0, 0)
        history.addWidget(QLabel("Lịch sử 24 giờ"))
        self.presence_strip = PresenceStrip()
        history.addWidget(self.presence_strip, 1)
        detail = QPushButton("Xem chi tiết")
        detail.setObjectName("detailCopy")
        detail.clicked.connect(self.history_requested.emit)
        history.addWidget(detail)
        self._outer.addWidget(self.history_area)
        self.note_area = QFrame()
        self.note_area.setObjectName("detailRow")
        note_line = QHBoxLayout(self.note_area)
        note_line.setContentsMargins(0, TOKENS["space_4"], 0, TOKENS["space_4"])
        caption = QLabel("Ghi chú")
        caption.setFixedWidth(TOKENS["detail_compact_caption_width"])
        note_line.addWidget(caption)
        self.note = QPlainTextEdit()
        self.note.setObjectName("detailNote")
        self.note.setReadOnly(True)
        self.note.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.note.document().setDocumentMargin(0)
        note_line.addWidget(self.note, 1)
        edit = QPushButton("Sửa ghi chú")
        edit.setObjectName("detailCopy")
        edit.clicked.connect(self.edit_note_requested.emit)
        note_line.addWidget(edit)
        self._outer.addWidget(self.note_area)
        self.gateway_area = QWidget()
        gateway = QHBoxLayout(self.gateway_area)
        gateway.setContentsMargins(0, 0, 0, 0)
        self.gateway_notice = QLabel()
        self.gateway_notice.setObjectName("subtitle")
        gateway.addWidget(self.gateway_notice, 1)
        self.gateway_button = QPushButton("Đặt làm MAC mốc")
        self.gateway_button.setObjectName("detailCopy")
        self.gateway_button.clicked.connect(self.gateway_requested.emit)
        gateway.addWidget(self.gateway_button)
        self._outer.addWidget(self.gateway_area)
        self.gateway_area.hide()
        self.update_device(device)

    def update_device(self, device):
        fields = detail_fields(device)
        regular = [(key, value) for key, value in fields if key != "Ghi chú"]
        if [key for key, _ in regular] != [key for key in self._rows if key != "Ghi chú"]:
            while self._grid.count():
                old = self._grid.takeAt(0).widget()
                old.hide()
                old.deleteLater()
            self._rows.clear()
            self._row_widgets.clear()
            positions = [0, 0]
            for key, text in regular:
                column = 0 if key in ("Địa chỉ IP", "Địa chỉ MAC (Physical address)") else 1
                row = QFrame()
                row.setObjectName("detailRow")
                line = QHBoxLayout(row)
                line.setContentsMargins(0, TOKENS["space_4"], 0, TOKENS["space_4"])
                line.setSpacing(TOKENS["space_8"])
                caption = QLabel(key.replace(" (Physical address)", ""))
                caption.setFixedWidth(TOKENS["detail_compact_caption_width"])
                value = QLabel()
                value.setObjectName("detailValue")
                value.setTextFormat(Qt.PlainText)
                value.setWordWrap(False)
                value.setTextInteractionFlags(Qt.TextSelectableByMouse)
                value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                line.addWidget(caption)
                line.addWidget(value, 1)
                button = None
                if column == 0:
                    button = QPushButton("Sao chép")
                    button.setObjectName("detailCopy")
                    button.setAccessibleName(f"Sao chép {key}")
                    timer = QTimer(button)
                    timer.setSingleShot(True)
                    timer.timeout.connect(lambda b=button: b.setText("Sao chép"))
                    button.clicked.connect(lambda checked=False, v=value, b=button, t=timer: self._copy(v, b, t))
                    line.addWidget(button)
                self._grid.addWidget(row, positions[column], column)
                positions[column] += 1
                row.show()
                self._rows[key] = (value, button)
                self._row_widgets[key] = row
        for key, text in regular:
            self._rows[key][0].setProperty("fullText", text)
            self._rows[key][0].setText(text)
            self._rows[key][0].setToolTip(text)
        note_text = device.note or "Chưa có ghi chú"
        if self.note.toPlainText() != note_text:
            position = self.note.verticalScrollBar().value()
            self.note.setPlainText(note_text)
            self.note.verticalScrollBar().setValue(position)
        self.note.setProperty("empty", not bool(device.note))
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)
        self._rows["Ghi chú"] = (self.note, None)
        self._fields = fields
        self._fit_row_heights()

    def update_context(self, events, is_gateway):
        self.presence_strip.update_events(events)
        self.gateway_area.setVisible(is_gateway)
        self._fit_row_heights()

    def _fit_row_heights(self):
        if self._fitting_rows:
            return
        self._fitting_rows = True
        try:
            changed = False
            for key, (value, _) in self._rows.items():
                if key != "Ghi chú":
                    full = value.property("fullText") or value.text()
                    value.setText(value.fontMetrics().elidedText(full, Qt.ElideRight, max(1, value.width())))
            for row in self._row_widgets.values():
                if row.height() != TOKENS["compact_detail_row_height"]:
                    row.setFixedHeight(TOKENS["compact_detail_row_height"])
                    changed = True
            count = max(sum(key in ("Địa chỉ IP", "Địa chỉ MAC (Physical address)") for key in self._row_widgets),
                        sum(key not in ("Địa chỉ IP", "Địa chỉ MAC (Physical address)") for key in self._row_widgets))
            base = count * TOKENS["compact_detail_row_height"] + TOKENS["detail_extra_height"]
            if not self.gateway_area.isHidden():
                base += TOKENS["compact_detail_row_height"]
            maximum = max(TOKENS["note_min_height"], TOKENS["expander_max_height"] - base)
            needed = self.note.fontMetrics().boundingRect(QRect(0, 0, max(1, self.note.viewport().width()), 100000),
                                                         Qt.TextWordWrap, self.note.toPlainText()).height() + TOKENS["space_8"]
            height = min(TOKENS["note_max_height"], maximum, max(TOKENS["note_min_height"], needed))
            if self.note.height() != height:
                self.note.setFixedHeight(height)
                changed = True
            self._outer.invalidate()
            self._outer.activate()
            if changed:
                self.height_changed.emit()
        finally:
            self._fitting_rows = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_row_heights()

    @staticmethod
    def _copy(value, button, timer):
        QApplication.clipboard().setText(value.property("fullText") or value.text())
        button.setText("Đã chép")
        timer.start(1500)
