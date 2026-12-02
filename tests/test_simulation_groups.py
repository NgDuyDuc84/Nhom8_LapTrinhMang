"""Grouped scenario selection and in-app presence notifications in demo mode."""
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication

from core.simulation import SCENARIOS, SCENARIO_GROUPS, SimulationSession
from tests.test_simulation_ui import window as window, enter, wait_for_ui


def test_every_scenario_belongs_to_exactly_one_group():
    keys = [key for _, scenarios in SCENARIO_GROUPS.values() for key in scenarios]
    assert len(keys) == len(set(keys)) == len(SCENARIOS)
    assert set(keys) == set(SCENARIOS)
    assert SCENARIO_GROUPS["devices"][1] == ("stranger", "device_offline", "device_return")


def test_presence_notifications_follow_transitions_and_preserve_device_identity():
    with SimulationSession(10) as session:
        assert not session.get_alerts()  # No notification flood from initial inventory.
        mac = session._base_entries[-1].mac
        session.rename(mac, "Laptop nhóm 8", "Giữ thông tin khi kết nối lại")
        for scenario, kind in (("device_offline", "device_offline"), ("device_return", "device_online")):
            result = session.run_scenario(scenario)
            matching = [a for a in result["alerts"] if a.kind == kind]
            assert len(matching) == 1
            alert = matching[0]
            assert alert.level == "info" and alert.device_mac == mac
            assert "Laptop nhóm 8" in alert.message
            assert session._base_entries[-1].ip in alert.message and mac in alert.message
            for _ in range(3):
                session.tick()
            session.run_scenario(scenario)
            assert sum(a.kind == kind for a in session.get_alerts()) == 1
        # A real second departure must still be recorded within 30 minutes.
        session.run_scenario("device_offline")
        assert sum(a.kind == "device_offline" for a in session.get_alerts()) == 2


def test_recovery_records_departure_of_stranger_without_erasing_original_alert():
    with SimulationSession(10) as session:
        stranger = session.run_scenario("stranger")["alerts"][0]
        assert stranger.kind == "stranger"
        assert "Thiết bị lạ mô phỏng" in stranger.message
        assert "192.168.51.101" in stranger.message and stranger.device_mac in stranger.message
        recovery = session.run_scenario("stable")
        assert any(a.kind == "device_offline" and a.device_mac == stranger.device_mac
                   for a in recovery["alerts"])
        assert stranger.id in {a.id for a in session.get_alerts()}


def test_changing_group_only_filters_choices_until_run_is_clicked(window):
    _, backend, ui = window
    enter(ui)
    ui.toggle_simulation_pause()
    wait_for_ui(ui)
    before = backend.get_simulation_summary()
    for group, (_, scenarios) in SCENARIO_GROUPS.items():
        ui.simulation_group.setCurrentIndex(ui.simulation_group.findData(group))
        assert [ui.simulation_scenario.itemData(i) for i in range(ui.simulation_scenario.count())] == list(scenarios)
    assert backend.get_simulation_summary() == before
    ui.select_simulation_scenario("stranger")
    ui.simulation_run.click()
    wait_for_ui(ui)
    assert len(backend.list_devices()) == 11
    ui.simulation_recover.trigger()
    wait_for_ui(ui)
    assert ui.simulation_group.currentData() == "baseline"
    assert ui.simulation_scenario.currentData() == "stable"


def test_only_stranger_gets_desktop_popup_while_presence_stays_in_app(window, monkeypatch):
    _, backend, ui = window
    enter(ui)
    ui.toggle_simulation_pause()
    wait_for_ui(ui)
    popup, beep = Mock(), Mock()
    ui.notification_values.update(notifications_enabled=True, notification_sound=False)
    monkeypatch.setattr(ui.notifications, "show", popup)
    monkeypatch.setattr(QApplication, "beep", beep)
    ui.tabs.setCurrentWidget(ui.alerts_tab)
    for scenario, expected in (("stranger", "chưa tin cậy"), ("device_offline", "đã rời mạng"),
                               ("device_return", "đã kết nối lại mạng")):
        ui.select_simulation_scenario(scenario)
        ui.simulation_run.click()
        wait_for_ui(ui)
        messages = [ui.alert_list.item(i).text() for i in range(ui.alert_list.count())]
        assert any(expected in message for message in messages)
    popup.assert_called_once()
    assert "Thiết bị lạ mô phỏng" in popup.call_args.args[0]
    beep.assert_not_called()
    alert = next(a for a in backend.get_alerts() if a.kind == "device_online")
    assert not alert.acknowledged
    backend.acknowledge_alert(alert.id, context=backend.get_alert_context())
    assert next(a for a in backend.get_alerts() if a.id == alert.id).acknowledged


def test_default_simulation_has_25_devices_and_reset_uses_the_same_default():
    with SimulationSession() as session:
        assert len(session.list_devices()) == 25
        session.reset(10)
        assert len(session.list_devices()) == 10
        session.reset()
        assert len(session.list_devices()) == 25


def test_default_device_pages_cover_all_25_devices_and_search_across_pages(window):
    _, backend, ui = window
    ui.simulation_device_count.setValue(25)
    enter(ui)
    seen = set()
    for page, expected in enumerate((6, 6, 6, 6, 1), 1):
        assert len(ui._device_rows) == expected
        assert not seen.intersection(ui._device_rows)
        seen.update(ui._device_rows)
        assert f"Trang {page}/5" in ui.device_page_label.text()
        assert ui.device_previous.isEnabled() == (page > 1)
        assert ui.device_next.isEnabled() == (page < 5)
        if page < 5:
            ui.device_next.click()
    assert len(seen) == len(backend.list_devices()) == 25
    target = ui._device_cache[next(iter(ui._device_rows))]
    ui.device_previous.click()
    assert target.mac not in ui._device_rows
    ui.device_search.setText(target.mac)
    ui._search_devices()
    assert list(ui._device_rows) == [target.mac]
    assert "Trang 1/1" in ui.device_page_label.text()
    assert ui._stat_values["total"].text() == "25"


@pytest.mark.parametrize("width", [720, 1000, 1280])
def test_grouped_controls_fit_without_overlapping(window, width):
    app, _, ui = window
    enter(ui)
    if width == 720:
        ui.tabs.setCurrentWidget(ui.report_tab)
    ui.resize(width, 720)
    app.processEvents()
    controls = [ui.simulation_device_count, ui.simulation_group, ui.simulation_scenario,
                ui.simulation_run, ui.simulation_pause, ui.simulation_more, ui.simulation_exit]
    for index, control in enumerate(controls):
        assert ui.simulation_banner.rect().contains(control.geometry())
        assert all(not control.geometry().intersects(other.geometry()) for other in controls[index + 1:])

