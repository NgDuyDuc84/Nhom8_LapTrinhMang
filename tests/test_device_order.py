"""Thứ tự thiết bị theo tin cậy và trạng thái, giữ tương tác khi đổi thứ tự."""
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt

from db import repository
from tests.test_ui_layout import layout_ui as layout_ui
from ui.device_columns import DeviceColumn as Col


@pytest.fixture
def ordered_ui(layout_ui):
    app, backend, ui = layout_ui
    devices = backend.list_devices()
    states = ["Chưa xác minh trong phiên", "Offline", "Online",
              "Chưa xác minh trong phiên", "Offline", "Online", "Online", "Online"]
    statuses = {d.mac: state for d, state in zip(devices, states)}
    for index in (3, 4, 5, 7):
        repository.set_trusted(devices[index].mac, True)
    backend.get_device_status = Mock(side_effect=lambda d: statuses[d.mac])
    ui.refresh_devices()
    return app, backend, ui, devices, statuses


def test_trusted_first_then_online_offline_and_unverified(ordered_ui):
    _, _, ui, devices, _ = ordered_ui
    expected = [devices[index].mac for index in (5, 7, 4, 3, 2, 6, 1, 0)]
    assert list(ui._device_rows) == expected[:6]
    assert [ui.device_table.item(row, Col.NAME).data(Qt.UserRole)
            for row in range(ui.device_table.rowCount())] == expected[:6]


def test_order_is_applied_before_pagination_and_filters(ordered_ui):
    _, _, ui, devices, _ = ordered_ui
    ui._device_page_size = 2
    ui.refresh_devices()
    assert list(ui._device_rows) == [devices[5].mac, devices[7].mac]
    ui.change_device_page(1)
    assert list(ui._device_rows) == [devices[4].mac, devices[3].mac]
    ui._stat_cards["online"].click()
    assert list(ui._device_rows) == [devices[5].mac, devices[7].mac]
    ui.change_device_page(1)
    assert list(ui._device_rows) == [devices[2].mac, devices[6].mac]


def test_trust_and_status_changes_reorder_existing_rows_with_details_and_selection(ordered_ui):
    app, backend, ui, devices, statuses = ordered_ui
    device = devices[2]
    ui._toggle_device_details(device.mac)
    details = ui._device_detail_widget
    table = ui.device_table
    item = table.item(ui._device_rows[device.mac], Col.NAME)
    button = table.cellWidget(ui._device_rows[device.mac], Col.EXPAND)
    table.setCurrentItem(item)
    repository.set_trusted(device.mac, True)
    ui.refresh_devices()
    app.processEvents()
    assert list(ui._device_rows)[0] == device.mac
    assert table.currentItem() is item
    assert table.cellWidget(0, Col.EXPAND) is button
    assert ui._device_detail_widget is details
    assert ui._detail_row() == 1
    assert table.columnSpan(1, 0) == len(Col)
    assert table.rowHeight(0) == table.verticalHeader().defaultSectionSize()
    assert all(table.columnSpan(row, 0) == 1 for row in range(table.rowCount()) if row != 1)

    statuses[device.mac] = "Offline"
    backend.devices_refreshed.emit()
    ui.refresh_devices()
    app.processEvents()
    assert list(ui._device_rows)[:3] == [devices[5].mac, devices[7].mac, device.mac]
    assert table.currentItem() is item
    assert ui._device_detail_widget is details
    assert ui._detail_row() == ui._device_rows[device.mac] + 1
    # Nút vẫn tác động đúng thiết bị sau khi đổi vị trí.
    button.click()
    assert ui._expanded_device_mac is None
    assert table.rowCount() == min(len(devices), ui._device_page_size)
    assert all(table.columnSpan(row, 0) == 1 for row in range(table.rowCount()))
