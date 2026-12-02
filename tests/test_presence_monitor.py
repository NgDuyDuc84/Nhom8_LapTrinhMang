"""Kiểm tra hiện diện nhanh, worker và Qt thật; không gửi gói ra mạng."""
import os
import time
from dataclasses import replace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from backend import Backend
from config import OFFLINE_AFTER_MISSES, PRESENCE_HOSTS_PER_PASS
from core.arp_scanner import ScanEntry, ScanResult
from core.interfaces import NetInterface
from core.network_context import network_id, network_scope
from db import repository
from models import Device
from services.scan_loop import ScanLoop
from ui.device_columns import DeviceColumn as Col
from ui.main_window import MainWindow


@pytest.fixture
def iface():
    return NetInterface("Wi-Fi", "test", "192.168.1.9", "255.255.255.0",
                        "192.168.1.1", "00:11:22:33:44:55", False, True, 7)


def presence_result(iface, targets, entries=()):
    return ScanResult(entries, targets=targets, total_hosts=254, offset=0,
                      end_offset=0, network="192.168.1.0/24", discovery=False)


def test_background_updates_offline_and_online_in_ui_without_refresh(monkeypatch, iface):
    app = QApplication.instance() or QApplication([])
    phone = Device("192.168.1.220", "00:11:22:33:44:66", name="Iphone15_nDuKo",
                   trusted=True, note="Giữ ghi chú", online=True)
    repository.upsert_device(phone)
    state = {"online": True}
    resolver = Mock(side_effect=lambda ip, *args: phone.mac if ip == phone.ip and state["online"] else None)
    monkeypatch.setattr("core.arp_scanner.resolve_ipv4", resolver)
    monkeypatch.setattr("services.scan_loop.PRESENCE_INTERVAL_SEC", 0.02)
    backend = Backend()
    window = MainWindow(backend)
    loop = ScanLoop(interface_resolver=lambda: iface, interval=600,
                    on_interface=backend._emit_connection, on_scan=backend._emit_scan,
                    on_device=backend._emit_device)

    def wait_for_status(text):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            app.processEvents()
            row = window._device_rows.get(phone.mac)
            if row is not None and window.device_table.item(row, Col.STATUS).text() == text:
                return
            time.sleep(0.005)
        raise AssertionError(f"UI không tự chuyển sang {text}")

    loop.start()
    try:
        wait_for_status("Online")
        state["online"] = False
        wait_for_status("Offline")
        assert not repository.get_device(phone.mac).online
        # IP nằm ngoài trang discovery đầu tiên. Kết nối lại vẫn được thấy ngay.
        state["online"] = True
        wait_for_status("Online")
        assert sum(d.online for d in backend.list_devices()) == 2  # điện thoại và máy này
        saved = repository.get_device(phone.mac)
        assert (saved.name, saved.note, saved.trusted, saved.first_seen) == (
            phone.name, phone.note, phone.trusted, phone.first_seen)
        assert not backend.get_refresh_status()["running"]
        assert not backend.get_refresh_status().get("message")
        assert backend.get_scan_progress()["completed_hosts"] == 32
        assert not loop.last_error
    finally:
        loop.stop(timeout=2)
        app.processEvents()
        window.notifications.close_all()
        window.tray_icon.hide()
        window.deleteLater()
        app.processEvents()


def test_presence_keeps_discovery_cursor_and_counts_only_probed_ips(monkeypatch, iface):
    clock = [0.0]
    monkeypatch.setattr("services.scan_loop.monotonic", lambda: clock[0])
    checked = Device("192.168.1.220", "00:11:22:33:44:66", online=True)
    outside = Device("192.168.1.221", "00:11:22:33:44:88", online=True)
    repository.upsert_device(checked)
    repository.upsert_device(outside)
    identify = Mock()
    loop = ScanLoop(interface_resolver=lambda: iface, scanner=lambda _: [],
                    presence_scanner=lambda chosen, targets: presence_result(chosen, [checked.ip]),
                    on_identify=identify)
    loop._update_interface(iface)
    loop._scan_offset = 128
    for _ in range(OFFLINE_AFTER_MISSES - 1):
        loop.scan_once(presence_only=True)
        assert repository.get_device(checked.mac).online
        clock[0] += 10
    loop.scan_once(presence_only=True)
    assert not repository.get_device(checked.mac).online
    assert repository.get_device(outside.mac).online
    assert outside.mac not in loop._misses
    assert loop._scan_offset == 128
    identify.assert_not_called()


def test_overlapping_discovery_cannot_accelerate_three_ten_second_misses(monkeypatch, iface):
    clock = [0.0]
    monkeypatch.setattr("services.scan_loop.monotonic", lambda: clock[0])
    device = Device("192.168.1.220", "00:11:22:33:44:66", online=True)
    repository.upsert_device(device)
    loop = ScanLoop(interface_resolver=lambda: iface, scanner=lambda _: [],
                    presence_scanner=lambda chosen, targets: presence_result(chosen, targets))
    for elapsed, expected in [(0, 1), (1, 1), (9, 1), (10, 2), (11, 2), (19, 2)]:
        clock[0] = elapsed
        loop.scan_once(presence_only=True)
        loop.scan_once()  # discovery quét trùng IP vẫn chỉ tính một lần vắng mặt
        assert loop._misses[device.mac] == expected
        assert repository.get_device(device.mac).online
    clock[0] = 20
    loop.scan_once(presence_only=True)
    assert loop._misses[device.mac] == 3
    assert not repository.get_device(device.mac).online


def test_presence_batches_rotate_including_offline_devices(iface):
    devices = [Device(f"192.168.1.{100 + i}", f"02:00:00:00:00:{i:02x}", online=False)
               for i in range(PRESENCE_HOSTS_PER_PASS + 5)]
    for device in devices:
        repository.upsert_device(device)
    calls = []
    def scan(chosen, targets):
        calls.append(targets)
        return presence_result(chosen, targets)
    loop = ScanLoop(interface_resolver=lambda: iface, scanner=lambda _: [], presence_scanner=scan)
    loop.scan_once(presence_only=True)
    loop.scan_once(presence_only=True)
    assert [len(targets) for targets in calls] == [PRESENCE_HOSTS_PER_PASS, 5]
    assert not set(calls[0]).intersection(calls[1])
    assert set(calls[0] + calls[1]) == {device.ip for device in devices}


def test_presence_failure_does_not_mark_offline_or_advance_batch(iface):
    device = Device("192.168.1.220", "00:11:22:33:44:66", online=True)
    repository.upsert_device(device)
    on_scan = Mock()
    loop = ScanLoop(interface_resolver=lambda: iface, scanner=lambda _: [],
                    presence_scanner=Mock(side_effect=OSError("API failure")), on_scan=on_scan)
    loop._update_interface(iface)
    loop._misses[device.mac] = 1
    for _ in range(OFFLINE_AFTER_MISSES):
        with pytest.raises(OSError):
            loop.scan_once(presence_only=True)
    assert repository.get_device(device.mac) == device
    assert loop._misses == {device.mac: 1}
    assert loop._presence_offset == 0
    on_scan.assert_not_called()


def test_presence_discards_result_when_connection_changes_during_probe(iface):
    device = Device("192.168.1.220", "00:11:22:33:44:66", online=True)
    repository.upsert_device(device)
    active = [iface]
    def scan(chosen, targets):
        active[0] = replace(iface, profile_id="other-network")
        return presence_result(chosen, targets)
    loop = ScanLoop(interface_resolver=lambda: active[0], scanner=lambda _: [], presence_scanner=scan)
    with pytest.raises(RuntimeError, match="Kết nối đã thay đổi"):
        loop.scan_once(presence_only=True)
    assert repository.get_device(device.mac) == device
    assert not loop._misses


def test_presence_uses_only_current_network_profile(iface):
    other = replace(iface, profile_id="other-network")
    own = Device("192.168.1.220", "00:11:22:33:44:66", online=False)
    foreign = Device("192.168.1.221", "00:11:22:33:44:88", online=True)
    with network_scope(network_id(iface)):
        repository.upsert_device(own)
    with network_scope(network_id(other)):
        repository.upsert_device(foreign)
    scan = Mock(side_effect=lambda chosen, targets: presence_result(chosen, targets, [ScanEntry(own.ip, own.mac)]))
    loop = ScanLoop(interface_resolver=lambda: iface, scanner=lambda _: [], presence_scanner=scan, scoped=True)
    try:
        loop.scan_once(presence_only=True)
        assert scan.call_args.args[1] == [own.ip]
        with network_scope(network_id(iface)):
            assert repository.get_device(own.mac).online
        with network_scope(network_id(other)):
            assert repository.get_device(foreign.mac) == foreign
    finally:
        loop.stop()
