import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import pytest
from PySide6.QtCore import QPoint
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
    ui = MainWindow(backend, warnings=["Đang bật VPN (WARP): kết quả ping/traceroute có thể sai. Hãy kiểm tra kết nối."])
    ui.on_network_refresh_changed({"running": False, "message": "Đã làm mới mạng: 8 thiết bị đã biết.", "errors": []})
    ui.scan_progress_label.setText("Dải 192.168.1.0/24: đã kiểm tra 254/254 địa chỉ trong vòng quét (100%).")
    ui.scan_progress_label.show()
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
    app, backend, ui = layout_ui
    output = Path(__file__).resolve().parents[1] / "screenshots"
    output.mkdir(exist_ok=True)
    ui.show()
    for width, height in ((1280, 720), (1000, 640)):
        ui.resize(width, height)
        for index, name in enumerate(("thiet_bi", "canh_bao", "chan_doan", "bao_cao")):
            ui.tabs.setCurrentIndex(index)
            app.processEvents()
            assert ui.grab().save(str(output / f"step{step}_{name}_{width}x{height}.png"))


def test_small_window_keeps_footer_and_five_rows(layout_ui):
    app, _, ui = layout_ui
    ui.resize(1000, 640)
    ui.show()
    app.processEvents()
    assert (ui.width(), ui.height()) == (1000, 640)
    table = ui.device_table
    assert table.viewport().height() >= 5 * table.rowHeight(0)
    assert ui.device_footer.geometry().bottom() <= ui.devices_tab.height()
    assert ui.device_next.isVisible()
    assert ui.tabs.mapTo(ui, QPoint(0, 0)).y() == ui.toolbar.geometry().bottom() + 1
