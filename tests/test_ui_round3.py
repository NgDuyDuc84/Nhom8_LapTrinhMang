"""Kiểm tra UI đợt 3: trạng thái, điều hướng, lọc và các trang công cụ."""
import os
from pathlib import Path

import pytest

from tests.test_ui_layout import layout_ui as layout_ui
from ui.device_columns import DeviceColumn as Col
from ui.formatting import fmt_ms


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
