import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import pytest
from dataclasses import replace
from unittest.mock import Mock
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QCheckBox, QPushButton, QDialog
from ui.device_columns import DeviceColumn as Col
from ui.device_details import detail_fields
from ui.theme import TOKENS, NOTE_ROLE
from PySide6.QtWidgets import QApplication
from backend import Backend
from core.interfaces import NetInterface
from db import database, repository
from models import Device
from ui.main_window import MainWindow


@pytest.fixture
def layout_ui():
    app = QApplication.instance() or QApplication([])
    backend = Backend()
    backend._emit_connection(NetInterface("Wi-Fi", "test", "192.168.1.9", "255.255.255.0",
                                          "192.168.1.1", "00:11:22:33:44:55", False, True, 7))
    for i in range(8):
        repository.upsert_device(Device(f"192.168.1.{20+i}", f"00:11:22:33:44:{i+96:02x}",
                                       name=f"Thiết bị {i+1}", vendor="Intel", online=True,
                                       hostname=f"desktop-{i+1}", device_type="computer"))
        repository.save_identity(Device(f"192.168.1.{20+i}", f"00:11:22:33:44:{i+96:02x}",
                                        hostname=f"desktop-{i+1}", device_type="computer"))
    repository.set_name_note("00:11:22:33:44:60", "Thiết bị 1", "Máy tính làm việc\nDành cho nhóm phát triển NetGuard.")
    ui = MainWindow(backend, warnings=["Đang bật VPN (WARP): kết quả ping/traceroute có thể sai. Hãy kiểm tra kết nối."])
    ui.on_network_refresh_changed({"running": False, "message": "Đã làm mới mạng: 8 thiết bị đã biết.", "errors": []})
    backend._scan_progress = {"network": "192.168.1.0/24", "total_hosts": 254,
                              "completed_hosts": 254, "batch_hosts": 254}
    ui.on_scan_progress_changed(backend.get_scan_progress())
    yield app, backend, ui
    ui._device_timer.stop()
    ui._diagnosis_timer.stop()
    ui.close()
    ui.deleteLater()
    backend.stop()
    app.processEvents()
    database.close()


def test_overview_belongs_only_to_devices_and_vpn_is_shared(layout_ui):
    app, _, ui = layout_ui
    ui.show()
    for index in range(4):
        ui.tabs.setCurrentIndex(index)
        app.processEvents()
        assert ui.network_overview.isVisible() == (index == 0)
    assert all(strip.isVisibleTo(strip.parentWidget()) for strip in ui._vpn_strips)
    ui._set_environment_warnings(["Một cảnh báo môi trường khác"])
    assert all(strip.isHidden() for strip in ui._vpn_strips)
    assert ui.environment_label.text() == "Một cảnh báo môi trường khác"


def test_capture_layout_when_requested(layout_ui):
    step = os.environ.get("NETGUARD_SCREENSHOT_STEP")
    if not step:
        pytest.skip("Set NETGUARD_SCREENSHOT_STEP to capture the running Qt window")
    app, _, ui = layout_ui
    output = Path(__file__).resolve().parents[1] / "screenshots" / "compact"
    output.mkdir(parents=True, exist_ok=True)
    ui.show()
    app.processEvents()
    if step == "4":
        assert (ui.width(), ui.height()) == (1024, 672)
        assert ui.grab().save(str(output / "step4_mac_dinh_1024x672.png"))
    for width, height in ((1280, 720), (1000, 640)):
        ui.resize(width, height)
        for index, name in enumerate(("thiet_bi", "canh_bao", "chan_doan", "bao_cao")):
            ui.tabs.setCurrentIndex(index)
            app.processEvents()
            assert (ui.width(), ui.height()) == (width, height)
            assert ui.grab().save(str(output / f"step{step}_{name}_{width}x{height}.png"))
            if step in ("3", "4") and index == 0:
                mac = next(iter(ui._device_rows))
                ui._toggle_device_details(mac)
                app.processEvents()
                assert ui.grab().save(str(output / f"step{step}_chi_tiet_{width}x{height}.png"))
                ui._toggle_device_details(mac)
            if step == "4" and index == 2:
                ui.chart_tabs.setCurrentIndex(1)
                app.processEvents()
                assert ui.grab().save(str(output / f"step4_mat_goi_{width}x{height}.png"))
                ui.chart_tabs.setCurrentIndex(0)


def test_small_window_keeps_footer_and_five_rows(layout_ui):
    app, _, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    app.processEvents()
    assert (ui.width(), ui.height()) == (1000, 640)
    table = ui.device_table
    assert table.rowHeight(0) >= 52
    ui.resize(1280, 720)
    app.processEvents()
    assert table.viewport().height() >= 5 * table.rowHeight(0)
    assert ui.device_footer.geometry().bottom() <= ui.devices_tab.height()
    assert ui.device_next.isVisible()
    assert ui.tabs.mapTo(ui, QPoint(0, 0)).y() == 0
    logo = ui.tabs.cornerWidget(Qt.TopLeftCorner)
    assert logo.geometry().center().y() == ui.tabs.tabBar().geometry().center().y()
    assert ui.tabs.tabBar().elideMode() == Qt.ElideNone


def test_expander_mouse_keyboard_and_copy_feedback(layout_ui):
    app, _, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    app.processEvents()
    table = ui.device_table
    macs = list(ui._device_rows)
    button = table.cellWidget(ui._device_rows[macs[0]], Col.EXPAND)
    QTest.mouseClick(button, Qt.LeftButton)
    assert ui._expanded_device_mac == macs[0]
    assert button.text() == "▾"
    assert table.rowCount() == len(macs) + 1
    assert table.columnSpan(ui._detail_row(), 0) == len(Col)
    app.processEvents()
    value, copy = ui._device_detail_widget._rows["Địa chỉ IP"]
    QTest.mouseClick(copy, Qt.LeftButton)
    assert QApplication.clipboard().text() == value.text()
    assert copy.text() == "Đã chép"
    ui.refresh_devices()
    assert copy.text() == "Đã chép"
    QTest.qWait(1600)
    assert copy.text() == "Sao chép"
    table.setCurrentCell(ui._device_rows[macs[1]], Col.NAME)
    QTest.keyClick(table, Qt.Key_Return)
    assert ui._expanded_device_mac == macs[1]
    assert table.rowCount() == len(macs) + 1
    QTest.keyClick(table, Qt.Key_Space)
    assert ui._expanded_device_mac is None
    assert table.rowCount() == len(macs)
    assert all(b.text() != "Hiện MAC / IP" for b in ui.findChildren(QCheckBox))
    assert not any("MAC" in table.horizontalHeaderItem(i).text() or "IP" in table.horizontalHeaderItem(i).text()
                   for i in range(table.columnCount()))


def test_details_refresh_preserves_identity_selection_scroll_and_updates_values(layout_ui):
    app, backend, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    app.processEvents()
    mac = list(ui._device_rows)[2]
    ui._toggle_device_details(mac)
    app.processEvents()
    details = ui._device_detail_widget
    item = ui.device_table.item(ui._device_rows[mac], Col.NAME)
    ui.device_table.setCurrentItem(item)
    ui.device_table.verticalScrollBar().setValue(40)
    position = ui.device_table.verticalScrollBar().value()
    device = ui._device_cache[mac]
    repository.upsert_device(replace(device, ip="192.168.1.200"))
    ui.refresh_devices()
    app.processEvents()
    assert ui._expanded_device_mac == mac
    assert ui._device_detail_widget is details
    assert ui.device_table.currentItem() is item
    assert ui.device_table.verticalScrollBar().value() == position
    assert dict(details._fields)["Địa chỉ IP"] == "192.168.1.200"
    assert ui._row_to_device(ui._detail_row()) is None
    assert len(ui._device_rows) == 8
    assert "/ 8 thiết bị" in ui.device_page_label.text()
    assert ui._stat_values["total"].text() == "8"
    trust = Mock(wraps=backend.set_trusted)
    backend.set_trusted = trust
    ui.device_table.selectAll()
    ui.toggle_selected_trust()
    assert trust.call_count == 8
    assert len({call.args[0] for call in trust.call_args_list}) == 8


def test_details_omit_unavailable_fields_and_values_have_contrast():
    fields = dict(detail_fields(Device("", "02:11:22:33:44:55", vendor="Unknown", first_seen=None, last_seen=None)))
    assert fields == {"Địa chỉ MAC (Physical address)": "02:11:22:33:44:55", "Ghi chú": "Chưa có ghi chú"}
    def luminance(color):
        rgb = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
        linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in rgb]
        return sum(v * w for v, w in zip(linear, (.2126, .7152, .0722)))
    assert (luminance(TOKENS["surface"]) + .05) / (luminance(TOKENS["value"]) + .05) >= 4.5


def test_expanded_device_survives_pagination_and_removal_of_other_rows(layout_ui):
    _, backend, ui = layout_ui
    macs = list(ui._device_rows)
    ui._toggle_device_details(macs[2])
    backend.list_devices = Mock(return_value=[ui._device_cache[mac] for mac in macs[1:]])
    ui.refresh_devices()
    assert ui._detail_row() == ui._device_rows[macs[2]] + 1
    ui._device_page_size = 3
    ui.refresh_devices()
    ui.change_device_page(1)
    assert ui._detail_row() == -1
    ui.change_device_page(-1)
    assert ui._expanded_device_mac == macs[2]
    assert ui._detail_row() == ui._device_rows[macs[2]] + 1


def test_detail_rows_do_not_change_csv_export_or_survive_collapse(layout_ui, monkeypatch, tmp_path):
    import csv
    _, backend, ui = layout_ui
    mac = next(iter(ui._device_rows))
    ui._toggle_device_details(mac)
    target = tmp_path / "devices.csv"
    monkeypatch.setattr("ui.main_window.QFileDialog.getSaveFileName", lambda *a: (str(target), "CSV"))
    ui.export_csv()
    with target.open(encoding="utf-8-sig", newline="") as exported:
        rows = list(csv.reader(exported))
    assert len(rows) == len(backend.list_devices()) + 1
    ui._toggle_device_details(mac)
    assert all(ui.device_table.columnSpan(row, 0) == 1 for row in range(ui.device_table.rowCount()))


def test_expansion_rebuilds_fields_without_losing_mac_or_footer(layout_ui):
    app, backend, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    app.processEvents()
    device = next(iter(ui._device_cache.values()))
    ui._toggle_device_details(device.mac)
    backend.list_devices = Mock(return_value=[replace(device, manufacturer="Hãng " + "tên rất dài " * 30,
                                                      hostname="desktop-updated")])
    ui.refresh_devices()
    app.processEvents()
    assert ui._detail_row() == ui._device_rows[device.mac] + 1
    assert dict(ui._device_detail_widget._fields)["Tên máy / dịch vụ"] == "desktop-updated"
    assert ui.device_footer.geometry().bottom() <= ui.devices_tab.height()


def test_long_detail_value_has_enough_height_to_wrap(layout_ui):
    app, backend, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    app.processEvents()
    device = next(iter(ui._device_cache.values()))
    backend.list_devices = Mock(return_value=[replace(device, manufacturer="Hãng " + "tên rất dài " * 30)])
    ui.refresh_devices()
    ui._toggle_device_details(device.mac)
    app.processEvents()
    value, _ = ui._device_detail_widget._rows["Nhà sản xuất"]
    assert value.height() >= value.heightForWidth(value.width())


def test_compact_default_size_and_device_actions_follow_tab_and_selection(layout_ui):
    app, _, ui = layout_ui
    assert (ui.width(), ui.height()) == (1024, 672)
    ui.show()
    app.processEvents()
    assert not ui.trust_action.isEnabled() and not ui.rename_action.isEnabled()
    ui.device_table.selectRow(0)
    assert ui.trust_action.isEnabled() and ui.rename_action.isEnabled()
    ui.device_table.selectAll()
    assert not ui.trust_action.isEnabled() and not ui.rename_action.isEnabled()
    for index in (1, 2, 3):
        ui.tabs.setCurrentIndex(index)
        app.processEvents()
        assert not ui.refresh_action.isVisible()
        assert not ui.trust_all_action.isVisible()
        assert not ui.rename_action.isVisible()
    assert not hasattr(ui, "report_action")


def test_details_have_only_two_copy_buttons_and_notes_use_existing_dialog(layout_ui, monkeypatch):
    from ui.main_window import DeviceDialog
    app, _, ui = layout_ui
    ui.resize(1280, 720)
    ui.show()
    app.processEvents()
    mac = next(iter(ui._device_rows))
    ui._toggle_device_details(mac)
    app.processEvents()
    table = ui.device_table
    assert [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())] == [
        "THIẾT BỊ", "LOẠI THIẾT BỊ", "TRẠNG THÁI", "THẤY GẦN NHẤT", "TIN CẬY", ""]
    details = ui._device_detail_widget
    assert len([b for b in details.findChildren(QPushButton) if b.text() == "Sao chép"]) == 2
    fields = dict(details._fields)
    assert "Loại thiết bị" not in fields and "Thấy gần nhất" not in fields
    assert list(fields)[-1] == "Ghi chú"
    assert table.item(ui._device_rows[mac], Col.NAME).data(NOTE_ROLE)
    assert "Có ghi chú" in table.item(ui._device_rows[mac], Col.NAME).toolTip()
    dialog = DeviceDialog(ui._device_cache[mac], ui)
    note = "Ghi chú đã sửa\nDòng thứ hai"
    dialog.note_edit.setPlainText(note)
    monkeypatch.setattr(dialog, "exec", lambda: QDialog.Accepted)
    monkeypatch.setattr("ui.main_window.DeviceDialog", Mock(return_value=dialog))
    next(b for b in details.findChildren(QPushButton) if b.text() == "Sửa ghi chú").click()
    ui.refresh_devices()
    assert repository.get_device(mac).note == note
    assert ui._device_detail_widget._rows["Ghi chú"][0].toPlainText() == note


def test_opening_scrolls_parent_into_view_and_long_notes_scroll_independently(layout_ui):
    app, backend, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    app.processEvents()
    device = list(ui._device_cache.values())[-1]
    backend.list_devices = Mock(return_value=[replace(d, note="Ghi chú dài\n" * 100)
                                               if d.mac == device.mac else d for d in ui._device_cache.values()])
    ui.refresh_devices()
    ui._toggle_device_details(device.mac)
    app.processEvents()
    table = ui.device_table
    row = ui._device_rows[device.mac]
    assert table.rowViewportPosition(row) >= 0
    assert table.rowViewportPosition(row) + table.rowHeight(row) <= table.viewport().height()
    note = ui._device_detail_widget._rows["Ghi chú"][0]
    assert note.height() <= 140
    assert note.verticalScrollBar().maximum() > 0
    assert table.horizontalScrollBar().maximum() == 0


def test_network_metadata_shares_connection_row_and_preserves_full_help(layout_ui):
    app, backend, ui = layout_ui
    backend._emit_connection(NetInterface("Wi-Fi", "test", "192.168.102.7", "255.255.255.0",
                                          "192.168.102.1", "00:11:22:33:44:55", False, True, 7))
    backend._scan_progress = {"network": "192.168.102.0/24", "total_hosts": 254,
                              "completed_hosts": 254, "batch_hosts": 128}
    backend.scan_progress_changed.emit(backend.get_scan_progress())
    backend.service_status_changed.emit({"service": "arp_listener", "running": True, "error": ""})
    ui.show()
    for width, height in ((1280, 720), (1000, 640), (1024, 672)):
        ui.resize(width, height)
        app.processEvents()
        labels = (ui.device_hint_label, ui.enable_alerts_link, ui.service_status_label)
        for label in labels:
            assert label.parentWidget() is ui.connection_summary
            assert abs(label.geometry().center().y() - ui.connection_label.geometry().center().y()) <= 1
            assert label.geometry().right() < ui.connection_summary.width()
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
        assert ui.connection_label.width() >= ui.connection_label.sizeHint().width()
        assert ui.device_footer.geometry().bottom() <= ui.devices_tab.height()
        if os.environ.get("NETGUARD_CAPTURE_INLINE_STATUS"):
            output = Path(__file__).resolve().parents[1] / "screenshots" / "inline_status"
            output.mkdir(parents=True, exist_ok=True)
            assert ui.grab().save(str(output / f"thiet_bi_{width}x{height}.png"))
    assert ui.scan_progress_label.isHidden()
    assert "192.168.102.0/24" in ui.scan_progress_label.toolTip()
    assert "chỉ địa chỉ đã quét mới được tính vắng mặt" in ui.scan_progress_label.toolTip()
    assert "Chi tiết / Sửa tên" in ui.device_hint_label.toolTip()
    assert ui.enable_alerts_link.text() == "Bật cảnh báo"
    assert "Công cụ → Hoàn tất thiết lập" in ui.baseline_label.toolTip()
    assert ui.service_status_label.text() == "ARP: hoạt động"
    assert not ui.statusBar().currentMessage()
    assert ui.statusBar().isHidden()
    for index in (1, 2, 3):
        ui.tabs.setCurrentIndex(index)
        app.processEvents()
        assert not ui.connection_summary.isVisible()


def test_service_status_keeps_errors_visible_without_overwriting_messages(layout_ui):
    app, _, ui = layout_ui
    ui.show()
    app.processEvents()
    ui.statusBar().showMessage("Cảnh báo cần xử lý", 10000)
    ui.on_service_status({"service": "arp_listener", "running": True, "error": ""})
    assert ui.statusBar().currentMessage() == "Cảnh báo cần xử lý"
    ui.on_service_status({"service": "scan", "running": False, "error": "capture failed"})
    assert ui.service_status_label.text() == "Giám sát: có lỗi"
    assert "capture failed" in ui.service_status_label.toolTip()
    assert "capture failed" in ui.statusBar().currentMessage()
    assert ui.statusBar().isVisible()
    ui.on_service_status({"service": "scan", "running": True, "error": ""})
    assert ui.service_status_label.text() == "ARP: hoạt động"
    ui.statusBar().clearMessage()
    assert ui.statusBar().isHidden()


def test_device_detail_sections_have_equal_height_and_spacing(layout_ui):
    app, backend, ui = layout_ui
    device = Device("192.168.102.1", "28:77:77:db:b5:6c", vendor="ZTE", name="Router / gateway", device_type="router")
    backend.list_devices = Mock(return_value=[device])
    ui.refresh_devices()
    ui.show()
    for width, height in ((1280, 720), (1000, 640)):
        ui.resize(width, height)
        ui._toggle_device_details(device.mac)
        app.processEvents()
        details = ui._device_detail_widget
        rows = list(details._row_widgets.values())
        assert len({row.height() for row in rows}) == 1
        assert all(rows[index].geometry().bottom() + 1 == rows[index+1].geometry().top()
                   for index in range(len(rows)-1))
        buttons = [row.findChild(QPushButton) for row in rows if row.findChild(QPushButton)]
        assert len({button.width() for button in buttons}) == 1
        centers = [button.geometry().center().y() for button in buttons]
        assert max(centers) - min(centers) <= 1
        assert details._rows["Ghi chú"][0].height() <= rows[-1].height()
        if os.environ.get("NETGUARD_CAPTURE_EVEN_DETAILS"):
            output = Path(__file__).resolve().parents[1] / "screenshots" / "even_details"
            output.mkdir(parents=True, exist_ok=True)
            assert ui.grab().save(str(output / f"thiet_bi_{width}x{height}.png"))
            assert details.grab().save(str(output / f"chi_tiet_{width}.png"))
        ui._toggle_device_details(device.mac)
    backend.list_devices = Mock(return_value=[replace(device, note="Ghi chú nhiều dòng\n" * 100)])
    ui.refresh_devices()
    ui._toggle_device_details(device.mac)
    app.processEvents()
    details = ui._device_detail_widget
    assert len({row.height() for row in details._row_widgets.values()}) == 1
    assert details._rows["Ghi chú"][0].verticalScrollBar().maximum() > 0
