"""Demo inputs must exercise production services and leave real stores intact."""
import ipaddress
from unittest.mock import Mock

import pytest

from backend import Backend
from core.network_context import network_scope
from core.simulation import SimulationSession
from db import database, repository
from models import Alert, Device, Diagnosis, Hop, PingResult


@pytest.fixture
def simulation():
    with SimulationSession(50) as session:
        yield session


@pytest.mark.parametrize("count,expected", [(0, 10), (10, 10), (50, 50), (300, 300), (1000, 300)])
def test_device_generation_is_bounded_unique_and_on_subnet(count, expected):
    with SimulationSession(count) as session:
        devices = session.list_devices()
        assert len(devices) == expected
        assert len({d.ip for d in devices}) == len({d.mac for d in devices}) == expected
        subnet = ipaddress.IPv4Network(f"{session.iface.ip}/{session.iface.netmask}", strict=False)
        assert all(ipaddress.IPv4Address(d.ip) in subnet for d in devices)
        assert all(int(d.mac[:2], 16) & 1 == 0 for d in devices)


def test_stranger_is_a_real_scan_alert_and_can_be_suppressed_at_detector(simulation, monkeypatch):
    result = simulation.run_scenario("stranger")
    assert len(simulation.list_devices()) == 51
    alert = next(a for a in result["alerts"] if a.kind == "stranger")
    assert alert.id and alert.device_mac
    assert any(d.mac == alert.device_mac and not d.trusted for d in simulation.list_devices())
    monkeypatch.setattr("services.alerts.raise_stranger", lambda *a, **k: None)
    assert not any(alert.kind == "stranger" for alert in simulation.run_scenario("stranger")["alerts"])


def test_gateway_warning_comes_from_real_arp_detector(simulation, monkeypatch):
    result = simulation.run_scenario("router_mac")
    assert any(a.kind == "gateway_change" and a.level == "danger" for a in result["alerts"])
    monkeypatch.setattr("services.alerts.ArpAnomalyDetector.observe", lambda *a: [])
    result = simulation.run_scenario("router_mac")
    assert not any(a.kind == "gateway_change" for a in result["alerts"])


@pytest.mark.parametrize("scenario,verdict", [("stable", "ok"), ("slow", "internet_issue"),
                         ("dns_slow", "dns_slow"), ("dns_error", "dns_issue"), ("web_error", "web_issue")])
def test_scenarios_replay_independently_through_shared_diagnosis(simulation, scenario, verdict):
    simulation.run_scenario("web_error")
    actual = simulation.run_scenario(scenario)
    assert actual["diagnosis"].verdict == verdict
    with SimulationSession(50) as fresh:
        expected = fresh.run_scenario(scenario)
        assert actual["diagnosis"].text == expected["diagnosis"].text
        assert [(d.ip, d.mac) for d in simulation.list_devices()] == [(d.ip, d.mac) for d in fresh.list_devices()]


def test_demo_cannot_call_real_network_transports(monkeypatch):
    forbidden = Mock(side_effect=AssertionError("Simulation attempted real network I/O"))
    for name in ("socket.socket", "core.arp_scanner.scan_subnet", "core.icmp.ping_once",
                 "core.traceroute.trace", "core.interfaces.get_active_interface",
                 "core.device_discovery.discover_device_hints"):
        monkeypatch.setattr(name, forbidden)
    with SimulationSession(10) as session:
        for scenario in ("stable", "stranger", "router_mac", "slow", "dns_slow", "dns_error", "web_error"):
            session.run_scenario(scenario)
            session.quick_check()
            session.traceroute()
    forbidden.assert_not_called()


def test_all_demo_mutations_and_reads_preserve_entire_real_profile(tmp_path):
    backend = Backend(history=True)
    backend._storage_network = "a" * 24
    with network_scope(backend._storage_network):
        real = Device("192.168.1.10", "02:84:00:00:00:00", name="Real", note="Keep", trusted=True)
        repository.upsert_device(real)
        repository.add_ping(PingResult("router", 4.5, 0))
        repository.add_alert(Alert("warning", "Real alert"))
        repository.add_diagnosis(Diagnosis("ok", "Real diagnosis"))
        repository.add_route([Hop(1, "192.168.1.1", 4.5)])
        repository.set_meta("baseline_done", "0")
        before = list(database.get_connection().iterdump())
    backend._latest_diagnosis = Diagnosis("ok", "Previous live result")
    previous = backend.get_latest_diagnosis()
    backend.enter_simulation(10)
    session = backend._simulation
    path, key = session.path, session.network
    try:
        backend.rename(real.mac, "Demo", "Demo note")
        backend.set_trusted(real.mac, False)
        backend.set_device_type(real.mac, "computer")
        backend.finish_baseline()
        backend.get_device_history(real.mac, 24)
        backend.run_traceroute()
        backend.run_wifi_scan()
        backend.backup_database(str(tmp_path / "demo-backup.db"))
        result = backend.run_simulation_scenario("router_mac")
        backend.accept_gateway(session._router_mac, context=backend.get_connection_status())
        backend.acknowledge_alert(result["alerts"][0].id, context=backend.get_alert_context())
        backend.run_quick_check()
        with pytest.raises(RuntimeError):
            backend.restore_database(str(tmp_path / "demo-backup.db"))
        with pytest.raises(RuntimeError):
            backend.select_history("Real")
    finally:
        backend.exit_simulation()
    assert not path.exists()
    assert backend.get_alert_context()["mode"] == "history"
    assert backend.get_latest_diagnosis() == previous
    with network_scope(backend._storage_network):
        assert list(database.get_connection().iterdump()) == before
    with network_scope(key), pytest.raises(ValueError):
        database.get_connection()


def test_live_workers_pause_without_ending_or_replacing_live_session(monkeypatch):
    backend = Backend()
    backend._session_id = "real-session"
    backend._connection = {"connected": True}
    scan, ping, identify, arp = [Mock() for _ in range(4)]
    backend._loop, backend._ping_monitor, backend._identifier, backend._arp_listener = scan, ping, identify, arp
    end = Mock(side_effect=AssertionError("Must preserve live session"))
    monkeypatch.setattr(repository, "end_session", end)
    backend.enter_simulation(10)
    for service in (scan, ping, identify, arp):
        service.stop.assert_called_once()
    backend.exit_simulation()
    assert backend._session_id == "real-session"
    for service in (scan, ping, identify):
        service.start.assert_called_once()
    arp.start.assert_not_called()  # ScanLoop reopens listener using the new generation.
    end.assert_not_called()
