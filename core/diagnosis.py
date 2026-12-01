"""Quy tắc thuần để kết luận vị trí có vấn đề mạng."""

from __future__ import annotations

from dataclasses import dataclass

from config import (
    DIAG_MIN_SAMPLES,
    LOSS_BAD_PCT,
    RTT_BAD_FACTOR,
    RTT_BAD_MIN_MS,
)
from models import Diagnosis

__all__ = ["TargetStats", "is_bad", "diagnose"]


def diagnose_checks(steps) -> Diagnosis:
    """Interpret the same measurements in live and simulated quick checks."""
    checks = {step.name: step for step in steps}
    dns, web = checks.get("DNS"), checks.get("Web/HTTPS")
    if dns and dns.status == "error":
        slow = "chậm" in dns.detail
        return Diagnosis("dns_slow" if slow else "dns_issue",
                         "DNS phản hồi chậm; truy cập bằng tên miền có thể chậm." if slow else
                         "DNS lỗi hoặc hết thời hạn; chưa phân giải được tên miền kiểm tra.")
    if web and web.status == "error":
        internet = checks.get("Internet")
        if internet and internet.status == "error":
            return Diagnosis("internet_issue", "Đích Internet và Web/HTTPS cùng không phản hồi; nghi ngờ đường ra Internet.")
        return Diagnosis("web_issue", "DNS hoạt động nhưng không truy cập được Web qua HTTPS. " + web.detail)
    if web and web.status == "ok":
        if all(checks.get(name) and checks[name].status == "ok" for name in ("Router", "Internet", "DNS")):
            return Diagnosis("ok", "Mạng ổn: router, Internet, DNS và Web/HTTPS đều phản hồi.")
        return Diagnosis("ok", "DNS và Web/HTTPS truy cập được; một mốc ICMP chưa phản hồi, có thể hạn chế ping.")
    router = checks.get("Router")
    if router and router.status == "error":
        return Diagnosis("home_issue", "Router không phản hồi kiểm tra; cần kiểm tra kết nối LAN/router.")
    internet = checks.get("Internet")
    if internet and internet.status == "error":
        return Diagnosis("internet_issue", "Đích Internet không phản hồi; chưa xác nhận được truy cập Web.")
    return Diagnosis("unknown", "Chưa đủ kết quả để kết luận DNS và Web. Xem trạng thái từng bước.")


@dataclass(frozen=True)
class TargetStats:
    """Thống kê cửa sổ ping của một mốc mạng."""

    loss_pct: float
    rtt_median: float | None
    rtt_baseline: float | None
    samples: int
    available: bool = True
    rtt_limit: float | None = None


def is_bad(stats: TargetStats) -> bool:
    """True khi mất gói vượt ngưỡng hoặc RTT vượt nền một cách rõ rệt."""
    if not stats.available or stats.samples < DIAG_MIN_SAMPLES:
        return False
    if stats.loss_pct > LOSS_BAD_PCT:
        return True
    if stats.rtt_median is not None and stats.rtt_limit is not None and stats.rtt_median > stats.rtt_limit:
        return True
    if stats.rtt_median is None or stats.rtt_baseline is None:
        return False
    threshold = max(RTT_BAD_FACTOR * stats.rtt_baseline, RTT_BAD_MIN_MS)
    return stats.rtt_median > threshold


def diagnose(
    router: TargetStats,
    isp: TargetStats | None,
    external: TargetStats,
) -> Diagnosis:
    """Kết luận lỗi ở mạng nhà, ISP, Internet hoặc chưa đủ dữ liệu."""
    if not external.available or external.samples < DIAG_MIN_SAMPLES:
        return Diagnosis("unknown", "Chưa đủ dữ liệu đích cuối để đối chiếu đường truyền.")
    external_bad = is_bad(external)
    router_bad = is_bad(router)
    hop_bad = bool(isp and is_bad(isp))
    if not router.available or router.samples < DIAG_MIN_SAMPLES:
        return Diagnosis("unknown", "Chưa đủ dữ liệu ping router để đối chiếu.")
    if not external_bad:
        if router_bad or hop_bad:
            return Diagnosis("unknown", "Đích cuối vẫn phản hồi tốt; mốc trung gian có thể hạn chế ICMP. Chưa có bằng chứng lỗi chuyển tiếp.")
        return Diagnosis("ok", "Các phép đo ICMP đang ổn định; chưa kiểm tra DNS, HTTP hoặc băng thông.")
    if router_bad:
        return Diagnosis("home_issue", "Nghi ngờ mạng LAN/router: suy giảm được quan sát cả ở router và đích cuối.")
    if hop_bad:
        return Diagnosis("isp_issue", "Nghi ngờ đường sau gateway: mốc trung gian và đích cuối cùng suy giảm; chưa xác minh chủ sở hữu hop.")
    return Diagnosis("internet_issue", "Đích ngoài phản hồi kém trong khi router ổn định; có thể do đường truyền hoặc đích hạn chế ICMP.")
