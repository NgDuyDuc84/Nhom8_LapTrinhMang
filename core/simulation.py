"""Synthetic inputs processed by the real scan, ARP and diagnosis services."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
from datetime import timedelta
import ipaddress
import math
from pathlib import Path
import tempfile
import threading
from uuid import uuid4

from config import DIAG_MIN_SAMPLES, DIAG_STABLE_WINDOWS, OFFLINE_AFTER_MISSES, PING_EXTERNAL_TARGET, SIMULATION_DEFAULT_DEVICE_COUNT
from core.arp_listener import ArpObservation
from core.arp_scanner import ScanEntry, ScanResult
from core.diagnosis import diagnose_checks
from core.interfaces import NetInterface
from core.network_checks import DNSAnswer, HTTPAnswer, ProbeTimeout, ProbeUnavailable, QuickCheckStep, run_quick_check
from core.network_context import network_scope
from db import database, repository
from models import Alert, Hop, now
from extras.device_identity import device_title
from services import baseline
from services.alerts import ArpAnomalyDetector, make_stranger_alert
from services.ping_monitor import PingMonitor
from services.scan_loop import ScanLoop

__all__ = ["SCENARIOS", "SCENARIO_GROUPS", "SimulationSession", "QuickCheckStep"]

SCENARIOS = {
    "stable": "Mạng ổn", "stranger": "Thiết bị lạ truy cập mạng", "router_mac": "Router đổi MAC",
    "slow": "Mạng chậm", "dns_slow": "DNS chậm", "dns_error": "Lỗi DNS",
    "web_error": "Không truy cập được Web",
    "router_down": "Mất kết nối router", "device_offline": "Thiết bị rời mạng",
    "device_return": "Thiết bị kết nối lại", "packet_loss": "Mất gói từng đợt",
    "ip_conflict": "Trùng địa chỉ IP",
}

SCENARIO_GROUPS = {
    "baseline": ("Trạng thái chuẩn", ("stable",)),
    "devices": ("Thiết bị ra/vào mạng", ("stranger", "device_offline", "device_return")),
    "identity": ("Bất thường IP/MAC", ("router_mac", "ip_conflict")),
    "connection": ("Kết nối và đường truyền", ("slow", "packet_loss", "router_down")),
    "services": ("DNS và truy cập Web", ("dns_slow", "dns_error", "web_error")),
}


class SimulationSession:
    def __init__(self, device_count=SIMULATION_DEFAULT_DEVICE_COUNT, seed=8400):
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

    def reset(self, device_count=SIMULATION_DEFAULT_DEVICE_COUNT):
        with self.scope():
            self.device_count = max(10, min(300, int(device_count)))
            # Reset only this session's registered temporary database.
            with database.transaction() as connection:
                tables = [row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                for table in tables:
                    connection.execute('DELETE FROM "' + table.replace('"', '""') + '"')
            self._slow = False
            self._router_down = False
            self._packet_loss = False
            self._cycle_index = 0
            self.paused = False
            self.scenario = "stable"
            self._dns = self._web = "ok"
            self._latest_diagnosis = None
            self._measurements = {}
            self._router_mac = "02:84:ff:00:00:01"
            self._strangers = 0
            self._router_changes = 0
            self._conflicts = 0
            self._entries = [ScanEntry(self.iface.gateway, self._router_mac)]
            for index in range(self.device_count - 1):
                ip = str(ipaddress.IPv4Address(self.iface.ip) + index)
                mac = f"02:84:{index // 256:02x}:{index % 256:02x}:00:00"
                self._entries.append(ScanEntry(ip, mac, index == 0))
            self._session_id = repository.start_session(asdict(self.iface))
            with database.transaction() as connection:
                connection.execute("""CREATE TABLE IF NOT EXISTS SimulationEvents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL,
                    scenario TEXT NOT NULL, label TEXT NOT NULL, detail TEXT NOT NULL,
                    verdict TEXT NOT NULL, diagnosis TEXT NOT NULL, alert_count INTEGER NOT NULL)""")
            repository.set_meta("simulation_started", now().isoformat())
            repository.set_meta("simulation_paused", "0")
            self._base_entries = list(self._entries)
            self.scanner = ScanLoop(scanner=self._scan_inputs, interface_resolver=lambda: self.iface,
                                    session_provider=lambda: self._session_id,
                                    on_device=self._on_device_presence)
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
            self.measure_once(samples=DIAG_MIN_SAMPLES + DIAG_STABLE_WINDOWS)
            self._event("start", "Bắt đầu phiên mô phỏng", detail=f"{self.device_count} thiết bị, gồm router")

    def _on_device_presence(self, device, event):
        # Only confirmed transitions; the initial inventory and repeated scans
        # must not generate a notification for every device every second.
        if event not in {"offline", "online"}:
            return
        action = "đã rời mạng" if event == "offline" else "đã kết nối lại mạng"
        repository.add_alert(Alert(
            "info", f'Thiết bị "{device_title(device)}" (IP {device.ip}, MAC {device.mac}) {action}.',
            device_mac=device.mac, kind=f"device_{event}",
        ))

    def _scan_inputs(self, iface):
        targets = {e.ip for e in self._base_entries + self._entries}
        targets.update(device.ip for device in repository.list_devices())
        return ScanResult(list(self._entries), targets=targets,
                          total_hosts=len(targets), offset=0, end_offset=len(targets),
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
            device = repository.get_device(mac)
            # Keep the real detector's alert, timestamp and severity; enrich its
            # text once the demo device has received its readable name.
            message = make_stranger_alert(device).message.replace(
                f"(MAC {mac})", f"(IP {ip}, MAC {mac})")
            with database.transaction() as connection:
                connection.execute("UPDATE Alerts SET message=? WHERE device_mac=? AND kind='stranger'",
                                   (message, mac))
            return device

    def change_router_mac(self):
        with self.scope():
            before = {a.id for a in self.get_alerts()}
            self._router_changes += 1
            new = f"02:84:ff:dd:{self._router_changes // 256:02x}:{self._router_changes % 256:02x}"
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
        if self._router_down:
            return None
        if address == self.iface.gateway:
            return round(5.0 + math.sin(self._cycle_index * .7) * .8, 2)
        if address == PING_EXTERNAL_TARGET and (self._slow or self._loss_burst()):
            return None
        return round(15.0 + math.sin(self._cycle_index * .4) * 2.5, 2)

    def _loss_burst(self):
        return self._packet_loss and self._cycle_index % 6 in (0, 1)

    def _dns_probe(self, resolver, host, timeout, source):
        if self._router_down:
            raise ProbeUnavailable("Chưa kiểm tra DNS vì router không phản hồi")
        if self._dns == "error":
            raise ProbeTimeout("DNS không phản hồi", timeout * 1000)
        elapsed = 600.0 if self._dns == "slow" else 12.0
        if elapsed > timeout * 1000:
            raise ProbeTimeout("DNS hết thời hạn", timeout * 1000)
        return DNSAnswer(("192.0.2.80",), elapsed)

    def _https_probe(self, host, address, timeout, source):
        if self._web == "error":
            raise ConnectionRefusedError("Không kết nối được HTTPS")
        if self._router_down:
            raise ProbeUnavailable("Chưa kiểm tra HTTPS vì router không phản hồi")
        if self._slow or self._loss_burst():
            raise ProbeTimeout("Đường ra Internet hết thời hạn", timeout * 1000)
        return HTTPAnswer(200, 45.0)

    def _record_diagnosis(self, diagnosis):
        repository.add_diagnosis(diagnosis, self._session_id)
        self._latest_diagnosis = diagnosis

    def measure_once(self, *, samples=1):
        with self.scope():
            for _ in range(samples):
                self._cycle_index += 1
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
            before = {alert.id for alert in self.get_alerts()}
            self._slow = self._router_down = self._packet_loss = False
            self._dns = self._web = "ok"
            self._entries = list(self._base_entries)
            self._router_mac = self._base_entries[0].mac
            previous_scenario = self.scenario
            self.scenario = name
            repository.set_meta("gateway_mac", self._base_entries[0].mac)
            self.detector = ArpAnomalyDetector(self.iface.gateway, self.list_devices(),
                                              subnet=f"{self.iface.ip}/{self.iface.netmask}")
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
            elif name == "router_down":
                self._router_down = True
                self._entries = [entry for entry in self._entries if entry.ip != self.iface.gateway]
            elif name == "device_offline":
                self._entries = self._entries[:-1]
            elif name == "packet_loss":
                self._packet_loss = True
            elif name == "ip_conflict":
                self._add_ip_conflict()
            # Presence must still pass the real missed-scan threshold.
            for _ in range(OFFLINE_AFTER_MISSES):
                self.scanner.scan_once()
            diagnosis = self.measure_once()
            alerts = [alert for alert in self.get_alerts() if alert.id not in before]
            recovered = ((name == "stable" and previous_scenario not in {"stable", "device_return"}) or
                         (name == "device_return" and previous_scenario == "device_offline"))
            kind = "recovery" if recovered else "scenario"
            label = "Khôi phục mạng" if recovered and name == "stable" else SCENARIOS[name]
            detail = f"Đã phục hồi từ: {SCENARIOS[previous_scenario]}; giữ nguyên lịch sử" if recovered else ""
            if alerts:
                detail = "\n".join(alert.message for alert in alerts)
            elif name == "device_offline":
                detail = f"Thiết bị {self._base_entries[-1].ip} vắng mặt qua {OFFLINE_AFTER_MISSES} lượt quét"
            self._event(kind, label, detail=detail, alert_count=len(alerts))
            return {"alerts": alerts, "diagnosis": diagnosis}

    def _add_ip_conflict(self):
        entry = self._base_entries[-1]
        self._conflicts += 1
        conflict = ScanEntry(entry.ip, f"02:de:cf:{self._conflicts // 256:02x}:{self._conflicts % 256:02x}:01")
        self._entries.append(conflict)
        for claim in (entry, conflict):
            observation = ArpObservation(claim.ip, claim.mac, 2, False, now())
            repository.record_observation(claim.ip, claim.mac, observation.ts, self._session_id)
            self.detector.observe(observation)

    def _event(self, kind, label, *, detail="", alert_count=0):
        diagnosis = self._latest_diagnosis
        with database.transaction() as connection:
            connection.execute("INSERT INTO SimulationEvents(ts,kind,scenario,label,detail,verdict,diagnosis,alert_count) VALUES(?,?,?,?,?,?,?,?)",
                               (now().isoformat(), kind, self.scenario, label, detail,
                                diagnosis.verdict if diagnosis else "unknown",
                                diagnosis.text if diagnosis else "", alert_count))

    def set_paused(self, paused):
        with self.scope():
            paused = bool(paused)
            if paused == self.paused:
                return
            self.paused = paused
            repository.set_meta("simulation_paused", "1" if paused else "0")
            self._event("pause" if paused else "resume", "Tạm dừng" if paused else "Tiếp tục")

    def tick(self):
        with self.scope():
            if self.paused:
                return None
            previous = self._latest_diagnosis
            self.scanner.scan_once()
            diagnosis = self.measure_once()
            if previous and diagnosis.verdict != previous.verdict:
                self._event("diagnosis", "Kết luận thay đổi")
            return diagnosis

    def get_summary(self):
        from core.simulation_summary import read_simulation_summary
        with self.scope():
            return read_simulation_summary()

    def quick_check(self, timeout_ms=800, *, on_step=None, cancel=None):
        # Probes never touch storage. Release the session lock so queued GUI
        # progress can read histories between steps instead of blocking on I/O.
        steps = run_quick_check(self.iface, timeout_ms, on_step=on_step, cancel=cancel,
                                pinger=self._ping, dns_probe=self._dns_probe, https_probe=self._https_probe,
                                resolvers=("192.0.2.53",), internet_target=PING_EXTERNAL_TARGET)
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
            hops = [Hop(1, self.iface.gateway, None if self._router_down else 5.0),
                    Hop(2, "192.0.2.1", None if self._router_down else 15.0),
                    Hop(3, PING_EXTERNAL_TARGET, None if self._router_down or self._slow or self._loss_burst() else 15.0)]
            repository.add_route(hops, self._session_id)
            return hops
