from PySide6.QtWidgets import QApplication, QPushButton
from ui.desktop_notifications import DesktopNotifications

def test_popup_callbacks_and_cleanup(monkeypatch):
    app = QApplication.instance() or QApplication([])
    manager = DesktopNotifications(app)
    calls = []
    sounds = []
    monkeypatch.setattr(QApplication, "beep", lambda: sounds.append(True))
    manager.show("Co 40 thiet bi moi", lambda: calls.append("group40"), False)
    manager.show("Danger", lambda: calls.append("danger"), True, True)
    assert len(manager.cards) == 2
    assert sounds == [True]
    manager.cards[0].findChildren(QPushButton)[0].click()
    assert calls == ["group40"]
    manager.cards[0].findChildren(QPushButton)[0].click()
    assert calls == ["group40", "danger"]
    manager.show("Test", lambda: None, False)
    manager.close_all()
    assert not manager.cards and not manager.pending
