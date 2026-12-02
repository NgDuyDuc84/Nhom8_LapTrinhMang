"""Thẻ kết quả chẩn đoán; chỉ trình bày snapshot từ bộ đo hiện có."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout

from ui.theme import BADGES, TOKENS


class MeasurementCard(QFrame):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("measurementCard")
        self.setFixedHeight(100)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        heading = QHBoxLayout()
        heading.setSpacing(4)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("measurementTitle")
        self.status_label = QLabel("Chưa đo")
        self.status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        heading.addWidget(self.title_label)
        heading.addWidget(self.status_label, 1)
        layout.addLayout(heading)
        self.rtt_label = QLabel("—")
        self.rtt_label.setObjectName("measurementRtt")
        layout.addWidget(self.rtt_label)
        self.address_label = QLabel("—")
        self.detail_label = QLabel("Chưa đo trong phiên")
        for label in (self.address_label, self.detail_label):
            label.setTextFormat(Qt.PlainText)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            layout.addWidget(label)
        self.setStyleSheet(f"""
            QFrame#measurementCard {{ background: white; border: 1px solid {TOKENS['border']}; border-radius: 6px; }}
            QFrame#measurementCard[tone="danger"] {{ background: #fff7f7; border-color: #fecaca; }}
            QFrame#measurementCard QLabel {{ font-size: 10px; border: none; background: transparent; }}
            QFrame#measurementCard QLabel#measurementTitle {{ font-size: 11px; font-weight: 600; }}
            QFrame#measurementCard QLabel#measurementRtt {{ font-size: 22px; font-weight: 600; }}
        """)

    def set_measurement(self, address, rtt, status, detail, tone="offline"):
        self.address_label.setText(address or "—")
        self.rtt_label.setText(rtt)
        self.status_label.setText(status)
        self.detail_label.setText(detail)
        color = BADGES[tone][1]
        self.status_label.setStyleSheet(f"color: {color};")
        self.detail_label.setStyleSheet(f"color: {color if tone == 'danger' else TOKENS['secondary']};")
        for label in (self.address_label, self.status_label, self.detail_label):
            label.setToolTip(label.text())
        self.setToolTip(f"{self.title_label.text()}\n{address or '—'}\n{rtt}\n{status}\n{detail}")
        if self.property("tone") != tone:
            self.setProperty("tone", tone)
            self.style().unpolish(self)
            self.style().polish(self)
