"""Notification lifecycle, throttled delivery and acknowledgement acceptance tests."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QRect
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QListWidget, QPushButton, QWidget

from backend import Backend
from core.interfaces import NetInterface
from core.network_context import network_scope
from db import database, repository
from models import Alert
from ui.desktop_notifications import DesktopNotifications, NotificationPolicy
from ui.main_window import MainWindow


@pytest.fixture
def notification_ui():
    app = QApplication.instance() or QApplication([])
    backend = Backend()
    backend._scoped = True
    iface = NetInterface("Wi-Fi", "test", "192.168.1.9", "255.255.255.0", "192.168.1.1",
                         "00:11:22:33:44:55", False, True, 7, "home", "adapter")
    backend._emit_connection(iface)
    ui = MainWindow(backend)
    clock = [0.0]
    ui.notifications.policy = NotificationPolicy(lambda: clock[0])
    ui.notification_values.update(notifications_enabled=True, notification_sound=False)
    yield app, backend, ui, iface, clock
    ui._is_exiting = True
    ui.close()
    backend.stop()
    ui.deleteLater()
    app.processEvents()


def save(backend, alert):
    with network_scope(backend.get_alert_context()["network_id"]):
        repository.add_alert(alert)
    return replace(alert, network_id=backend.get_alert_context()["network_id"])


def deliver_pending(ui):
    for timer in list(ui.notifications.pending.values()):
        timer.timeout.emit()


def test_startup_policy_does_not_permanently_consume_undelivered_key():
    clock = [0]
    policy = NotificationPolicy(lambda: clock[0])
    assert not policy.accept("startup")
    clock[0] = 31
    assert policy.accept("startup")


def test_rate_limit_can_retry_after_window_expires():
    clock = [0]
    policy = NotificationPolicy(lambda: clock[0])
    clock[0] = 31
    assert all(policy.accept(i) for i in range(5))
    assert not policy.accept("sixth")
    clock[0] = 92
    assert policy.accept("sixth")


def test_profile_change_clears_visible_and_pending_notifications(notification_ui):
    _, backend, ui, iface, _ = notification_ui
    alert = save(backend, Alert("warning", "New device", kind="stranger", group_id="batch"))
    ui.on_alert_raised(alert)
    assert ui.notifications.pending
    ui.notifications.show("Old network popup", lambda: None, sound=False)
    backend._emit_connection(replace(iface, profile_id="other"))
    assert not ui.notifications.cards
    assert not ui.notifications.pending


def test_acked_group_is_not_delivered_after_startup_delay(notification_ui, monkeypatch):
    _, backend, ui, _, clock = notification_ui
    shown = Mock()
    monkeypatch.setattr(ui.notifications, "show", shown)
    alert = save(backend, Alert("warning", "New device", kind="stranger", group_id="batch"))
    ui.on_alert_raised(alert)
    backend.acknowledge_alert_group("batch", context=backend.get_alert_context())
    clock[0] = 31
    deliver_pending(ui)
    shown.assert_not_called()


def test_individual_warning_waits_for_startup_instead_of_disappearing(notification_ui, monkeypatch):
    _, backend, ui, _, clock = notification_ui
    shown = Mock()
    monkeypatch.setattr(ui.notifications, "show", shown)
    alert = save(backend, Alert("warning", "Listener failed", kind="service:arp"))
    ui.on_alert_raised(alert)
    assert len(ui.notifications.pending) == 1
    clock[0] = 31
    deliver_pending(ui)
    shown.assert_called_once()
    assert shown.call_args.args[0] == "Listener failed"


def test_popup_group_count_excludes_already_processed_members(notification_ui, monkeypatch):
    _, backend, ui, _, clock = notification_ui
    shown = Mock()
    monkeypatch.setattr(ui.notifications, "show", shown)
    first = save(backend, Alert("warning", "Device A", kind="stranger", group_id="batch"))
    second = save(backend, Alert("warning", "Device B", kind="stranger", group_id="batch"))
    backend.acknowledge_alert(first.id, context=backend.get_alert_context())
    clock[0] = 31
    ui.on_alert_raised(second)
    assert shown.call_args.args[0] == "Có 1 thiết bị mới"


def test_deleted_alert_and_empty_group_do_not_create_popup(notification_ui, monkeypatch):
    _, backend, ui, _, clock = notification_ui
    clock[0] = 31
    shown = Mock()
    monkeypatch.setattr(ui.notifications, "show", shown)
    for group in ("", "missing-group"):
        ui.on_alert_raised(Alert("danger", "Expired alert", id=999, group_id=group,
                                network_id=backend.get_alert_context()["network_id"]))
    shown.assert_not_called()


def test_acknowledgement_from_ui_dismisses_its_popup(notification_ui):
    _, backend, ui, _, clock = notification_ui
    clock[0] = 31
    alert = save(backend, Alert("danger", "Gateway changed", kind="gateway_change"))
    ui.on_alert_raised(alert)
    assert len(ui.notifications.cards) == 1
    ui.alert_list.setCurrentRow(0)
    ui.acknowledge_selected_alert()
    assert not ui.notifications.cards


def test_danger_burst_keeps_visible_popup_count_bounded(notification_ui):
    _, backend, ui, _, _ = notification_ui
    for i in range(12):
        ui.on_alert_raised(save(backend, Alert("danger", f"Gateway event {i}", kind="gateway_change")))
    assert len(ui.notifications.cards) <= 3
    assert len(backend.get_alerts()) == 12


def test_danger_with_group_id_remains_individual_and_cannot_be_bulk_acknowledged():
    danger = Alert("danger", "Gateway changed", kind="gateway_change", group_id="batch")
    repository.add_alert(danger)
    repository.add_alert(Alert("warning", "New device", kind="stranger", group_id="batch"))
    cards = repository.list_alert_cards()
    assert len(cards) == 2
    assert next(a for a, count in cards if a.level == "danger").group_id == ""
    repository.acknowledge_alert_group("batch")
    assert not repository.notification_target(danger.id).acknowledged


def test_simulated_alert_groups_use_the_same_membership_and_counts(notification_ui):
    _, backend, _, _, _ = notification_ui
    backend.enter_simulation(10)
    with backend._simulation.scope():
        for i in range(3):
            repository.add_alert(Alert("warning", f"Device {i}", kind="stranger", group_id="batch"))
        repository.add_alert(Alert("danger", "Router", kind="gateway_change"))
    cards = backend.get_alert_cards()
    assert len(cards) == 2
    assert next(count for alert, count in cards if alert.group_id == "batch") == 3
    members = backend.get_alert_group("batch", context=backend.get_alert_context())
    assert len(members) == 3 and all(a.kind == "stranger" for a in members)
    backend.exit_simulation()


def test_demo_stranger_popup_is_immediate_and_presence_events_stay_silent(notification_ui):
    _, backend, ui, _, clock = notification_ui
    assert clock[0] == 0  # Still within the normal startup quiet period.
    assert ui.simulation_device_count.value() == 25
    backend.enter_simulation()
    assert len(backend.list_devices()) == 25
    backend.run_simulation_scenario("stranger")
    assert len(ui.notifications.cards) == 1
    assert not ui.notifications.pending
    text = " ".join(label.text() for label in ui.notifications.cards[0].findChildren(QLabel))
    assert "Thiết bị lạ mô phỏng" in text and "192.168.51.101" in text
    backend.run_simulation_scenario("device_offline")
    backend.run_simulation_scenario("device_return")
    assert len(ui.notifications.cards) == 1
    assert any(a.kind == "device_offline" for a in backend.get_alerts())
    assert any(a.kind == "device_online" for a in backend.get_alerts())
    ui.alert_list.setCurrentRow(next(i for i in range(ui.alert_list.count())
                                    if "chưa tin cậy" in ui.alert_list.item(i).text()))
    ui.acknowledge_selected_alert()
    assert not ui.notifications.cards
    backend.exit_simulation()
    assert not ui.notifications.pending


def test_demo_respects_disabled_desktop_notifications(notification_ui):
    _, backend, ui, _, _ = notification_ui
    ui.notification_values["notifications_enabled"] = False
    backend.enter_simulation()
    backend.run_simulation_scenario("stranger")
    assert not ui.notifications.cards and not ui.notifications.pending
    assert any(a.kind == "stranger" for a in backend.get_alerts())
    backend.exit_simulation()


def test_40_device_scan_creates_one_popup_with_a_working_group_callback(notification_ui, monkeypatch):
    from core.arp_scanner import ScanEntry
    from services import baseline
    from services.scan_loop import ScanLoop
    _, backend, ui, iface, clock = notification_ui
    clock[0] = 31
    with network_scope(backend.get_alert_context()["network_id"]):
        baseline.finish_baseline()
    loop = ScanLoop(interface_resolver=lambda: iface,
                    scanner=lambda _: [ScanEntry(f"192.168.1.{20+i}", f"00:11:22:33:55:{i:02x}")
                                       for i in range(40)],
                    on_alert=backend._emit_alert, scoped=True)
    opened = Mock()
    monkeypatch.setattr(ui, "show_alert_group", opened)
    loop.scan_once()
    assert len(backend.get_alerts()) == 40
    assert len(backend.get_alert_cards()) == 1
    assert len(ui.notifications.cards) == 1
    from PySide6.QtWidgets import QLabel
    assert any(label.text() == "Có 40 thiết bị mới"
               for label in ui.notifications.cards[0].findChildren(QLabel))
    ui.notifications.cards[0].findChildren(QPushButton)[0].click()
    opened.assert_called_once_with(backend.get_alert_cards()[0][0].group_id, backend.get_alert_context())
    loop.scan_once()
    assert not ui.notifications.cards
    assert len(backend.get_alerts()) == 40


def test_sixth_popup_is_deferred_and_delivered_after_rate_window(notification_ui, monkeypatch):
    _, backend, ui, _, clock = notification_ui
    clock[0] = 31
    shown = Mock()
    monkeypatch.setattr(ui.notifications, "show", shown)
    for i in range(6):
        ui.on_alert_raised(save(backend, Alert("warning", f"Device {i}", kind="stranger", group_id=f"batch-{i}")))
    assert shown.call_count == 5
    assert len(ui.notifications.pending) == 1
    clock[0] = 92
    deliver_pending(ui)
    assert shown.call_count == 6
    assert not ui.notifications.pending
    assert len(backend.get_alerts()) == 6


def test_disabled_notifications_preserve_history_without_queue_or_sound(notification_ui, monkeypatch):
    _, backend, ui, _, _ = notification_ui
    ui.notification_values["notifications_enabled"] = False
    shown = Mock()
    monkeypatch.setattr(ui.notifications, "show", shown)
    ui.on_alert_raised(save(backend, Alert("danger", "Gateway", kind="gateway_change")))
    ui.on_alert_raised(save(backend, Alert("warning", "Device", kind="stranger", group_id="batch")))
    assert not ui.notifications.pending
    shown.assert_not_called()
    assert ui.alert_list.count() == len(backend.get_alerts()) == 2


def test_popup_creation_failure_does_not_consume_delivery_key(notification_ui, monkeypatch):
    _, backend, ui, _, clock = notification_ui
    clock[0] = 31
    shown = Mock(side_effect=[RuntimeError("Temporary display error"), None])
    monkeypatch.setattr(ui.notifications, "show", shown)
    alert = save(backend, Alert("warning", "New device", kind="stranger", group_id="batch"))
    ui.on_alert_raised(alert)
    assert not ui.notifications.policy.seen and not ui.notifications.policy.recent
    ui.on_alert_raised(alert)
    assert shown.call_count == 2
    assert len(ui.notifications.policy.seen) == len(ui.notifications.policy.recent) == 1


def test_failed_lookup_can_retry_without_poisoning_dedup(notification_ui, monkeypatch):
    _, backend, ui, _, clock = notification_ui
    clock[0] = 31
    alert = save(backend, Alert("danger", "Gateway", kind="gateway_change"))
    lookup = backend.notification_target
    monkeypatch.setattr(backend, "notification_target", Mock(side_effect=RuntimeError("Read failed")))
    ui.on_alert_raised(alert)
    assert not ui.notifications.policy.seen
    monkeypatch.setattr(backend, "notification_target", lookup)
    ui.on_alert_raised(alert)
    assert len(ui.notifications.cards) == 1


def test_stale_popup_button_cannot_open_a_new_profile_record(notification_ui, monkeypatch):
    _, backend, ui, iface, _ = notification_ui
    alert = save(backend, Alert("danger", "Old gateway", kind="gateway_change"))
    opened = Mock()
    monkeypatch.setattr(ui, "open_notification", opened)
    ui.on_alert_raised(alert)
    button = ui.notifications.cards[0].findChildren(QPushButton)[0]
    backend._emit_connection(replace(iface, profile_id="other"))
    button.click()  # A queued click arriving before deleteLater must also be inert.
    opened.assert_not_called()


def test_danger_records_from_existing_grouped_data_are_still_individual():
    danger = Alert("danger", "Old gateway", kind="gateway_change")
    repository.add_alert(danger)
    repository.add_alert(Alert("warning", "Device", kind="stranger", group_id="old-batch"))
    with database.transaction() as connection:
        connection.execute("UPDATE Alerts SET group_id='old-batch' WHERE id=?", (danger.id,))
    assert len(repository.list_alert_cards()) == 2
    assert len(repository.list_alert_group("old-batch")) == 1
    repository.acknowledge_alert_group("old-batch")
    assert not repository.notification_target(danger.id).acknowledged
    with database.transaction() as connection:
        assert connection.execute("SELECT group_id FROM Alerts WHERE id=?", (danger.id,)).fetchone()[0] == "old-batch"


def test_destroying_popup_owner_cleans_top_level_windows():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    manager = DesktopNotifications(owner)
    manager.show("Owned popup", lambda: None, sound=False)
    cards = list(manager.cards)
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert not manager.cards and not manager.pending
    assert not manager._timers and not manager._keys
    assert all(card not in QApplication.topLevelWidgets() for card in cards)


def test_popups_fit_available_screen_space_without_overlap(notification_ui, monkeypatch):
    from types import SimpleNamespace
    _, _, ui, _, _ = notification_ui
    area = QRect(1000, 400, 450, 420)
    monkeypatch.setattr(ui.notifications, "_screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    for _ in range(6):
        ui.notifications.show("Gateway changed. " * 10, lambda: None, sound=False, danger=True)
    rects = [card.geometry() for card in ui.notifications.cards]
    assert rects and len(rects) <= 3
    assert all(area.contains(rect) for rect in rects)
    assert all(not first.intersects(second) for i, first in enumerate(rects) for second in rects[i+1:])


def test_refresh_of_changed_context_also_clears_old_popups(notification_ui):
    _, backend, ui, iface, _ = notification_ui
    alert = save(backend, Alert("danger", "Old gateway", kind="gateway_change"))
    ui.on_alert_raised(alert)
    assert ui.notifications.cards
    backend.blockSignals(True)
    try:
        backend._emit_connection(replace(iface, profile_id="other"))
    finally:
        backend.blockSignals(False)
    ui.refresh_alerts()
    assert not ui.notifications.cards and not ui.notifications.pending


def test_group_dialog_paginates_actual_members_and_invalidates_on_network_change(notification_ui, monkeypatch):
    _, backend, ui, iface, _ = notification_ui
    for i in range(105):
        save(backend, Alert("warning", f"Device {i}", kind="stranger", group_id="batch"))
    context = backend.get_alert_context()
    inspected = []
    def inspect(dialog):
        assert dialog.windowTitle() == "Chi tiết nhóm cảnh báo"
        members = dialog.findChild(QListWidget)
        buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
        assert members.count() == 100
        assert not buttons["Trang trước"].isEnabled() and buttons["Trang sau"].isEnabled()
        buttons["Trang sau"].click()
        assert members.count() == 5
        assert any(label.text() == "Thiết bị: 101–105" for label in dialog.findChildren(QLabel))
        assert buttons["Trang trước"].isEnabled() and not buttons["Trang sau"].isEnabled()
        backend._emit_connection(replace(iface, profile_id="other"))
        assert members.count() == 0
        assert any("Hồ sơ mạng đã đổi" in label.text() for label in dialog.findChildren(QLabel))
        assert not buttons["Trang trước"].isEnabled() and not buttons["Trang sau"].isEnabled()
        inspected.append(True)
        return 0
    monkeypatch.setattr(QDialog, "exec", inspect)
    ui.show_alert_group("batch", context)
    assert inspected == [True]
