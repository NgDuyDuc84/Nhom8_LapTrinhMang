"""Keep service transitions, demo scans and quick checks off the GUI thread."""
from PySide6.QtCore import QObject, QRunnable, Signal


class NetworkTaskSignals(QObject):
    progress = Signal(object)
    finished = Signal(object)


class NetworkTask(QRunnable):
    def __init__(self, request, kind, context, work):
        super().__init__()
        self.request, self.kind, self.context, self.work = request, kind, context, work
        self.signals = NetworkTaskSignals()

    def run(self):
        payload = {"request": self.request, "kind": self.kind, "context": self.context}
        try:
            payload["result"] = self.work(lambda step: self.signals.progress.emit({
                **payload, "step": step}))
        except Exception as exc:
            payload["error"] = str(exc)
        self.signals.finished.emit(payload)
