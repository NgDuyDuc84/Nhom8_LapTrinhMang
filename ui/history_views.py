"""Đọc dữ liệu đã lưu cho các view UI bằng các hàm repository sẵn có."""
from datetime import timedelta
from core.network_context import network_scope
from db import repository
from models import now


def read_route_history(network):
    if not network:
        return []
    with network_scope(network):
        return read_route_range(now() - timedelta(days=31), now())[-100:]


def read_route_range(start, end):
    records = repository.get_routes(start, end)
    if len(records) < 100:
        return records
    if end - start <= timedelta(microseconds=1):
        raise ValueError("Có quá nhiều lần đo trùng thời điểm để xem qua API hiện tại.")
    middle = start + (end - start) / 2
    return read_route_range(start, middle) + read_route_range(middle + timedelta(microseconds=1), end)
