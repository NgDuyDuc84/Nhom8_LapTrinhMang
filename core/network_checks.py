"""Bounded DNS/HTTPS probes and the shared quick-check pipeline (no Qt)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import ipaddress
import queue
import secrets
import socket
import ssl
import struct
import threading
import time

from core.dns_wire import query, read_name, records
from models import now

CHECK_HOST = "www.example.com"
DNS_SLOW_MS = 500.0


class ProbeUnavailable(RuntimeError):
    """No usable source/resolver or prerequisite; do not label a network failure."""


class ProbeTimeout(TimeoutError):
    """Transport timeout with a measured duration (also supports virtual time)."""
    def __init__(self, message, elapsed_ms):
        super().__init__(message)
        self.elapsed_ms = float(elapsed_ms)


@dataclass(frozen=True)
class DNSAnswer:
    addresses: tuple[str, ...]
    elapsed_ms: float


@dataclass(frozen=True)
class HTTPAnswer:
    status_code: int
    elapsed_ms: float


@dataclass(frozen=True)
class QuickCheckStep:
    name: str
    status: str = "unknown"
    detail: str = "Chưa kiểm tra"
    elapsed_ms: float = 0.0
    address: str = ""
    ts: datetime = field(default_factory=now)


def _remaining(deadline):
    value = deadline - time.monotonic()
    if value <= 0:
        raise TimeoutError("Hết thời hạn kiểm tra")
    return value


def _receive_exact(sock, size, deadline):
    data = bytearray()
    while len(data) < size:
        sock.settimeout(_remaining(deadline))
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise OSError("DNS đóng kết nối trước khi gửi đủ dữ liệu")
        data.extend(chunk)
    return bytes(data)


def _dns_response(payload, ident, host):
    received, flags, questions, answers, _, _ = struct.unpack_from("!6H", payload)
    if received != ident or not flags & 0x8000 or flags & 0x7800 or questions != 1:
        raise ValueError("Phản hồi DNS không khớp truy vấn")
    name, offset = read_name(payload, 12)
    if name.casefold() != host.rstrip(".").casefold() + "." or struct.unpack_from("!HH", payload, offset) != (1, 1):
        raise ValueError("Câu hỏi trong phản hồi DNS không khớp")
    if flags & 0x000F:
        raise OSError(f"DNS trả mã lỗi {flags & 0x000F}")
    if flags & 0x0200:
        return None  # Retry the same query over TCP within the same deadline.
    entries = records(payload)[:answers]
    allowed = {name.casefold()}
    for _ in range(16):
        aliases = {value.casefold() for owner, kind, klass, _, value in entries
                   if kind == 5 and klass == 1 and owner.casefold() in allowed and value}
        if aliases <= allowed:
            break
        allowed.update(aliases)
    addresses = tuple(dict.fromkeys(value for owner, kind, klass, _, value in entries
                                   if kind == 1 and klass == 1 and owner.casefold() in allowed and value))
    if not addresses:
        raise OSError("DNS không trả địa chỉ IPv4 cho tên miền kiểm tra")
    return addresses


def probe_dns(resolver, host, timeout, source="") -> DNSAnswer:
    """Query the selected adapter's DNS, avoiding unbounded OS getaddrinfo()."""
    started = time.monotonic()
    deadline = started + timeout
    ipaddress.IPv4Address(resolver)
    host = host.encode("idna").decode("ascii")
    ident = secrets.randbelow(65536)
    packet = query(ident, host, 1)
    packet = packet[:2] + struct.pack("!H", 0x0100) + packet[4:]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if source:
            sock.bind((source, 0))
        sock.settimeout(_remaining(deadline))
        sock.connect((resolver, 53))
        sock.send(packet)
        payload = sock.recv(65535)
    addresses = _dns_response(payload, ident, host)
    if addresses is None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if source:
                sock.bind((source, 0))
            sock.settimeout(_remaining(deadline))
            sock.connect((resolver, 53))
            sock.settimeout(_remaining(deadline))
            sock.sendall(struct.pack("!H", len(packet)) + packet)
            size = struct.unpack("!H", _receive_exact(sock, 2, deadline))[0]
            addresses = _dns_response(_receive_exact(sock, size, deadline), ident, host)
            if addresses is None:
                raise ValueError("Phản hồi DNS TCP bị cắt")
    return DNSAnswer(addresses, (time.monotonic() - started) * 1000)


def probe_https(host, address, timeout, source="") -> HTTPAnswer:
    """Check TCP, verified TLS/SNI and an HTTP response under one deadline."""
    ipaddress.IPv4Address(address)
    started = time.monotonic()
    deadline = started + timeout
    context = ssl.create_default_context()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
        if source:
            raw.bind((source, 0))
        raw.settimeout(_remaining(deadline))
        raw.connect((address, 443))
        raw.settimeout(_remaining(deadline))
        with context.wrap_socket(raw, server_hostname=host) as sock:
            sock.settimeout(_remaining(deadline))
            sock.sendall(f"HEAD / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode("ascii"))
            response = bytearray()
            while b"\r\n" not in response and len(response) < 4096:
                sock.settimeout(_remaining(deadline))
                chunk = sock.recv(min(1024, 4096 - len(response)))
                if not chunk:
                    break
                response.extend(chunk)
            parts = bytes(response).split(b"\r\n", 1)[0].split()
            if (b"\r\n" not in response or len(parts) < 2 or parts[0] not in (b"HTTP/1.0", b"HTTP/1.1")
                    or len(parts[1]) != 3 or not parts[1].isdigit()):
                raise OSError("HTTPS không trả dòng trạng thái HTTP hợp lệ")
            return HTTPAnswer(int(parts[1]), (time.monotonic() - started) * 1000)


def _bounded(call, timeout, cancel):
    """Never wait for a stalled provider; a late result has no callbacks/storage."""
    completed = queue.Queue(maxsize=1)
    def worker():
        try:
            completed.put((call(), None))
        except Exception as exc:
            completed.put((None, exc))
    threading.Thread(target=worker, name="netguard-quick-probe", daemon=True).start()
    deadline = time.monotonic() + timeout
    while True:
        if cancel.is_set():
            raise ProbeUnavailable("Đã hủy kiểm tra")
        try:
            result, error = completed.get(timeout=min(0.025, _remaining(deadline)))
            if error:
                raise error
            return result
        except queue.Empty:
            continue


def run_quick_check(iface, timeout_ms=800, *, on_step=None, cancel=None, total_timeout_ms=3500,
                    pinger=None, dns_probe=None, https_probe=None, resolvers=None,
                    host=CHECK_HOST, internet_target="1.1.1.1") -> list[QuickCheckStep]:
    """Four ordered steps; per-step timeout plus a 3.5 s overall deadline."""
    from core.icmp import ping_once
    from core.windows_network import adapters
    timeout = max(0.05, min(5.0, float(timeout_ms) / 1000))
    overall_deadline = time.monotonic() + max(0.05, float(total_timeout_ms) / 1000)
    cancel = cancel or threading.Event()
    pinger = pinger or ping_once
    dns_probe = dns_probe or probe_dns
    https_probe = https_probe or probe_https
    steps, dns_answer = [], None
    source = iface.ip if iface else ""

    def step(name, address, operation, interpret):
        started = time.monotonic()
        try:
            if not iface or not iface.is_up or not source or not iface.gateway:
                raise ProbeUnavailable("Chưa có kết nối LAN/gateway để kiểm tra")
            if cancel.is_set():
                raise ProbeUnavailable("Đã hủy kiểm tra")
            remaining = overall_deadline - time.monotonic()
            if remaining <= 0:
                raise ProbeUnavailable("Đã hết thời gian toàn lượt; chưa chạy bước này")
            budget = min(timeout, remaining)
            value = _bounded(lambda: operation(budget), budget, cancel)
            status, detail, elapsed = interpret(value)
            result = QuickCheckStep(name, status, detail, elapsed, address)
        except ProbeUnavailable as exc:
            result = QuickCheckStep(name, "unknown", str(exc), 0, address)
        except (PermissionError, RuntimeError) as exc:
            result = QuickCheckStep(name, "unknown", f"Chưa thể đo: {exc}", 0, address)
        except Exception as exc:
            detail = "Hết thời hạn kiểm tra" if isinstance(exc, TimeoutError) else str(exc)
            result = QuickCheckStep(name, "error", detail,
                                    getattr(exc, "elapsed_ms", (time.monotonic() - started) * 1000), address)
        steps.append(result)
        if on_step:
            on_step(result)
        return result

    def ping_result(rtt):
        return ("error", "Không có phản hồi ICMP", timeout * 1000) if rtt is None else (
            "ok", "Có phản hồi ICMP", float(rtt))

    step("Router", iface.gateway if iface else "", lambda budget: pinger(iface.gateway, budget, source=source), ping_result)
    # Only numeric targets: OS name resolution must not escape the deadline.
    def internet(budget):
        ipaddress.IPv4Address(internet_target)
        return pinger(internet_target, budget, source=source)
    step("Internet", internet_target, internet, ping_result)

    def dns(budget):
        nonlocal resolvers
        started = time.monotonic()
        if resolvers is None:
            resolvers = next((a.dns_servers for a in adapters() if a.index == iface.index), ())
        if not resolvers:
            raise ProbeUnavailable("Card mạng chưa có máy chủ DNS IPv4")
        deadline = time.monotonic() + budget
        last_error = None
        for resolver in resolvers:
            try:
                answer = dns_probe(resolver, host, _remaining(deadline), source)
                return DNSAnswer(answer.addresses, max(answer.elapsed_ms, (time.monotonic() - started) * 1000))
            except (OSError, ValueError) as exc:
                last_error = exc
        raise last_error or OSError("DNS không phản hồi")
    def dns_result(answer):
        nonlocal dns_answer
        dns_answer = answer
        return ("error" if answer.elapsed_ms >= DNS_SLOW_MS else "ok",
                "DNS phản hồi chậm" if answer.elapsed_ms >= DNS_SLOW_MS else "DNS phân giải thành công",
                answer.elapsed_ms)
    step("DNS", host, dns, dns_result)

    def web(budget):
        if not dns_answer or not dns_answer.addresses:
            raise ProbeUnavailable("Chưa thể kiểm tra HTTPS vì chưa phân giải được DNS")
        return https_probe(host, dns_answer.addresses[0], budget, source)
    step("Web/HTTPS", f"https://{host}", web, lambda answer: (
        "ok" if 200 <= answer.status_code < 400 else "error",
        f"HTTPS trả HTTP {answer.status_code}", answer.elapsed_ms))
    return steps
