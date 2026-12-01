"""Định dạng dữ liệu tại tầng hiển thị, không đổi giá trị được lưu."""
import math


def fmt_ms(value, *, unit=True):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number) or number < 0:
        return "—"
    return f"{number:.1f}" + (" ms" if unit else "")


def device_status_label(status):
    return status.replace("Chưa xác minh trong phiên", "Chưa thấy trong phiên").replace(
        "Chưa xác minh", "Chưa thấy trong phiên")


def verdict_label(code):
    return {"ok": "Ổn định", "home_issue": "Nghi vấn LAN / router", "isp_issue": "Nghi vấn đường sau gateway",
            "internet_issue": "Nghi vấn đích ngoài", "dns_issue": "DNS lỗi", "dns_slow": "DNS chậm",
            "web_issue": "Không truy cập được Web", "unknown": "Chưa đủ dữ liệu"}.get(code, code)
