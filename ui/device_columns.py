"""Chỉ số cột dùng chung cho bảng thiết bị và delegate."""

from enum import IntEnum


class DeviceColumn(IntEnum):
    NAME = 0
    TYPE = 1
    STATUS = 2
    LAST_SEEN = 3
    TRUSTED = 4
    EXPAND = 5
