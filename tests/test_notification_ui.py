
from PySide6.QtWidgets import QApplication
from models import Alert
from ui.alert_widgets import AlertGroupRow, AlertRow


def test_group_card_widget():
    app = QApplication.instance() or QApplication([])

    opened = []
    selected = []

    alert = Alert(
        level="warning",
        message="TEST DEVICE",
        kind="stranger",
        group_id="test-group",
    )

    card = AlertGroupRow(
        alert,
        40,
        selected.append,
        lambda: opened.append(True),
    )

    expected = "C\u00f3 40 thi\u1ebft b\u1ecb m\u1edbi"

    assert card.message.text() == expected

    print("Group title for 40 devices: PASS")

    card.details_button.click()

    assert opened == [True]

    print("Group details button: PASS")

    card.checkbox.setChecked(True)

    assert selected == [True]

    print("Group selection: PASS")

    size = card.fitting_size(800)

    assert size.width() > 0
    assert size.height() > 0

    print("Group card sizing: PASS")

    card.close()


def test_individual_danger_card():
    app = QApplication.instance() or QApplication([])

    alert = Alert(
        level="danger",
        message="TEST GATEWAY ALERT",
        kind="gateway_change",
    )

    card = AlertRow(alert, lambda checked: None)

    assert card.message.text() == "TEST GATEWAY ALERT"
    assert not hasattr(card, "details_button")

    print("Individual danger card preserved: PASS")

    card.close()
