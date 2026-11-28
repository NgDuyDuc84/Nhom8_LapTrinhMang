"""Hiển thị các quan sát hiện diện theo giờ, không suy đoán khoảng chưa giám sát."""
from datetime import timedelta
from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget, QToolTip
from models import now
from ui.theme import TOKENS


class PresenceStrip(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(TOKENS["presence_height"])
        self.setMouseTracking(True)
        self.update_events([])

    def update_events(self, events):
        self.start = now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
        self.states = []
        for index in range(24):
            begin = self.start + timedelta(hours=index)
            values = [state for stamp, state in events if begin <= stamp < begin + timedelta(hours=1)]
            self.states.append(True if True in values else False if False in values else None)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if all(state is None for state in self.states):
            painter.setPen(QColor(TOKENS["secondary"]))
            painter.drawText(self.rect(), Qt.AlignVCenter, "Chưa có dữ liệu")
            return
        gap = TOKENS["space_2"]
        width = (self.width() - 23 * gap) / 24
        painter.setPen(Qt.NoPen)
        for index, state in enumerate(self.states):
            color = TOKENS["presence_online"] if state is True else TOKENS["presence_offline"] if state is False else TOKENS["presence_unknown"]
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(index * (width + gap), TOKENS["space_4"], width,
                                          self.height() - 2 * TOKENS["space_4"]), TOKENS["space_2"], TOKENS["space_2"])

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            index = min(23, max(0, int(event.pos().x() * 24 / max(1, self.width()))))
            begin = self.start + timedelta(hours=index)
            state = self.states[index]
            text = "Có online" if state is True else "Offline" if state is False else "Không có dữ liệu"
            QToolTip.showText(event.globalPos(), f"{begin:%d/%m %H:00}–{begin + timedelta(hours=1):%H:00}: {text}", self)
            return True
        return super().event(event)
