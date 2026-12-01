"""Synthetic inputs processed by the real scan, ARP and diagnosis services."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
from datetime import timedelta
import ipaddress
from pathlib import Path
import tempfile
import threading
from uuid import uuid4

from config import DIAG_MIN_SAMPLES, DIAG_STABLE_WINDOWS
from core.arp_listener import ArpObservation
from core.arp_scanner import ScanEntry, ScanResult
from core.diagnosis import diagnose_checks
from core.interfaces import NetInterface
from core.network_checks import DNSAnswer, HTTPAnswer, ProbeTimeout, QuickCheckStep, run_quick_check
from core.network_context import network_scope
from db import database, repository
from models import Hop, now
from services import baseline
from services.alerts import ArpAnomalyDetector
from services.ping_monitor import PingMonitor
from services.scan_loop import ScanLoop

__all__ = ["SCENARIOS", "SimulationSession", "QuickCheckStep"]

SCENARIOS = {
    "stable": "Mạng ổn", "stranger": "Thiết bị lạ", "router_mac": "Router đổi MAC",
    "slow": "Mạng chậm", "dns_slow": "DNS chậm", "dns_error": "Lỗi DNS",
    "web_error": "Không truy cập được Web",
}


class SimulationSession:
    def __init__(self, device_count=50, seed=8400):
        self._lock = threading.RLock()
        self._closed = False
        self.seed = int(seed)
        self.network = "simulation:" + uuid4().hex
        self._temporary_root = Path(tempfile.gettempdir()).resolve()
        self._temporary = tempfile.TemporaryDirectory(prefix="netguard-simulation-", dir=self._temporary_root)
        self.path = Path(self._temporary.name).resolve()
        assert self.path.is_relative_to(self._temporary_root)
        database.register_temporary_store(self.network, self.path / "simulation.db")
        self.iface = NetInterface("Mạng mô phỏng", "Dữ liệu demo", "192.168.50.10", "255.255.254.0",
                                  "192.168.50.1", "02:84:00:00:00:00", False, True,
                                  profile_id="simulation", adapter_id=self.network)
        try:
            self.reset(device_count)
        except Exception:
            self.close()
            raise

    @contextmanager
    def scope(self):
        with self._lock:
            if self._closed:
                raise RuntimeError("Phiên mô phỏng đã đóng.")
            with network_scope(self.network):
                yield

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            database.close_temporary_store(self.network)
            assert self.path.is_relative_to(self._temporary_root)
            self._temporary.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def reset(self, device_count=50):
        with self.scope():
            self.device_count = max(10, min(300, int(device_count)))
            # Reset only this session's registered temporary database.
            with database.transaction() as connection:
                tables = [row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                for table in tables:
                    connection.execute('DELETE FROM "' + table.replace('"', '""') + '"')
            self._slow = False
            self._dns = self._web = "ok"
            self._latest_diagnosis = None
            self._measurements = {}
            self._router_mac = "02:84:ff:00:00:01"
            self._strangers = 0
            self._entries = [ScanEntry(self.iface.gateway, self._router_mac)]
            for index in range(self.device_count - 1):
                ip = str(ipaddress.IPv4Address(self.iface.ip) + index)
                mac = f"02:84:{index // 256:02x}:{index % 256:02x}:00:00"
                self._entries.append(ScanEntry(ip, mac, index == 0))
            self._session_id = repository.start_session(asdict(self.iface))
            self.scanner = ScanLoop(scanner=self._scan_inputs, interface_resolver=lambda: self.iface,
                                    session_provider=lambda: self._session_id)
            self.scanner.scan_once()
            for index, device in enumerate(repository.list_devices()):
                repository.set_trusted(device.mac, True)
                repository.set_name_note(device.mac, "Router mô phỏng" if device.ip == self.iface.gateway
                                         else f"Thiết bị giả #{index + 1}", "")
            baseline.finish_baseline()
            repository.set_meta("gateway_mac", self._router_mac)
            self.detector = ArpAnomalyDetector(self.iface.gateway, repository.list_devices(),
                                               subnet=f"{self.iface.ip}/{self.iface.netmask}")
            self.monitor = PingMonitor(pinger=self._ping, interface_resolver=lambda: self.iface,
                                       session_provider=lambda: self._session_id,
                                       on_diagnosis=self._record_diagnosis)
            self.monitor._set_interface(self.iface)
            self.monitor._isp_ip = "192.0.2.1"
            self.measure_once()

    def _scan_inputs(self, iface):
        return ScanResult(list(self._entries), targets=[e.ip for e in self._entries],
                          total_hosts=len(self._entries), offset=0, end_offset=len(self._entries),
                          network="192.168.50.0/23")

    def list_devices(self):
        with self.scope():
            return repository.list_devices()

    def set_trusted(self, mac, trusted):
        with self.scope():
            repository.set_trusted(mac, trusted)

    def rename(self, mac, name, note):
        with self.scope():
            repository.set_name_note(mac, name, note)

    def get_alerts(self):
        with self.scope():
            return repository.list_alerts(1000)

    def add_stranger(self):
        with self.scope():
            self._strangers += 1
            index = self._strangers
            mac = f"02:de:{self.seed % 256:02x}:{index // 256:02x}:{index % 256:02x}:01"
            ip = str(ipaddress.IPv4Address("192.168.51.100") + index)
            self._entries.append(ScanEntry(ip, mac))
            self.scanner.scan_once()
            repository.set_name_note(mac, "Thiết bị lạ mô phỏng", "")
            return repository.get_device(mac)

    def change_router_mac(self):
        with self.scope():
            before = {a.id for a in self.get_alerts()}
            new = "02:84:ff:dd:50:99"
            self._entries[0] = ScanEntry(self.iface.gateway, new)
            for _ in range(2):
                observation = ArpObservation(self.iface.gateway, new, 2, False, now())
                repository.record_observation(observation.ip, observation.mac, observation.ts, self._session_id)
                self.detector.observe(observation)
            self.scanner.scan_once()
            self._router_mac = new
            return [a for a in self.get_alerts() if a.id not in before]

    def set_slow(self, slow):
        self._slow = bool(slow)

    def _ping(self, address, timeout, *, source=None):
        if address == self.iface.gateway:
            return 5.0
        return None if self._slow and address == "1.1.1.1" else 15.0

    def _dns_probe(self, resolver, host, timeout, source):
        if self._dns == "error":
            raise ProbeTimeout("DNS không phản hồi", timeout * 1000)
        elapsed = 600.0 if self._dns == "slow" else 12.0
        if elapsed > timeout * 1000:
            raise ProbeTimeout("DNS hết thời hạn", timeout * 1000)
        return DNSAnswer(("192.0.2.80",), elapsed)

    def _https_probe(self, host, address, timeout, source):
        if self._web == "error":
            raise ConnectionRefusedError("Không kết nối được HTTPS")
        if self._slow:
            raise ProbeTimeout("Đường ra Internet hết thời hạn", timeout * 1000)
        return HTTPAnswer(200, 45.0)

    def _record_diagnosis(self, diagnosis):
        repository.add_diagnosis(diagnosis, self._session_id)
        self._latest_diagnosis = diagnosis

    def measure_once(self):
        with self.scope():
            for _ in range(DIAG_MIN_SAMPLES + DIAG_STABLE_WINDOWS):
                self.monitor._cycle()
            self._measurements = {
                "ts": now(), "results": {target: repository.get_pings(target, now() - timedelta(minutes=30))[-1]
                                          for target in ("router", "isp", "external")},
                "status": dict(self.monitor.target_status), "addresses": self.monitor.addresses,
            }
            self.quick_check()
            return self._latest_diagnosis

    def run_scenario(self, name):
        if name not in SCENARIOS:
            raise ValueError("Kịch bản mô phỏng không hợp lệ.")
        with self.scope():
            self.reset(self.device_count)
            if name == "stranger":
                self.add_stranger()
            elif name == "router_mac":
                self.change_router_mac()
            elif name == "slow":
                self._slow = True
            elif name in ("dns_error", "dns_slow"):
                self._dns = "error" if name == "dns_error" else "slow"
            elif name == "web_error":
                self._web = "error"
            diagnosis = self.measure_once()
            return {"alerts": self.get_alerts(), "diagnosis": diagnosis}

    def quick_check(self, timeout_ms=800, *, on_step=None, cancel=None):
        # Probes never touch storage. Release the session lock so queued GUI
        # progress can read histories between steps instead of blocking on I/O.
        steps = run_quick_check(self.iface, timeout_ms, on_step=on_step, cancel=cancel,
                                pinger=self._ping, dns_probe=self._dns_probe, https_probe=self._https_probe,
                                resolvers=("192.0.2.53",))
        with self.scope():
            if cancel is not None and cancel.is_set():
                return steps
            self._measurements["checks"] = steps
            diagnosis = diagnose_checks(steps)
            self._record_diagnosis(diagnosis)
            return steps

    def get_latest_measurements(self):
        with self.scope():
            return deepcopy(self._measurements)

    def get_latest_diagnosis(self):
        with self.scope():
            return self._latest_diagnosis

    def get_ping_history(self, target, minutes):
        with self.scope():
            return repository.get_pings(target, now() - timedelta(minutes=max(0, minutes)))

    def traceroute(self):
        with self.scope():
            hops = [Hop(1, self.iface.gateway, 5.0), Hop(2, "192.0.2.1", 15.0),
                    Hop(3, "1.1.1.1", None if self._slow else 15.0)]
            repository.add_route(hops, self._session_id)
            return hops
