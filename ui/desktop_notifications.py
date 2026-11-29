"""Desktop notifications with individual click callbacks; no native toast dependency."""
from collections import deque, OrderedDict
from time import monotonic
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout

class NotificationPolicy:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.started = clock()
        self.seen = OrderedDict()
        self.recent = deque()

    def accept(self, key, danger=False, enabled=True):
        if key in self.seen:
            return False
        self.seen[key] = None
        if len(self.seen) > 8192:
            self.seen.popitem(last=False)
        if not enabled:
            return False
        if danger:
            return True
        now = self.clock()
        if now - self.started < 30:
            return False
        while self.recent and now - self.recent[0] >= 60:
            self.recent.popleft()
        if len(self.recent) >= 5:
            return False
        self.recent.append(now)
        return True

class DesktopNotifications(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.policy = NotificationPolicy()
        self.cards = []
        self.pending = {}

    def show(self, message, callback, sound=True, danger=False):
        card = QFrame(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        card.setAttribute(Qt.WA_ShowWithoutActivating)
        card.setStyleSheet("QFrame {background:#ffffff;color:#172033;border:1px solid #9aa9bd;border-radius:8px;} QLabel {border:0;color:#172033;} QPushButton {padding:6px;color:#172033;}")
        layout = QVBoxLayout(card)
        title = QLabel("NetGuard — " + ("Nghiêm trọng" if danger else "Thông báo"))
        layout.addWidget(title)
        label = QLabel(message[:500])
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        row = QHBoxLayout()
        view = QPushButton("Xem cảnh báo")
        dismiss = QPushButton("Đóng")
        row.addWidget(view)
        row.addWidget(dismiss)
        layout.addLayout(row)
        timer = QTimer(card)
        timer.setSingleShot(True)
        def remove():
            if card in self.cards:
                self.cards.remove(card)
                timer.stop()
                card.hide()
                card.deleteLater()
                self.reposition()
        def clicked():
            remove()
            callback()
        view.clicked.connect(clicked)
        dismiss.clicked.connect(remove)
        timer.timeout.connect(remove)
        card.resize(360, card.sizeHint().height())
        self.cards.append(card)
        self.reposition()
        card.show()
        timer.start(15000 if danger else 10000)
        if sound:
            QApplication.beep()

    def reposition(self):
        screen = QApplication.primaryScreen()
        if not screen:
            return
        area = screen.availableGeometry()
        y = area.bottom() - 12
        for card in reversed(self.cards):
            y -= card.height()
            card.move(area.right() - card.width() - 12, max(area.top(), y))
            y -= 8

    def close_all(self):
        for timer in self.pending.values():
            timer.stop()
            timer.deleteLater()
        self.pending.clear()
        for card in self.cards:
            card.hide()
            card.deleteLater()
        self.cards.clear()
