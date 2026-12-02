"""Bounded desktop popups with individual callbacks and deferred delivery."""
from collections import deque, OrderedDict
from time import monotonic

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout


class NotificationPolicy:
    STARTUP_QUIET_SEC = 30
    WINDOW_SEC = 60
    MAX_NORMAL_PER_WINDOW = 5
    MAX_SEEN = 8192

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.started = clock()
        self.seen = OrderedDict()
        self.recent = deque()

    def retry_delay(self, danger=False, enabled=True, *, skip_startup=False):
        if danger or not enabled:
            return 0.0
        now = self.clock()
        while self.recent and now - self.recent[0][0] >= self.WINDOW_SEC:
            self.recent.popleft()
        delay = 0.0 if skip_startup else max(0.0, self.STARTUP_QUIET_SEC - (now - self.started))
        if len(self.recent) >= self.MAX_NORMAL_PER_WINDOW:
            delay = max(delay, self.recent[0][0] + self.WINDOW_SEC - now)
        return delay

    def accept(self, key, danger=False, enabled=True, *, skip_startup=False):
        if key in self.seen:
            return False
        # A deferred event is not delivered yet and must remain eligible later.
        if enabled and self.retry_delay(danger, skip_startup=skip_startup) > 0:
            return False
        self.seen[key] = None
        if len(self.seen) > self.MAX_SEEN:
            self.seen.popitem(last=False)
        if not enabled:
            return False
        if not danger:
            self.recent.append((self.clock(), key))
        return True

    def release(self, key):
        """A failed popup must not consume deduplication or rate budget."""
        self.seen.pop(key, None)
        self.recent = deque((stamp, entry) for stamp, entry in self.recent if entry != key)


class DesktopNotifications(QObject):
    MAX_VISIBLE = 3
    MAX_PENDING = 8192

    def __init__(self, parent):
        super().__init__(parent)
        self.policy = NotificationPolicy()
        self.cards = []
        self.pending = {}
        self._timers = {}
        self._keys = {}
        # Popups are top-level windows, so explicitly dispose them with their owner.
        parent.destroyed.connect(self.close_all)

    def defer(self, key, delay_seconds, callback):
        if key in self.pending:
            return True
        if len(self.pending) >= self.MAX_PENDING:
            return False  # All alerts remain available in the application's history.
        timer = QTimer(self)
        timer.setSingleShot(True)
        self.pending[key] = timer
        def deliver():
            if self.pending.get(key) is not timer:
                return
            self.pending.pop(key)
            timer.stop()
            timer.deleteLater()
            callback()
        timer.timeout.connect(deliver)
        timer.start(max(1, int(delay_seconds * 1000) + 50))
        return True

    def dismiss(self, key):
        timer = self.pending.pop(key, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        for card in list(self.cards):
            if self._keys.get(card) == key:
                self._remove(card, reposition=False)
        self.reposition()

    def _oldest_replaceable(self):
        return next((card for card in self.cards if not card.property("danger")), self.cards[0])

    def _remove(self, card, *, reposition=True):
        if card not in self.cards:
            return False
        self.cards.remove(card)
        self._timers.pop(card).stop()
        self._keys.pop(card, None)
        card.hide()
        card.deleteLater()
        if reposition:
            self.reposition()
        return True

    def show(self, message, callback, sound=True, danger=False, *, key=None):
        while len(self.cards) >= self.MAX_VISIBLE:
            self._remove(self._oldest_replaceable(), reposition=False)
        card = QFrame(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        card.setAttribute(Qt.WA_ShowWithoutActivating)
        card.setProperty("danger", danger)
        card.setStyleSheet("QFrame {background:#ffffff;color:#172033;border:1px solid #9aa9bd;border-radius:8px;} QLabel {border:0;color:#172033;} QPushButton {padding:6px;color:#172033;}")
        layout = QVBoxLayout(card)
        title = QLabel("NetGuard — " + ("Nghiêm trọng" if danger else "Thông báo"))
        layout.addWidget(title)
        label = QLabel(str(message)[:500])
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
        def clicked():
            if self._remove(card):
                callback()
        view.clicked.connect(clicked)
        dismiss.clicked.connect(lambda: self._remove(card))
        timer.timeout.connect(lambda: self._remove(card))
        card.resize(360, card.sizeHint().height())
        self.cards.append(card)
        self._timers[card] = timer
        self._keys[card] = key
        self.reposition()
        card.show()
        timer.start(15000 if danger else 10000)
        if sound:
            QApplication.beep()

    def _screen(self):
        parent = self.parent()
        if hasattr(parent, "screen"):
            return parent.screen()
        return QApplication.primaryScreen()

    def reposition(self):
        screen = self._screen()
        if not screen:
            return
        area = screen.availableGeometry()
        while len(self.cards) > 1 and sum(c.height() + 8 for c in self.cards) > area.height() - 24:
            self._remove(self._oldest_replaceable(), reposition=False)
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
        for card in list(self.cards):
            self._remove(card, reposition=False)
