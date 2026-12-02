"""Kiểm tra vùng nhìn và số liệu biểu đồ, không thực hiện I/O mạng."""
import json
import math
import os
from datetime import timedelta
from pathlib import Path
import time
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from models import PingResult, now
from tests.test_ui_layout import layout_ui as layout_ui
from ui.network_plot import HistoryPlot, nice_rtt_upper, rtt_bounds


@pytest.mark.parametrize("values, upper", [
    ([], 100), ([None, float("nan"), float("inf"), -2], 100), ([0], 10),
    ([8], 10), ([9], 20), ([30], 50), ([80], 100), ([100], 200), ([1000], 2000),
])
def test_rtt_uses_finite_positive_samples_and_nice_steps(values, upper):
    assert nice_rtt_upper(values) == upper


def test_diagnosis_fits_small_window_and_ranges_ignore_mouse(layout_ui):
    app, _, ui = layout_ui
    ui.resize(1000, 640)
    ui.tabs.setCurrentIndex(2)
    ui.show()
    app.processEvents()
    plot = ui.diagnosis_plot
    assert ui.rtt_scroll.widgetResizable()
    assert plot.height() >= 170 and ui.internet_plot.height() >= 170
    assert plot.getViewBox().viewRange() == [[-1, 0], [0, 100]]
    assert plot.getViewBox().state["autoRange"] == [False, False]
    assert plot.getViewBox().state["mouseEnabled"] == [False, False]
    assert not plot.getViewBox().state["enableMenu"]
    assert all(not plot.getAxis(axis).autoSIPrefix for axis in ("left", "bottom"))
    assert plot.getAxis("left").labelText == "RTT (ms)"
    assert plot.getAxis("bottom").labelText == "Thời gian (phút so với hiện tại)"
    axis = plot.getAxis("left")
    assert axis.tickStrings([-1e-12, 1.2345, 1000], 1, .01) == ["0", "1.2", "1000"]
    widths = [card.width() for card in ui.measurement_cards.values()]
    assert max(widths) - min(widths) <= 1
    assert all(card.height() == 100 for card in ui.measurement_cards.values())
    ui.expand_charts_button.click()
    app.processEvents()
    assert ui.measurement_cards_panel.isHidden()
    assert ui.internet_plot.mapTo(ui.rtt_scroll.viewport(), QPoint(0, ui.internet_plot.height())).y() <= ui.rtt_scroll.viewport().height()


def test_updates_reuse_curves_and_only_change_y_when_step_changes(layout_ui, monkeypatch):
    app, backend, ui = layout_ui
    stamp = now()
    history = [PingResult("router", value, 0, ts=stamp - timedelta(seconds=10-index*2))
               for index, value in enumerate((5, None, float("nan"), -3, 8))]
    backend.get_ping_history = Mock(side_effect=lambda target, minutes: history if target == "router" else [])
    curve = ui._curves["router"]
    legend = ui.diagnosis_plot.getPlotItem().legend
    ui.refresh_diagnosis()
    assert ui.diagnosis_plot.getViewBox().viewRange() == [[-1, 0], list(rtt_bounds([5, 8]))]
    x, y = curve.getData()
    assert all(-30 <= value <= 0 for value in x)
    assert any(math.isnan(value) for value in y)
    scale = Mock(wraps=ui.diagnosis_plot.setYRange)
    monkeypatch.setattr(ui.diagnosis_plot, "setYRange", scale)
    for _ in range(5):
        ui.refresh_diagnosis()
        app.processEvents()
    scale.assert_not_called()
    assert ui._curves["router"] is curve
    assert ui.diagnosis_plot.getPlotItem().legend is legend
    backend.get_ping_history = Mock(return_value=[])
    ui.refresh_diagnosis()
    assert scale.call_count == 1
    assert ui.diagnosis_plot.getViewBox().viewRange() == [[-1, 0], [0, 100]]


def test_wheel_over_plot_scrolls_outer_page_without_zoom(layout_ui):
    app, _, _ = layout_ui
    scroll = QScrollArea()
    scroll.resize(640, 250)
    scroll.setWidgetResizable(True)
    content = QWidget()
    content.setMinimumHeight(1000)
    layout = QVBoxLayout(content)
    plot = HistoryPlot()
    layout.addWidget(plot)
    layout.addStretch()
    scroll.setWidget(content)
    scroll.show()
    app.processEvents()
    before = plot.getViewBox().viewRange()
    point = plot.mapTo(scroll, QPoint(200, 100))
    QTest.wheelEvent(scroll.windowHandle(), point, QPoint(0, -120))
    app.processEvents()
    assert plot.getViewBox().viewRange() == before
    assert scroll.verticalScrollBar().value() > 0
    scroll.close()
    scroll.deleteLater()
    app.processEvents()


def test_five_minute_live_updates_when_requested(layout_ui):
    seconds = int(os.environ.get("NETGUARD_SOAK_SECONDS", "0"))
    if not seconds:
        pytest.skip("Set NETGUARD_SOAK_SECONDS=300 for the five minute Qt check")
    app, backend, ui = layout_ui
    ui.resize(1000, 640)
    ui.tabs.setCurrentIndex(2)
    ui.show()
    targets = ("router", "isp", "external")
    history = {}
    backend.get_ping_history = Mock(side_effect=lambda target, minutes: history.get(target, []))
    identities = {target: id(ui._curves[target]) for target in targets}
    legend = ui.diagnosis_plot.getPlotItem().legend
    start = time.monotonic()
    checks = 0
    output = Path(__file__).resolve().parents[1] / "screenshots" / "compact"
    output.mkdir(parents=True, exist_ok=True)
    while time.monotonic() - start < seconds:
        stamp = now()
        for target in targets:
            history[target] = [PingResult(target, None if index % 13 == 0 else float("nan") if index % 17 == 0
                                          else 9 if index % 7 == 0 else 5 + math.sin(index + checks),
                                          0, ts=stamp - timedelta(seconds=1800-index*2))
                               for index in range(900)]
        ui.refresh_diagnosis()
        app.processEvents()
        bounds = ui.diagnosis_plot.getViewBox().viewRange()
        assert -30 <= bounds[0][0] <= -1 and bounds[1][1] >= 9
        assert identities == {target: id(ui._curves[target]) for target in targets}
        assert ui.diagnosis_plot.getPlotItem().legend is legend
        assert ui.diagnosis_plot.height() >= 170
        if checks == 0:
            assert ui.grab().save(str(output / "step4_5min_start_1000x640.png"))
        checks += 1
        if checks % 60 == 0:
            print(f"Stable Qt updates: {checks}, elapsed {time.monotonic()-start:.1f}s", flush=True)
        QTest.qWait(1000)
    assert ui.grab().save(str(output / "step4_5min_end_1000x640.png"))
    result = {"elapsed_seconds": round(time.monotonic()-start, 2), "updates": checks,
              "window": [ui.width(), ui.height()], "range": ui.diagnosis_plot.getViewBox().viewRange(),
              "curves_and_legend_preserved": True}
    (output / "step4_5min_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
