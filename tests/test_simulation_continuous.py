"""Continuous demo evidence, recovery, mode boundaries and report ranges."""
from datetime import datetime
import time
from unittest.mock import Mock

import pytest

from core.network_context import network_scope
from core.simulation import SCENARIOS, SimulationSession
from core.simulation_summary import read_simulation_summary
from db import database, repository
from models import now
from tests.test_simulation_ui import window as window, enter, wait_for_ui


def test_ticks_pause_and_resume_preserve_one_session_and_real_samples():
    with SimulationSession(10) as session:
        identifier = session._session_id
        baseline = session.get_summary()["sample_count"]
        session.tick()
        session.tick()
        assert session.get_summary()["sample_count"] == baseline + 6
        values = [sample.rtt_ms for sample in session.get_ping_history("router", 30)]
        assert len(set(values)) > 1
        session.set_paused(True)
        assert session.tick() is None
        assert session.get_summary()["sample_count"] == baseline + 6
        session.set_paused(False)
        session.tick()
        assert session._session_id == identifier
        assert sum(device.online for device in session.list_devices()) == 10
        assert session.get_summary()["sample_count"] == baseline + 9
        assert [event["kind"] for event in session.get_summary()["events"]] == ["start", "pause", "resume"]


def test_fault_and_recovery_keep_alerts_and_historical_timeouts():
    with SimulationSession(10) as session:
        identifier = session._session_id
        session.run_scenario("stranger")
        alerts = session.get_alerts()
        assert alerts
        fault = session.run_scenario("router_down")
        assert fault["diagnosis"].verdict == "home_issue"
        session.tick()
        before = session.get_summary()["sample_count"]
        assert session.run_scenario("stable")["diagnosis"].verdict == "ok"
        assert sum(device.online for device in session.list_devices()) == 10
        assert session.get_summary()["sample_count"] > before
        assert session._session_id == identifier
        assert all(alert.id in {a.id for a in session.get_alerts()} for alert in alerts)
        history = session.get_ping_history("router", 30)
        assert any(sample.status == "timeout" for sample in history)
        assert history[-1].status == "ok"
        assert session.get_summary()["recoveries"] == 1


def test_device_departure_and_return_use_real_presence_history():
    with SimulationSession(10) as session:
        mac = session._base_entries[-1].mac
        original = next(device for device in session.list_devices() if device.mac == mac)
        started = datetime.fromisoformat(session.get_summary()["started"])
        session.run_scenario("device_offline")
        assert not next(device for device in session.list_devices() if device.mac == mac).online
        session.run_scenario("device_return")
        device = next(device for device in session.list_devices() if device.mac == mac)
        assert device.online and device.trusted
        assert device.first_seen == original.first_seen
        with session.scope():
            assert [state for _, state in repository.get_presence(mac, started)][-2:] == [False, True]
        assert session.get_summary()["recoveries"] == 1


def test_packet_loss_has_both_failed_and_successful_probes():
    with SimulationSession(10) as session:
        session.run_scenario("packet_loss")
        for _ in range(12):
            session.tick()
        samples = session.get_ping_history("external", 30)[-12:]
        assert {sample.status for sample in samples} == {"ok", "timeout"}
        assert any(sample.loss_pct == 100 for sample in samples)
        assert all(sample.status == "ok" for sample in session.get_ping_history("router", 30))


def test_custom_external_target_uses_same_simulated_failure_in_ping_and_quick_check(monkeypatch):
    monkeypatch.setattr("core.simulation.PING_EXTERNAL_TARGET", "203.0.113.5")
    monkeypatch.setattr("services.ping_monitor.PING_EXTERNAL_TARGET", "203.0.113.5")
    with SimulationSession(10) as session:
        result = session.run_scenario("slow")
        assert result["diagnosis"].verdict == "internet_issue"
        assert session.get_ping_history("external", 30)[-1].address == "203.0.113.5"
        internet = next(step for step in session.quick_check() if step.name == "Internet")
        assert internet.address == "203.0.113.5" and internet.status == "error"


def test_ip_conflict_uses_real_arp_detector_and_keeps_both_mac_claims(monkeypatch):
    with SimulationSession(10) as session:
        result = session.run_scenario("ip_conflict")
        assert any(alert.kind.startswith("ip_conflict:") for alert in result["alerts"])
        ip = session._base_entries[-1].ip
        assert len({device.mac for device in session.list_devices() if device.ip == ip}) == 2
    monkeypatch.setattr("services.alerts.ArpAnomalyDetector.observe", lambda *args: [])
    with SimulationSession(10) as session:
        assert not any(alert.kind.startswith("ip_conflict:")
                       for alert in session.run_scenario("ip_conflict")["alerts"])


def test_summary_filters_events_samples_and_alerts_to_selected_range():
    with SimulationSession(10) as session:
        session.run_scenario("stranger")
        start = now()
        session.run_scenario("stable")
        end = now()
        with session.scope():
            summary = read_simulation_summary(start, end)
        assert summary["recoveries"] == 1
        assert summary["scenario_count"] == 0
        assert summary["alert_count"] == 1
        assert summary["sample_count"] == 3
        assert [event["kind"] for event in summary["events"]] == ["recovery"]


@pytest.mark.parametrize("scenario", ["router_mac", "ip_conflict"])
def test_repeated_security_scenario_produces_fresh_claims_and_preserves_previous_alerts(scenario):
    with SimulationSession(10) as session:
        first = session.run_scenario(scenario)["alerts"]
        assert first
        session.run_scenario("stable")
        second = session.run_scenario(scenario)["alerts"]
        assert second
        assert {a.id for a in first}.isdisjoint(a.id for a in second)
        assert {a.id for a in first} <= {a.id for a in session.get_alerts()}


def test_all_scenarios_ticks_and_summary_never_use_real_network(monkeypatch):
    forbidden = Mock(side_effect=AssertionError("Demo touched real network"))
    for target in ("socket.socket", "core.arp_scanner.scan_subnet", "core.icmp.ping_once",
                   "core.traceroute.trace", "core.interfaces.get_active_interface"):
        monkeypatch.setattr(target, forbidden)
    with SimulationSession(10) as session:
        for scenario in SCENARIOS:
            session.run_scenario(scenario)
            session.tick()
        session.get_summary()
    forbidden.assert_not_called()


def test_reset_clears_demo_journal_and_leaves_real_store_unchanged():
    with network_scope("legacy"):
        repository.set_meta("keep", "real data")
        before = list(database.get_connection().iterdump())
    with SimulationSession(10) as session:
        session.run_scenario("stranger")
        session.set_paused(True)
        session.reset(50)
        summary = session.get_summary()
        assert not summary["paused"]
        assert summary["alert_count"] == 0
        assert len(summary["events"]) == 1
        assert len(session.list_devices()) == 50
    with network_scope("legacy"):
        assert list(database.get_connection().iterdump()) == before


def wait_until(app, predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("Demo UI did not update before deadline")


def test_ui_timer_pause_resume_recovery_and_exit(window):
    app, backend, ui = window
    enter(ui)
    assert ui._simulation_timer.interval() == 1000
    ui._simulation_timer.setInterval(40)
    baseline = backend.get_simulation_summary()["sample_count"]
    wait_until(app, lambda: backend.get_simulation_summary()["sample_count"] >= baseline + 6)
    ui.simulation_pause.click()
    wait_for_ui(ui)
    assert not ui._simulation_timer.isActive()
    assert ui.simulation_pause.text() == "Tiếp tục"
    count = backend.get_simulation_summary()["sample_count"]
    time.sleep(.1)
    app.processEvents()
    assert backend.get_simulation_summary()["sample_count"] == count
    ui.select_simulation_scenario("router_down")
    ui.simulation_run.click()
    wait_for_ui(ui)
    assert backend.get_latest_diagnosis().verdict == "home_issue"
    ui.simulation_recover.trigger()
    wait_for_ui(ui)
    assert backend.get_latest_diagnosis().verdict == "ok"
    assert backend.get_simulation_summary()["recoveries"] == 1
    ui.simulation_pause.click()
    wait_for_ui(ui)
    assert ui._simulation_timer.isActive()
    ui.exit_simulation_mode()
    wait_for_ui(ui)
    assert not ui._simulation_timer.isActive()
    assert backend.get_simulation_summary() is None


def test_report_contains_demo_summary_and_custom_date_range_is_respected(window, monkeypatch, tmp_path):
    app, backend, ui = window
    enter(ui)
    ui.toggle_simulation_pause()
    wait_for_ui(ui)
    backend.run_simulation_scenario("dns_error")
    backend.run_simulation_scenario("stable")
    ui._sync_simulation_mode()
    ui.tabs.setCurrentIndex(3)
    wait_until(app, lambda: ui.report_preview.simulation_summary.table.rowCount() >= 3)
    captured = {}
    def build(data, path, stop=None):
        captured.update(data)
        from pathlib import Path
        Path(path).write_bytes(b"%PDF-test")
    monkeypatch.setattr("extras.pdf_report.build_report", build)
    backend.export_report(datetime.fromisoformat(backend.get_simulation_summary()["started"]),
                          now(), str(tmp_path / "summary.pdf"))
    assert captured["simulation"]["recoveries"] == 1
    assert any(event["scenario"] == "dns_error" for event in captured["simulation"]["events"])
    ui.end_time.setDateTime(ui.end_time.dateTime().addSecs(-60))
    assert not ui.report_follow_simulation.isChecked()
    value = ui.end_time.dateTime()
    ui._sync_simulation_mode()
    assert ui.end_time.dateTime() == value


def test_exiting_demo_waits_for_report_preview_before_removing_temporary_store(window, monkeypatch):
    import threading
    from PySide6.QtCore import QTimer
    from ui import report_preview as preview_module
    app, backend, ui = window
    enter(ui)
    session = backend._simulation
    started, release = threading.Event(), threading.Event()
    observed = []
    original = preview_module.read_preview
    def delayed(*args):
        if args[0] != session.network:
            return original(*args)
        started.set()
        assert release.wait(3)
        observed.append(not session._closed)
        return original(*args)
    monkeypatch.setattr(preview_module, "read_preview", delayed)
    ui.tabs.setCurrentIndex(3)
    ui._preview_timer.stop()
    ui._load_report_preview()
    assert started.wait(2)
    QTimer.singleShot(50, release.set)
    ui.exit_simulation_mode()
    try:
        wait_for_ui(ui)
    finally:
        release.set()
    assert observed == [True]
    assert session._closed and not session.path.exists()
    assert backend.get_alert_context()["mode"] == "history"


@pytest.mark.parametrize("scenario", ["router_down", "device_offline", "packet_loss", "ip_conflict"])
def test_scenario_switch_retains_previous_evidence(scenario):
    with SimulationSession(10) as session:
        session.run_scenario("dns_error")
        count = session.get_summary()["sample_count"]
        session.run_scenario(scenario)
        assert session.get_summary()["sample_count"] > count
        assert any(event["scenario"] == "dns_error" for event in session.get_summary()["events"])
