"""Kiểm tra UI đợt 3: trạng thái, điều hướng, lọc và các trang công cụ."""
import os
from pathlib import Path

import pytest
from unittest.mock import Mock
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton

from tests.test_ui_layout import layout_ui as layout_ui
from ui.device_columns import DeviceColumn as Col
from ui.formatting import fmt_ms
from models import Hop, Diagnosis


def test_ms_display_format():
    assert fmt_ms(4.26) == "4.3 ms"
    assert fmt_ms(None) == "—"
    assert fmt_ms(float("nan")) == "—"
    assert fmt_ms(12.64, unit=False) == "12.6"


def test_initial_scan_has_no_false_zero_and_completion_hides_chip(layout_ui):
    app, backend, ui = layout_ui
    backend._scan_progress = {}
    ui._initial_scan_complete = False
    ui.on_scan_progress_changed({})
    ui.refresh_devices()
    assert ui._stat_values["online"].text() == "…"
    assert ui._stat_values["pending"].text() == "…"
    assert "Đang quét" in ui.scan_progress_label.text()
    backend._scan_progress = {"network": "192.168.1.0/24", "total_hosts": 254,
                              "completed_hosts": 128, "batch_hosts": 128, "sweep_complete": False}
    ui.on_scan_progress_changed(backend.get_scan_progress())
    assert "128/254" in ui.scan_progress_label.text()
    assert not ui.scan_progress_label.isHidden()
    assert ui.device_table.item(0, Col.STATUS).text() == "Chưa thấy trong phiên"
    backend._scan_progress.update(completed_hosts=254, sweep_complete=True)
    ui.on_scan_progress_changed(backend.get_scan_progress())
    assert ui.scan_progress_label.isHidden()
    assert ui._stat_values["online"].text() == "0"
    assert ui._stat_values["pending"].text() == "8"


def test_round3_capture(layout_ui):
    step = os.environ.get("NETGUARD_ROUND3_STEP")
    if not step:
        pytest.skip("Set NETGUARD_ROUND3_STEP for stage screenshots")
    app, backend, ui = layout_ui
    folder = Path(__file__).resolve().parents[1] / "screenshots"
    ui.show()
    for width, height in ((1280, 720), (1000, 640)):
        ui.resize(width, height)
        for index, name in enumerate(("thiet_bi", "canh_bao", "chan_doan", "bao_cao")):
            ui.tabs.setCurrentIndex(index)
            app.processEvents()
            assert ui.size().width() == width and ui.size().height() == height
            assert ui.grab().save(str(folder / f"step{step}_dot3_{name}_{width}x{height}.png"))
            if int(step) >= 3 and index == 0:
                ui._toggle_device_details(next(iter(ui._device_rows)))
                app.processEvents()
                assert ui.grab().save(str(folder / f"step{step}_dot3_chi_tiet_{width}x{height}.png"))
                ui._toggle_device_details(next(iter(ui._device_rows)))


def test_tools_are_rehomed_without_automatic_navigation(layout_ui, monkeypatch):
    app, backend, ui = layout_ui
    assert not any(button.text() == "Công cụ" for button in ui.findChildren(QPushButton))
    assert ui.settings_button.accessibleName() == "Cài đặt và dữ liệu"
    actions = [action.text() for action in ui.settings_button.menu().actions() if action.text()]
    assert actions == ["Cài đặt…", "Sao lưu CSDL mạng hiện tại…", "Xem hồ sơ mạng / lịch sử cũ…"]
    assert ui.settings_button.menu().findChild(QPushButton, "restoreMenuAction")
    backend.run_traceroute = Mock()
    backend.run_wifi_scan = Mock()
    ui.tabs.setCurrentIndex(0)
    ui.trace_route()
    assert ui.tabs.currentIndex() == 0
    ui.show_wifi()
    assert ui.tabs.currentIndex() == 0
    ui.device_table.selectRow(0)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.Rejected)
    ui.show_presence()
    assert ui.tabs.currentIndex() == 0
    backend.set_trusted = Mock()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
    ui.trust_all_devices()
    backend.set_trusted.assert_not_called()
    ui._toggle_device_details(next(iter(ui._device_rows)))
    assert ui._device_detail_widget.presence_strip.states == [None] * 24
    assert ui._device_detail_widget.gateway_area.isHidden()


def test_device_filters_search_before_pagination_without_changing_totals(layout_ui):
    app, backend, ui = layout_ui
    devices = backend.list_devices()
    backend.get_device_status = Mock(side_effect=lambda d: "Online" if d.mac in (devices[0].mac, devices[1].mac)
                                     else "Chưa xác minh trong phiên" if d.mac == devices[2].mac else "Offline")
    ui.refresh_devices()
    ui._stat_cards["online"].click()
    assert len(ui._device_rows) == 2
    assert ui._stat_values["total"].text() == "8"
    ui._device_page_size = 1
    ui.refresh_devices()
    assert len(ui._device_rows) == 1
    ui.change_device_page(1)
    assert list(ui._device_rows) == [devices[1].mac]
    ui.device_search.setText("desktop-3")
    assert not ui._device_rows
    ui._stat_cards["pending"].click()
    assert list(ui._device_rows) == [devices[2].mac]
    assert "Tổng 8" in ui.device_page_label.text()
    ui._toggle_device_details(devices[2].mac)
    ui.resize(1280, 720)
    ui.show()
    app.processEvents()
    assert ui._device_detail_widget.height() <= 260
    assert len({row.x() for row in ui._device_detail_widget._row_widgets.values()}) == 2


def test_diagnostic_tools_render_in_place_and_preserve_report_content(layout_ui):
    app, backend, ui = layout_ui
    before = ui.report_text.toPlainText()
    ui.tabs.setCurrentIndex(0)
    backend.run_traceroute = Mock()
    ui.trace_panel.target.setText("1.0.0.1")
    ui.trace_route()
    backend.run_traceroute.assert_called_once_with("1.0.0.1")
    assert not ui.trace_panel.run_button.isEnabled()
    backend.traceroute_done.emit([Hop(1, "192.168.1.1", 4.26), Hop(2), Hop(3, "1.0.0.1", 42.678, True)])
    assert ui.trace_panel.table.item(0, 2).text() == "4.3"
    assert ui.trace_panel.table.item(1, 1).text() == "—"
    assert ui.trace_panel.table.item(1, 3).text() == "Không phản hồi"
    assert ui.trace_panel.table.item(2, 3).text() == "Độ trễ tăng"
    assert ui.trace_panel.run_button.isEnabled()
    backend.run_wifi_scan = Mock()
    ui.show_wifi()
    assert not ui.wifi_panel.run_button.isEnabled()
    backend.utility_finished.emit("Đã quét AP\nSSID - nội bộ - 2.4GHz - kênh 6 - -65 dBm (ước lượng)\nGợi ý 2.4 GHz: 11. Ước lượng theo AP.")
    assert ui.wifi_panel.table.item(0, 0).text() == "SSID - nội bộ"
    assert ui.wifi_panel.table.item(0, 2).text() == "6"
    assert ui.wifi_panel.recommendation.text() == "Gợi ý 2.4 GHz: 11"
    assert ui.wifi_panel.run_button.isEnabled()
    assert ui.tabs.currentIndex() == 0
    assert ui.report_text.toPlainText() == before
    backend._emit_diagnosis(Diagnosis("ok", "Mạng ổn định"))
    ui.refresh_diagnosis()
    assert ui.verdict_label.text() == "Ổn định"
