"""Session mo phong mang, khong tao packet va khong ghi CSDL."""

from __future__ import annotations

import ipaddress
import random
import threading
import time
from dataclasses import dataclass
from datetime import timedelta

from models import Alert, Diagnosis, Device, PingResult, now


SCENARIOS = {
    "stable": "Mạng ổn",
    "stranger": "Thiết bị lạ",
    "router_mac": "Router đổi MAC",
    "slow": "Mạng chậm",
    "dns_error": "Lỗi DNS",
    "web_error": "Không truy cập được Web",
}


@dataclass
class QuickCheckStep:
    name: str
    status: str = "pending"
    detail: str = ""
    elapsed_ms: float = 0.0


class SimulationSession:
    """Du lieu va trang thai mo phong dung rieng, co the tao lap lai."""

    def __init__(self, device_count: int = 50, seed: int = 8400) -> None:
        self._lock = threading.RLock()
        self._random = random.Random(seed)
        self._devices: dict[str, Device] = {}
        self._alerts: list[Alert] = []
        self._diagnoses: list[Diagnosis] = []
        self._pings: dict[str, list[PingResult]] = {"router": [], "isp": [], "external": []}
        self._measurements: dict = {}
        self._slow = False
        self._dns = "ok"
        self._web = "ok"
        self._router_ip = "192.168.50.1"
        self._router_mac = "aa:bb:cc:00:50:01"
        self.reset(device_count)

    def reset(self, device_count: int = 50) -> None:
        device_count = max(10, min(300, int(device_count)))
        with self._lock:
            self._random.seed(device_count * 8400)
            self._devices = {}
            self._alerts = []
            self._diagnoses = []
            self._pings = {"router": [], "isp": [], "external": []}
            self._measurements = {}
            self._slow = False
            self._dns = "ok"
            self._web = "ok"
            self._router_mac = "aa:bb:cc:00:50:01"
            for index in range(device_count):
                mac = f"02:84:{index // 256:02x}:{index % 256:02x}:00:{index % 10:02x}"
                ip = str(ipaddress.IPv4Address(int(ipaddress.IPv4Address("192.168.50.10")) + index))
                device = Device(ip, mac, name=f"Thiết bị giả #{index + 1}",
                                vendor="Thiết bị mô phỏng", online=True,
                                trusted=index % 7 == 0, is_self=index == 0)
                self._devices[mac] = device
            self._router = Device(self._router_ip, self._router_mac, name="Router mô phỏng",
                                  online=True, trusted=True)
            self._devices[self._router_mac] = self._router

    def list_devices(self) -> list[Device]:
        with self._lock:
            return [Device(**vars(device)) for device in self._devices.values()]

    def set_trusted(self, mac: str, trusted: bool) -> None:
        with self._lock:
            if mac.lower() in self._devices:
                self._devices[mac.lower()].trusted = trusted

    def rename(self, mac: str, name: str, note: str) -> None:
        with self._lock:
            if mac.lower() in self._devices:
                self._devices[mac.lower()].name = name
                self._devices[mac.lower()].note = note

    def get_alerts(self) -> list[Alert]:
        with self._lock:
            return list(reversed(self._alerts))

    def add_stranger(self) -> Device:
        with self._lock:
            index = len([d for d in self._devices.values() if d.mac.startswith("de:ad")])
            mac = f"de:ad:{index:02x}:84:50:{index:02x}"
            device = Device(f"192.168.50.{200 + index}", mac, name="Thiết bị lạ mô phỏng",
                            online=True, trusted=False, randomized_mac=index % 2 == 0)
            self._devices[mac] = device
            alert = Alert("warning",
                          f'Thiết bị chưa tin cậy "Thiết bị lạ mô phỏng" (MAC {mac}) vừa xuất hiện trong mạng.',
                          device_mac=mac, kind="stranger")
            self._alerts.append(alert)
            return device

    def change_router_mac(self) -> list[Alert]:
        with self._lock:
            old = self._router_mac
            new = "aa:bb:cc:dd:50:99"
            self._devices.pop(old, None)
            self._router_mac = new
            self._router = Device(self._router_ip, new, name="Router mô phỏng",
                                  online=True, trusted=True)
            self._devices[new] = self._router
            alerts = [Alert(
                "danger",
                f"Địa chỉ gateway {self._router_ip} đang được MAC {new} sử dụng thay cho MAC {old}.",
                new,
                kind="gateway_change",
            )]
            self._alerts.extend(alerts)
            return alerts

    def set_slow(self, slow: bool) -> None:
        self._slow = bool(slow)

    def run_scenario(self, name: str) -> dict:
        name = name if name in SCENARIOS else "stable"
        alerts: list[Alert] = []
        if name == "stranger":
            alerts = [Alert("warning",
                            f'Thiết bị chưa tin cậy "Thiết bị lạ mô phỏng" vừa xuất hiện.',
                            kind="stranger")]
            self._alerts.extend(alerts)
        elif name == "router_mac":
            alerts = self.change_router_mac()
        elif name == "slow":
            self.set_slow(True)
            self._dns = "slow"
        elif name == "dns_error":
            self._dns = "error"
        elif name == "web_error":
            self._web = "error"
        else:
            self._slow = False
            self._dns = "ok"
            self._web = "ok"
        diagnosis = self.measure_once()
        return {"alerts": alerts, "diagnosis": diagnosis}

    def measure_once(self) -> Diagnosis:
        now_ms = time.monotonic()
        base = 650.0 if self._slow else 5.0
        values = {
            "router": base * 0.35,
            "isp": base * 0.7,
            "external": base,
        }
        ts = now()
        for target, rtt in values.items():
            result = PingResult(target, rtt if rtt < 500 else None,
                                100.0 if rtt >= 500 else 0.0,
                                ts=ts, address=("192.168.50.1" if target == "router" else "1.1.1.1"),
                                status="timeout" if rtt >= 500 else "ok")
            self._pings[target].append(result)
            self._pings[target] = self._pings[target][-30:]
        if self._slow:
            diagnosis = Diagnosis("internet_issue",
                                  "Mô phỏng: mạng chậm ở đường ra Internet; DNS có thể vẫn phản hồi.")
        else:
            diagnosis = Diagnosis("ok",
                                  "Mô phỏng: router, Internet, DNS và Web đang phản hồi tốt.")
        if self._dns == "error":
            diagnosis = Diagnosis("unknown",
                                  "Mô phỏng: DNS lỗi; chưa thể xác định tên miền.")
        elif self._dns == "slow":
            diagnosis = Diagnosis("internet_issue",
                                  "Mô phỏng: DNS phản hồi chậm; kiểm tra resolver và đường ra DNS.")
        if self._web == "error":
            diagnosis = Diagnosis("internet_issue",
                                  "Mô phỏng: Internet/DNS có thể hoạt động nhưng HTTPS không truy cập được.")
        self._diagnoses.append(diagnosis)
        self._diagnoses = self._diagnoses[-500:]
        self._measurements = {
            "ts": ts,
            "results": {
                target: self._pings[target][-1] if self._pings[target] else None
                for target in ("router", "isp", "external")
            },
            "status": {target: "Mô phỏng" for target in ("router", "isp", "external")},
            "addresses": {
                "router": "192.168.50.1",
                "isp": "10.0.0.1",
                "external": "1.1.1.1",
            },
        }
        return diagnosis

    def get_latest_measurements(self) -> dict:
        with self._lock:
            return dict(self._measurements)

    def get_latest_diagnosis(self) -> Diagnosis | None:
        with self._lock:
            return self._diagnoses[-1] if self._diagnoses else None

    def get_ping_history(self, target: str, minutes: int) -> list[PingResult]:
        cutoff = now() - timedelta(minutes=max(1, minutes))
        with self._lock:
            return [p for p in self._pings.get(target, []) if p.ts >= cutoff]

    def quick_check(self, timeout_ms: int = 2500) -> list[QuickCheckStep]:
        """Chay tung buoc co gioi han va khong gui packet ra LAN."""
        timeout = max(100, int(timeout_ms)) / 1000.0
        steps = [
            QuickCheckStep("Router"),
            QuickCheckStep("Internet"),
            QuickCheckStep("DNS"),
            QuickCheckStep("Web/HTTPS"),
        ]
        started = time.monotonic()
        for step in steps:
            step_started = time.monotonic()
            time.sleep(min(0.02, timeout))
            elapsed = (time.monotonic() - step_started) * 1000.0
            step.elapsed_ms = elapsed
            if elapsed > timeout * 1000.0:
                step.status = "unknown"
                step.detail = "Hết thời hạn"
            elif step.name == "Router":
                step.status = "ok"
                step.detail = "Router mô phỏng phản hồi"
            elif step.name == "Internet":
                step.status = "ok" if not self._slow else "error"
                step.detail = "Internet ổn" if not self._slow else "Không truy cập Internet"
            elif step.name == "DNS":
                if self._dns == "error":
                    step.status = "error"
                    step.detail = "DNS lỗi"
                elif self._dns == "slow":
                    step.status = "error"
                    step.detail = "DNS phản hồi chậm"
                else:
                    step.status = "ok"
                    step.detail = "DNS phản hồi"
            else:
                if self._web == "error":
                    step.status = "error"
                    step.detail = "HTTPS không truy cập được"
                else:
                    step.status = "ok"
                    step.detail = "HTTPS hoạt động"
        return steps
