"""Acceptance and transport tests; no external network or real user storage."""
import socket
import ssl
import struct
import threading
import time
from unittest.mock import Mock

import pytest

from core import network_checks as checks
from core.diagnosis import diagnose_checks
from core.dns_wire import query
from core.interfaces import NetInterface


@pytest.fixture
def iface():
    return NetInterface("Wi-Fi", "test", "192.168.1.9", "255.255.255.0", "192.168.1.1",
                        "00:11:22:33:44:55", False, True, 7)


def run(iface, *, dns=None, web=None, ping=None, **kwargs):
    return checks.run_quick_check(iface, pinger=ping or (lambda *a, **k: 3.5),
                                  dns_probe=dns or (lambda *a: checks.DNSAnswer(("192.0.2.80",), 12)),
                                  https_probe=web or (lambda *a: checks.HTTPAnswer(200, 45)),
                                  resolvers=("192.0.2.53",), **kwargs)


def test_results_report_each_step_and_actual_probe_latency(iface):
    progress = []
    steps = run(iface, on_step=progress.append)
    assert progress == steps
    assert [s.name for s in steps] == ["Router", "Internet", "DNS", "Web/HTTPS"]
    assert [s.elapsed_ms for s in steps] == [3.5, 3.5, 12, 45]
    assert all(s.status == "ok" for s in steps)
    assert diagnose_checks(steps).verdict == "ok"


def test_dns_uses_the_selected_adapters_resolver_and_source(iface, monkeypatch):
    from core.windows_network import Adapter
    monkeypatch.setattr("core.windows_network.adapters", lambda: [
        Adapter(8, "Other", "", "", "", True, ("192.0.2.99",)),
        Adapter(7, "Selected", "", "", "", True, ("192.168.1.1",))])
    dns = Mock(return_value=checks.DNSAnswer(("192.0.2.80",), 12))
    steps = checks.run_quick_check(iface, pinger=lambda *a, **k: 3.5,
                                   dns_probe=dns, https_probe=lambda *a: checks.HTTPAnswer(200, 45))
    assert steps[2].status == "ok"
    assert dns.call_args.args[0] == "192.168.1.1"
    assert dns.call_args.args[3] == iface.ip


@pytest.mark.parametrize("duration,expected", [(12, "ok"), (600, "dns_slow")])
def test_dns_latency_changes_common_diagnosis(iface, duration, expected):
    steps = run(iface, dns=lambda *args: checks.DNSAnswer(("192.0.2.80",), duration))
    assert diagnose_checks(steps).verdict == expected


def test_dns_error_skips_https_and_is_distinct_from_web_error(iface):
    web = Mock()
    def broken(*args):
        raise TimeoutError()
    steps = run(iface, dns=broken, web=web)
    assert steps[2].status == "error"
    assert steps[3].status == "unknown"
    web.assert_not_called()
    assert diagnose_checks(steps).verdict == "dns_issue"
    steps = run(iface, web=broken)
    assert steps[2].status == "ok" and steps[3].status == "error"
    assert diagnose_checks(steps).verdict == "web_issue"


@pytest.mark.parametrize("code,expected", [(200, "ok"), (302, "ok"), (403, "web_issue"), (503, "web_issue")])
def test_https_requires_successful_http_response(iface, code, expected):
    assert diagnose_checks(run(iface, web=lambda *a: checks.HTTPAnswer(code, 30))).verdict == expected


def test_unavailable_or_no_permission_is_unknown_not_packet_loss(iface):
    assert all(s.status == "unknown" for s in run(None))
    def denied(*args, **kwargs):
        raise PermissionError("ICMP permission")
    steps = run(iface, ping=denied)
    assert steps[0].status == steps[1].status == "unknown"
    assert diagnose_checks(steps).verdict == "ok"  # HTTPS proves connectivity even if ping is blocked.


def test_stalled_providers_cannot_escape_deadlines_or_deliver_late_progress(iface):
    release = threading.Event()
    progress = []
    def stall(*args, **kwargs):
        release.wait(2)
        return 3.5
    started = time.monotonic()
    try:
        steps = run(iface, timeout_ms=50, ping=stall, on_step=progress.append)
        assert time.monotonic() - started < 0.6
        assert steps[0].status == steps[1].status == "error"
        assert len(progress) == 4
    finally:
        release.set()
    assert len(progress) == 4


def test_cancellation_skips_remaining_network_operations(iface):
    cancel = threading.Event()
    dns, web = Mock(), Mock()
    steps = run(iface, cancel=cancel, on_step=lambda s: cancel.set(), dns=dns, web=web)
    assert steps[0].status == "ok"
    assert all(s.status == "unknown" for s in steps[1:])
    dns.assert_not_called()
    web.assert_not_called()


def test_overall_deadline_caps_large_per_step_timeouts(iface):
    release = threading.Event()
    def stall(*args, **kwargs):
        release.wait(1)
        return 3.5
    started = time.monotonic()
    try:
        steps = run(iface, timeout_ms=1000, total_timeout_ms=100, ping=stall)
        assert time.monotonic() - started < .5
        assert len(steps) == 4
        assert all(step.status != "ok" for step in steps)
        assert all(step.status == "unknown" for step in steps[1:])
    finally:
        release.set()


def answer_packet(ident=12, flags=0x8180, host="www.example.com"):
    question = query(ident, host, 1)[12:]
    answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + socket.inet_aton("192.0.2.80")
    return struct.pack("!6H", ident, flags, 1, 1, 0, 0) + question + answer


def test_dns_parser_rejects_wrong_id_question_rcode_and_truncation():
    assert checks._dns_response(answer_packet(), 12, "www.example.com") == ("192.0.2.80",)
    for packet in (answer_packet(ident=13), answer_packet(host="other.example.com"), b"short"):
        with pytest.raises((ValueError, struct.error)):
            checks._dns_response(packet, 12, "www.example.com")
    with pytest.raises(OSError):
        checks._dns_response(answer_packet(flags=0x8183), 12, "www.example.com")
    assert checks._dns_response(answer_packet(flags=0x8380), 12, "www.example.com") is None


def socket_mock(payloads):
    sock = Mock()
    sock.__enter__ = Mock(return_value=sock)
    sock.__exit__ = Mock(return_value=False)
    sock.recv.side_effect = payloads
    return sock


def test_dns_transport_uses_recursive_query_source_and_bounded_tcp_fallback(monkeypatch):
    monkeypatch.setattr(checks.secrets, "randbelow", lambda size: 12)
    packet = answer_packet()
    udp = socket_mock([answer_packet(flags=0x8380)])
    tcp = socket_mock([struct.pack("!H", len(packet)), packet[:5], packet[5:]])
    factory = Mock(side_effect=[udp, tcp])
    monkeypatch.setattr(checks.socket, "socket", factory)
    result = checks.probe_dns("192.0.2.53", "www.example.com", .5, "192.168.1.9")
    assert result.addresses == ("192.0.2.80",)
    for sock in (udp, tcp):
        sock.bind.assert_called_once_with(("192.168.1.9", 0))
        sock.connect.assert_called_once_with(("192.0.2.53", 53))
        assert all(0 < call.args[0] <= .5 for call in sock.settimeout.call_args_list)
    sent = udp.send.call_args.args[0]
    assert struct.unpack_from("!H", sent, 2)[0] == 0x0100
    assert tcp.sendall.call_args.args[0] == struct.pack("!H", len(sent)) + sent


def test_https_uses_numeric_ip_verified_context_sni_and_http(monkeypatch):
    raw = socket_mock([])
    tls = socket_mock([b"HTTP/1.1 2", b"00 OK\r\nContent-Length: 0\r\n\r\n"])
    context = ssl.create_default_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    wrapped = Mock(wrap_socket=Mock(return_value=tls))
    monkeypatch.setattr(checks.ssl, "create_default_context", lambda: wrapped)
    monkeypatch.setattr(checks.socket, "socket", lambda *a: raw)
    result = checks.probe_https("www.example.com", "192.0.2.80", .5, "192.168.1.9")
    assert result.status_code == 200
    raw.connect.assert_called_once_with(("192.0.2.80", 443))
    wrapped.wrap_socket.assert_called_once_with(raw, server_hostname="www.example.com")
    assert b"Host: www.example.com\r\n" in tls.sendall.call_args.args[0]
    assert all(0 < call.args[0] <= .5 for call in tls.settimeout.call_args_list)


def test_tls_certificate_error_is_red_web_error(iface):
    def invalid(*args):
        raise ssl.SSLCertVerificationError("Invalid certificate")
    steps = run(iface, web=invalid)
    assert steps[-1].status == "error" and diagnose_checks(steps).verdict == "web_issue"
