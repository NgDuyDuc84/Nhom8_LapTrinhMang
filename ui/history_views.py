"""Đọc dữ liệu đã lưu cho các view UI bằng các hàm repository sẵn có."""
from datetime import timedelta
from core.network_context import network_scope
from db import repository
from models import now


def read_route_history(network):
    if not network:
        return []
    with network_scope(network):
        return repository.get_routes(now() - timedelta(days=31), now())
