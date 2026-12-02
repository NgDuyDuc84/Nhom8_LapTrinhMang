"""Kiểm tra UI đợt 3: trạng thái, điều hướng, lọc và các trang công cụ."""
import os
from pathlib import Path

import pytest
from unittest.mock import Mock
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
import time
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton, QTableWidget

from tests.test_ui_layout import layout_ui as layout_ui
from ui.device_columns import DeviceColumn as Col
from ui.formatting import fmt_ms
from models import Hop, Diagnosis, Alert, PingResult, now
from db import repository
from datetime import timedelta
from ui.report_preview import read_preview, read_ping_range
from ui.alert_widgets import alert_presentation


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
    if int(step) >= 5:
        stamp = now() - timedelta(minutes=2)
        repository.add_alert(Alert("warning", "scan: Đã hủy quét do phiên kết nối thay đổi", kind="service:scan"))
        repository.add_alert(Alert("warning", "Thiết bị chưa tin cậy vừa xuất hiện", kind="stranger"))
        repository.add_alert(Alert("danger", "MAC gateway đã đổi; cần kiểm tra router", kind="gateway_mac_change"))
        repository.add_ping(PingResult("router", 4.26, 0, stamp))
        repository.add_ping(PingResult("external", 21.84, 0, stamp))
        repository.add_diagnosis(Diagnosis("ok", "Các mốc đang có phản hồi.", stamp))
        repository.add_route([Hop(1, "192.168.1.1", 4.26), Hop(2), Hop(3, "1.1.1.1", 28.68, True)])
        ui.refresh_alerts()
        ui.report_preview.set_data(read_preview(backend.get_alert_context()["network_id"], stamp-timedelta(hours=1), now()))
    ui.show()
    for width, height in ((1280, 720), (1000, 640)):
        ui.resize(width, height)
        for index, name in enumerate(("thiet_bi", "canh_bao", "chan_doan", "bao_cao")):
            ui.tabs.setCurrentIndex(index)
            app.processEvents()
            if index == 3 and int(step) >= 5:
                QTest.qWait(250)
                app.processEvents()
            assert ui.size().width() == width and ui.size().height() == height
            assert ui.grab().save(str(folder / f"step{step}_dot3_{name}_{width}x{height}.png"))
            if int(step) >= 3 and index == 0:
                ui._toggle_device_details(next(iter(ui._device_rows)))
                app.processEvents()
                assert ui.grab().save(str(folder / f"step{step}_dot3_chi_tiet_{width}x{height}.png"))
                ui._toggle_device_details(next(iter(ui._device_rows)))

            if step == "6" and index == 2:
                ui.on_traceroute_finished([Hop(1, "192.168.1.1", 4.26), Hop(2), Hop(3, "1.1.1.1", 28.68, True)])
                ui.chart_tabs.setCurrentIndex(2)
                app.processEvents()
                assert ui.grab().save(str(folder / f"step6_dot3_traceroute_{width}x{height}.png"))
                ui.on_wifi_finished("Đã quét AP; RSSI là ước lượng.\nNetGuard LAN - 2.4GHz - kênh 6 - -65 dBm (ước lượng)\nGợi ý 2.4 GHz: 11. Ước lượng theo tín hiệu AP.")
                ui.chart_tabs.setCurrentIndex(3)
                app.processEvents()
                assert ui.grab().save(str(folder / f"step6_dot3_wifi_{width}x{height}.png"))
                ui.chart_tabs.setCurrentIndex(0)

    if step == "6":
        ui.tabs.setCurrentIndex(0)
        backend._scan_progress = {"network": "192.168.1.0/24", "total_hosts": 254,
                                  "completed_hosts": 128, "batch_hosts": 128, "sweep_complete": False}
        ui._initial_scan_complete = False
        ui.on_scan_progress_changed(backend.get_scan_progress())
        app.processEvents()
        assert ui.grab().save(str(folder / "step6_dot3_dang_quet_1000x640.png"))


def test_tools_are_rehomed_without_automatic_navigation(layout_ui, monkeypatch):
    app, backend, ui = layout_ui
    assert not any(button.text() == "Công cụ" for button in ui.findChildren(QPushButton))
    assert ui.settings_button.accessibleName() == "Cài đặt và dữ liệu"
    actions = [action.text() for action in ui.settings_button.menu().actions() if action.text()]
    assert actions == ["Cài đặt…", "CHẾ ĐỘ MÔ PHỎNG…", "Sao lưu CSDL mạng hiện tại…", "Xem hồ sơ mạng / lịch sử cũ…"]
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


def test_alert_badges_are_display_only_and_checkboxes_select_existing_item(layout_ui):
    app, backend, ui = layout_ui
    alert = Alert("warning", "scan: Đã hủy quét do phiên kết nối thay đổi", kind="service:scan")
    repository.add_alert(alert)
    repository.add_alert(Alert("danger", "MAC gateway đã đổi", kind="gateway_mac_change"))
    ui.refresh_alerts()
    assert ui.alert_list.count() == 2
    rows = [ui.alert_list.itemWidget(ui.alert_list.item(i)) for i in range(2)]
    assert any("Thông tin" in ui.alert_list.item(i).text() for i in range(2))
    assert all("scan:" not in ui.alert_list.item(i).text() for i in range(2))
    assert alert_presentation(alert)[:2] == ("Thông tin", "info")
    assert repository.list_alerts()[1].level == "warning"
    rows[0].checkbox.click()
    assert ui.alert_list.currentItem() is ui.alert_list.item(0)
    assert ui.acknowledge_alert_button.isEnabled()
    ui.acknowledge_selected_alert()
    assert repository.list_alerts()[0].acknowledged


def test_report_preview_reads_selected_range_and_quick_dates(layout_ui):
    app, backend, ui = layout_ui
    stamp = now() - timedelta(minutes=2)
    repository.add_ping(PingResult("router", 4.26, 0, stamp))
    repository.add_ping(PingResult("router", None, 100, stamp + timedelta(seconds=1)))
    repository.add_ping(PingResult("router", 999, 0, stamp - timedelta(days=2)))
    repository.add_diagnosis(Diagnosis("ok", "Mạng ổn định", stamp))
    repository.add_route([Hop(1, "192.168.1.1", 4.26)])
    data = read_preview(backend.get_alert_context()["network_id"], stamp - timedelta(minutes=1), now())
    ui.report_preview.set_data(data)
    assert ui.report_preview.summary.item(0, 1).text() == "4.3"
    assert ui.report_preview.summary.item(0, 2).text() == "50.0%"
    assert ui.report_preview.status_chip.text() == "Ổn định"
    assert ui.report_preview.diagnosis.text() == "Mạng ổn định"
    assert ui.report_preview.route.item(0, 2).text() == "4.3"
    ui._set_report_days(31)
    assert ui.start_time.dateTime().secsTo(ui.end_time.dateTime()) == 31 * 24 * 3600
    assert ui.cancel_export_btn.isHidden()
    with pytest.raises(ValueError):
        read_preview("legacy", stamp - timedelta(days=32), now())


def test_shared_margins_left_headers_and_small_window_capacity(layout_ui):
    app, backend, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    for index in range(4):
        ui.tabs.setCurrentIndex(index)
        app.processEvents()
        page = ui.tabs.widget(index)
        margins = page.layout().contentsMargins()
        expected_margins = {2: (12, 12, 8), 3: (16, 16, 12)}.get(index, (24, 24, 16))
        assert (margins.left(), margins.right(), margins.top()) == expected_margins
        assert ui.size().width() == 1000 and ui.size().height() == 640
        assert ui.settings_button.mapTo(ui, QPoint(0, 0)).y() < 64
        for table in page.findChildren(QTableWidget):
            assert table.horizontalHeader().defaultAlignment() & Qt.AlignLeft
        if index == 0:
            # Cho phép phần viền 1 px của Qt khác nhau khi nạp font Windows.
            table = ui.device_table
            assert table.viewport().height() + 2 * table.frameWidth() >= 5 * table.rowHeight(0)
            assert ui.device_footer.geometry().bottom() <= page.height()
        if index == 2:
            assert ui.diagnosis_plot.height() >= 170
            assert ui.diagnosis_plot.mapTo(page, QPoint(0, ui.diagnosis_plot.height())).y() <= page.height()


def test_report_worker_updates_only_current_request(layout_ui):
    app, backend, ui = layout_ui
    repository.add_ping(PingResult("router", 7.26, 0, now() - timedelta(seconds=5)))
    ui.tabs.setCurrentIndex(3)
    ui._preview_timer.stop()
    ui._load_report_preview()
    deadline = time.monotonic() + 3
    while (ui.report_preview.summary.item(0, 1) is None
           or ui.report_preview.summary.item(0, 1).text() != "7.3") and time.monotonic() < deadline:
        QTest.qWait(10)
    assert ui.report_preview.summary.item(0, 1).text() == "7.3"
    previous = ui._preview_request
    ui._preview_request += 1
    ui._on_report_preview(previous, {"error": "Kết quả cũ"})
    assert ui.report_preview.empty.text() != "Kết quả cũ"
    assert ui.tabs.currentIndex() == 3


def test_preview_splits_read_ranges_instead_of_truncating_samples(monkeypatch):
    begin = now() - timedelta(seconds=20001)
    samples = [PingResult("router", 2, 0, begin + timedelta(seconds=index)) for index in range(20001)]
    def read(target, start, end, limit):
        return [sample for sample in samples if start <= sample.ts <= end][-limit:]
    monkeypatch.setattr(repository, "get_pings", read)
    rows = read_ping_range("router", begin, begin + timedelta(seconds=20001))
    assert len(rows) == 20001
    assert len({row.ts for row in rows}) == 20001
