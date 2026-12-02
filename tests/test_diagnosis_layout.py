"""Thẻ, phạm vi RTT, trục riêng, tooltip và chi tiết; không dùng mạng thật."""
import math
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QPlainTextEdit

from core.network_checks import QuickCheckStep
from models import Diagnosis, PingResult, now
from tests.test_ui_layout import layout_ui as layout_ui
from ui.network_plot import history_series, history_window


@pytest.fixture
def measured_ui(layout_ui, monkeypatch):
    app, backend, ui = layout_ui
    stamp = now()
    monkeypatch.setattr("ui.main_window.now", lambda: stamp)
    history = {
        target: [PingResult(target, value + math.sin(i) * .5, 0,
                            ts=stamp - timedelta(seconds=120-i*2), address=address)
                 for i in range(60)]
        for target, value, address in (("router", 2, "192.168.1.1"),
                                       ("isp", 3, "10.1.0.1"), ("external", 60, "1.1.1.1"))
    }
    backend.get_ping_history = Mock(side_effect=lambda target, minutes: history[target])
    ui._measurements = {
        "results": {target: samples[-1] for target, samples in history.items()},
        "addresses": {target: samples[-1].address for target, samples in history.items()},
        "checks": [QuickCheckStep("DNS", "ok", "Phân giải tên miền thành công", 12.5, "www.example.com", stamp),
                   QuickCheckStep("Web/HTTPS", "error", "SSL: CERTIFICATE_VERIFY_FAILED", 151.2,
                                  "https://www.example.com", stamp)],
    }
    ui._latest_diagnosis = Diagnosis("web_issue", "DNS vẫn hoạt động, nhưng kết nối HTTPS bị lỗi xác minh chứng chỉ SSL.", stamp)
    ui.refresh_diagnosis()
    ui.tabs.setCurrentIndex(2)
    return app, backend, ui, history, stamp


def test_cards_use_snapshot_and_keep_full_error_details(measured_ui, monkeypatch):
    _, _, ui, history, _ = measured_ui
    assert ui.quick_timeout.value() == 800
    assert list(ui.measurement_cards) == ["router", "isp", "external", "dns", "web"]
    assert ui.measurement_cards["router"].address_label.text() == history["router"][-1].address
    assert "30 mẫu" in ui.measurement_cards["router"].detail_label.text()
    assert ui.measurement_cards["dns"].rtt_label.text() == "12.5 ms"
    assert ui.measurement_cards["web"].status_label.text() == "Lỗi SSL"
    assert ui.measurement_cards["web"].property("tone") == "danger"
    captured = []
    monkeypatch.setattr(QDialog, "exec", lambda dialog: captured.append(dialog.findChild(QPlainTextEdit).toPlainText()))
    ui.diagnosis_details_button.click()
    assert "CERTIFICATE_VERIFY_FAILED" in captured[0]
    assert "www.example.com" in captured[0]


def test_two_plots_scale_independently_and_hover_real_values(measured_ui):
    app, _, ui, history, _ = measured_ui
    ui.resize(1100, 800)
    ui.show()
    app.processEvents()
    assert ui.history_range.currentData() is None
    assert ui.diagnosis_plot._minutes == 2
    assert ui.internet_plot._minutes == 2
    local_range = ui.diagnosis_plot.getViewBox().viewRange()[1]
    internet_range = ui.internet_plot.getViewBox().viewRange()[1]
    assert local_range[1] < 10 and internet_range[0] > 50
    assert ui._curves["isp"].opts["pen"].style() == Qt.DashLine
    assert ui._curves["router"].opts["pen"].color().name() == "#1d5fd6"
    assert ui._curves["external"].opts["pen"].color().name() == "#15753f"
    assert "TB 2.0" in ui.plot_summaries["router"].text()
    assert "cao nhất 2.5" in ui.plot_summaries["router"].text()
    point = ui.diagnosis_plot.getViewBox().mapViewToScene(QPointF(-2/60, history["router"][-1].rtt_ms))
    QTest.mouseMove(ui.diagnosis_plot.viewport(), ui.diagnosis_plot.mapFromScene(point))
    app.processEvents()
    assert "Router:" in ui.plot_hover_label.text()
    assert "Hop sau gateway:" in ui.plot_hover_label.text()
    assert history["router"][-1].ts.strftime("%H:%M:%S") in ui.plot_hover_label.text()
    assert ui.diagnosis_plot.height() >= 170 and ui.internet_plot.height() >= 170


def test_manual_ranges_filter_data_and_update_statistics(measured_ui):
    _, _, ui, history, stamp = measured_ui
    history["external"].insert(0, PingResult("external", 1000, 0, ts=stamp-timedelta(minutes=4)))
    ui.history_range.setCurrentIndex(ui.history_range.findData(1))
    assert ui.internet_plot.getViewBox().viewRange()[0] == [-1, 0]
    assert "1000" not in ui.plot_summaries["external"].text()
    ui.history_range.setCurrentIndex(ui.history_range.findData(5))
    assert ui.internet_plot.getViewBox().viewRange()[0] == [-5, 0]
    assert "cao nhất 1000.0" in ui.plot_summaries["external"].text()
    ui.history_range.setCurrentIndex(ui.history_range.findData(30))
    assert ui.internet_plot.getViewBox().viewRange()[0] == [-30, 0]


def test_empty_history_and_invalid_values_are_safe(measured_ui):
    _, _, ui, history, stamp = measured_ui
    for target in history:
        history[target] = [PingResult(target, value, 0, ts=stamp-timedelta(seconds=index))
                           for index, value in enumerate((None, float('nan'), float('inf'), -2))]
    ui.refresh_diagnosis()
    for plot in (ui.diagnosis_plot, ui.internet_plot):
        assert not plot.empty_label.isHidden()
        assert plot.getViewBox().viewRange()[1] == [0, 100]
    for target in history:
        history[target] = []
    ui.refresh_diagnosis()
    assert ui.diagnosis_plot._minutes == 1
    assert ui.internet_plot.hover_text_at(-.5) == "Chưa có dữ liệu tại vị trí này."


def test_fit_window_has_one_minute_floor_and_thirty_minute_cap():
    stamp = now()
    assert history_window({}, None, stamp) == 1
    assert history_window({'router': [PingResult('router', 2, 0, stamp-timedelta(seconds=25))]}, None, stamp) == 1
    history = {'router': [PingResult('router', 2, 0, stamp-timedelta(minutes=30)),
                          PingResult('router', 2, 0, stamp-timedelta(minutes=40))]}
    assert history_window(history, None, stamp) == 30


def test_missing_samples_session_and_address_changes_break_lines():
    stamp = now()
    samples = [PingResult('router', 2, 0, stamp-timedelta(seconds=40), address='a', session_id='s1'),
               PingResult('router', None, 100, stamp-timedelta(seconds=38), address='a', session_id='s1', status='timeout'),
               PingResult('router', 3, 0, stamp-timedelta(seconds=36), address='a', session_id='s1'),
               PingResult('router', 4, 0, stamp-timedelta(seconds=20), address='a', session_id='s1'),
               PingResult('router', 5, 0, stamp-timedelta(seconds=18), address='a', session_id='s2'),
               PingResult('router', 6, 0, stamp-timedelta(seconds=16), address='b', session_id='s2')]
    x, y, loss = history_series(samples, stamp, 1)
    assert len(x) == 9 and sum(math.isnan(v) for v in y) == 4
    assert loss[1] == 100


def test_capture_diagnosis_when_requested(measured_ui):
    if not os.environ.get('NETGUARD_DIAGNOSIS_CAPTURE'):
        pytest.skip('Set NETGUARD_DIAGNOSIS_CAPTURE=1 to render diagnosis previews')
    app, _, ui, _, _ = measured_ui
    output = Path(__file__).resolve().parents[1] / 'output' / 'diagnosis-ui'
    output.mkdir(parents=True, exist_ok=True)
    ui.show()
    for width, height in ((1100, 800), (1000, 640)):
        ui.resize(width, height)
        app.processEvents()
        assert not ui.rtt_scroll.horizontalScrollBar().isVisible()
        assert ui.grab().save(str(output / f'diagnosis_{width}x{height}.png'))
        ui.expand_charts_button.setChecked(True)
        app.processEvents()
        assert ui.internet_plot.mapTo(ui.rtt_scroll.viewport(), QPoint(0, ui.internet_plot.height())).y() <= ui.rtt_scroll.viewport().height()
        assert ui.grab().save(str(output / f'diagnosis_expanded_{width}x{height}.png'))
        ui.expand_charts_button.setChecked(False)
