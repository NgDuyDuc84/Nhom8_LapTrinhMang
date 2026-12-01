
from tests.simulate.simulate_network import (
    SimulatedDevice,
    detect_ip_conflicts,
    detect_new_devices,
    detect_disconnected_devices,
)


def test_ip_conflict():
    devices = [
        SimulatedDevice("192.168.1.10", "AA:BB:CC:00:00:01", "Laptop"),
        SimulatedDevice("192.168.1.10", "AA:BB:CC:00:00:02", "Phone"),
    ]

    result = detect_ip_conflicts(devices)

    assert "192.168.1.10" in result
    assert len(result["192.168.1.10"]) == 2


def test_no_ip_conflict():
    devices = [
        SimulatedDevice("192.168.1.10", "AA:BB:CC:00:00:01", "Laptop"),
        SimulatedDevice("192.168.1.20", "AA:BB:CC:00:00:02", "Phone"),
    ]

    assert detect_ip_conflicts(devices) == {}


def test_new_device():
    before = [
        SimulatedDevice("192.168.1.10", "AA:BB:CC:00:00:01", "Laptop"),
    ]

    after = before + [
        SimulatedDevice("192.168.1.20", "AA:BB:CC:00:00:02", "Phone"),
    ]

    result = detect_new_devices(before, after)

    assert len(result) == 1
    assert result[0].hostname == "Phone"


def test_disconnected_device():
    before = [
        SimulatedDevice("192.168.1.10", "AA:BB:CC:00:00:01", "Laptop"),
        SimulatedDevice("192.168.1.20", "AA:BB:CC:00:00:02", "Phone"),
    ]

    after = [
        SimulatedDevice("192.168.1.10", "AA:BB:CC:00:00:01", "Laptop"),
    ]

    result = detect_disconnected_devices(before, after)

    assert len(result) == 1
    assert result[0].hostname == "Phone"


def test_simulation_session_is_isolated_and_bounded():
    from core.simulation import SimulationSession

    session = SimulationSession(device_count=10)
    assert 10 <= len(session.list_devices()) <= 300
    stranger = session.add_stranger()
    assert not stranger.trusted
    assert session.get_alerts()

    session.reset(300)
    assert len(session.list_devices()) >= 300
    session.close()


def test_simulation_scenarios_and_quick_check():
    from core.simulation import SimulationSession

    session = SimulationSession(device_count=50)
    stable = session.run_scenario("stable")
    assert stable["diagnosis"].verdict == "ok"

    dns = session.run_scenario("dns_error")
    assert dns["diagnosis"].verdict == "dns_issue"

    web = session.run_scenario("web_error")
    assert "HTTPS" in web["diagnosis"].text

    steps = session.quick_check(timeout_ms=250)
    assert [step.name for step in steps] == ["Router", "Internet", "DNS", "Web/HTTPS"]
    assert all(step.status in {"ok", "error", "unknown"} for step in steps)
    session.close()
