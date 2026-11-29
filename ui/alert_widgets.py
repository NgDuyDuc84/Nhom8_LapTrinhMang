"""Thẻ cảnh báo giữ cơ chế chọn của QListWidget, chỉ ánh xạ cách trình bày."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QVBoxLayout
from ui.theme import TOKENS


def alert_presentation(alert):
    message = alert.message.split(":", 1)[1].strip() if alert.message.casefold().startswith("scan:") else alert.message
    operational = alert.kind.startswith("service:") or alert.kind in {"scan_cancelled", "connection_changed"}
    operational = operational or alert.message.lower().startswith("scan:") or any(text in message.casefold() for text in ("đã hủy quét", "phiên kết nối đã thay đổi", "phiên kết nối thay đổi"))
    tone = "info" if operational else "danger" if alert.level == "danger" else "warning" if alert.level == "warning" else "info"
    return {"info": "Thông tin", "warning": "Cảnh báo", "danger": "Nghiêm trọng"}[tone], tone, message


class AlertRow(QFrame):
    def __init__(self, alert, choose, parent=None):
        super().__init__(parent)
        self.setObjectName("alertRow")
        level, tone, message = alert_presentation(alert)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(TOKENS["space_12"], TOKENS["space_8"], TOKENS["space_12"], TOKENS["space_8"])
        self.checkbox = QCheckBox()
        self.checkbox.setAccessibleName("Chọn cảnh báo")
        self.checkbox.toggled.connect(choose)
        layout.addWidget(self.checkbox, 0, Qt.AlignTop)
        contents = QVBoxLayout()
        header = QHBoxLayout()
        badge = QLabel(level)
        badge.setObjectName("alertSeverity")
        badge.setProperty("tone", tone)
        badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        header.addWidget(badge)
        stamp = QLabel(alert.ts.strftime("%d/%m %H:%M:%S") + (" · Đã xử lý" if alert.acknowledged else ""))
        stamp.setObjectName("subtitle")
        stamp.setAttribute(Qt.WA_TransparentForMouseEvents)
        header.addWidget(stamp)
        header.addStretch()
        contents.addLayout(header)
        self.message = QLabel(message)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.PlainText)
        self.message.setAttribute(Qt.WA_TransparentForMouseEvents)
        contents.addWidget(self.message)
        layout.addLayout(contents, 1)

    def fitting_size(self, width):
        text_width = max(1, width - TOKENS["alert_content_inset"])
        return QSize(0, max(TOKENS["alert_min_height"], self.message.heightForWidth(text_width) + TOKENS["alert_row_extra_height"]))

    def set_selected(self, selected):
        self.checkbox.blockSignals(True)
        self.checkbox.setChecked(selected)
        self.checkbox.blockSignals(False)
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)


class AlertGroupRow(AlertRow):
    def __init__(self, alert, count, choose, open_group, parent=None):
        from dataclasses import replace
        from PySide6.QtWidgets import QPushButton

        summary = replace(
            alert,
            message=f"\u0043\u00f3 {count} thi\u1ebft b\u1ecb m\u1edbi"
        )

        super().__init__(summary, choose, parent)

        self.details_button = QPushButton(
            f"Xem chi ti\u1ebft {count} thi\u1ebft b\u1ecb"
        )

        self.details_button.clicked.connect(
            lambda checked=False: open_group()
        )

        self.layout().addWidget(
            self.details_button, 0, Qt.AlignVCenter
        )

    def fitting_size(self, width):
        button_width = self.details_button.sizeHint().width()
        size = super().fitting_size(
            max(1, width - button_width - 12)
        )

        return QSize(
            width,
            max(size.height(), self.details_button.sizeHint().height() + 16)
        )
