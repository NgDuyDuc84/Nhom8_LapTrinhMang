"""Bố cục Báo cáo và tương tác thời gian; dữ liệu kiểm thử chỉ ở SQLite cô lập."""
from datetime import timedelta

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QScrollArea

from db import repository
from models import Diagnosis, Hop, PingResult, now
from tests.test_ui_layout import layout_ui as layout_ui
from ui.report_preview import read_preview
from ui.theme import TOKENS


@pytest.fixture
def report_ui(layout_ui):
    app, backend, ui = layout_ui
    stamp = now() - timedelta(minutes=2)
    repository.add_ping(PingResult('router', 4.26, 0, stamp))
    repository.add_diagnosis(Diagnosis('ok', 'Các phép đo ICMP đang ổn định; chưa kiểm tra DNS, HTTP hoặc băng thông.', stamp))
    repository.add_route([Hop(i, None if i % 4 == 0 else f'192.0.2.{i}', None if i % 4 == 0 else float(i))
                          for i in range(1, 21)])
    data = read_preview(backend.get_alert_context()['network_id'], stamp-timedelta(minutes=1), now())
    ui.tabs.setCurrentWidget(ui.report_tab)
    ui._preview_timer.stop()
    ui.report_preview.set_data(data)
    ui.resize(1266, 870)
    ui.show()
    app.processEvents()
    return app, backend, ui, data


def test_reference_layout_only_traceroute_scrolls_and_headers_stay_fixed(report_ui):
    app, _, ui, _ = report_ui
    preview = ui.report_preview
    assert (ui.width(), ui.height()) == (1266, 870)
    assert ui.tabs.tabBar().height() == 48
    assert not ui.report_tab.findChildren(QScrollArea)
    assert ui.export_btn.text() == 'Xuất PDF' and not ui.export_btn.icon().isNull()
    assert ui.start_time.height() == ui.end_time.height() == ui.export_btn.height() == 36
    assert all(button.height() == 32 for button in ui.report_range_buttons.values())
    assert ui.report_toolbar.height() == 36
    assert preview.summary.verticalScrollBar().maximum() == 0
    assert preview.route.verticalScrollBar().maximum() > 0
    assert preview.route_card.mapTo(ui.report_tab, QPoint(0, preview.route_card.height())).y() <= ui.report_tab.height()
    assert preview.summary.rowHeight(0) == preview.route.rowHeight(0) == 40
    header_y = preview.route.horizontalHeader().y()
    preview.route.verticalScrollBar().setValue(preview.route.verticalScrollBar().maximum())
    app.processEvents()
    assert preview.route.horizontalHeader().y() == header_y
    assert preview.status_chip.text() == 'Ổn định'


def test_numeric_alignment_missing_hops_and_short_route_card(report_ui):
    app, _, ui, data = report_ui
    preview = ui.report_preview
    assert preview.summary.item(0, 1).text() == '4.3'
    assert preview.summary.item(0, 1).textAlignment() & Qt.AlignRight
    assert preview.summary.item(0, 3).text() == '1'
    assert preview.route.item(0, 0).textAlignment() & Qt.AlignRight
    assert preview.route.item(0, 2).textAlignment() & Qt.AlignRight
    assert preview.route.item(0, 3).text() == ''
    assert [preview.route.item(3, column).text() for column in (1, 2, 3)] == ['—', '—', 'Không phản hồi']
    # Rút gọn một dữ liệu route đã đọc: thẻ không chiếm toàn bộ chỗ trống.
    data['routes'][-1]['hops'] = data['routes'][-1]['hops'][:3]
    preview.set_data(data)
    app.processEvents()
    assert preview.route.verticalScrollBar().maximum() == 0
    assert preview.route_card.height() <= 40 + 36 + 3 * 40 + 9 + 2 * preview.route_card.frameWidth()


def test_narrow_report_wraps_toolbar_and_other_tabs_keep_their_header(report_ui):
    app, _, ui, _ = report_ui
    ui.resize(760, 640)
    app.processEvents()
    assert ui.width() == 760
    assert ui.report_toolbar.height() > 36
    for button in (ui.export_btn, *ui.report_range_buttons.values()):
        top_left = button.mapTo(ui.report_tab, QPoint(0, 0))
        assert top_left.x() >= 0 and top_left.x() + button.width() <= ui.report_tab.width()
    assert ui.report_preview.route_card.mapTo(ui.report_tab, QPoint(0, ui.report_preview.route_card.height())).y() <= ui.report_tab.height()
    ui.tabs.setCurrentWidget(ui.devices_tab)
    app.processEvents()
    assert ui.minimumWidth() == TOKENS['window_min_width']
    assert ui.tabs.tabBar().height() == TOKENS['header_height']
    assert ui.report_brand_icon.isHidden()
    assert ui.tabs.tabBar().styleSheet() == ''


@pytest.mark.parametrize('days', [1, 7, 31])
def test_quick_range_buttons_and_manual_dates_still_schedule_preview(report_ui, days):
    _, _, ui, _ = report_ui
    ui.report_range_buttons[days].click()
    assert ui.start_time.dateTime().secsTo(ui.end_time.dateTime()) == days * 24 * 3600
    previous = ui._preview_request
    ui.start_time.setDateTime(ui.start_time.dateTime().addSecs(10))
    assert ui._preview_request > previous
    ui._preview_timer.stop()


def test_empty_and_error_states_do_not_show_old_content(report_ui):
    _, _, ui, data = report_ui
    preview = ui.report_preview
    preview.set_data({'pings': {}, 'diagnoses': [], 'routes': []})
    assert not preview.empty.isHidden() and preview.content.isHidden()
    assert preview.status_chip.text() == 'Chưa đủ dữ liệu'
    preview.set_data({'error': 'Lỗi đọc dữ liệu'})
    assert preview.empty.text() == 'Lỗi đọc dữ liệu'
    preview.set_data(data)
    assert preview.empty.isHidden() and not preview.content.isHidden()
