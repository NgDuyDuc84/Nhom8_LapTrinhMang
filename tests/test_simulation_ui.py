"""Real Qt workers, per-step rendering, responsive UI and mode boundaries."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading
import time

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from backend import Backend
from core.network_checks import QuickCheckStep
from ui.main_window import MainWindow
from ui.theme import BADGES


def wait_for_ui(ui, timeout=6000):
    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if not ui._network_task_running else None)
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(loop.quit)
    poll.start(10)
    watchdog.start(timeout)
    if ui._network_task_running:
        loop.exec()
    poll.stop()
    watchdog.stop()
    assert not ui._network_task_running, "Network worker did not finish before deadline"


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    backend = Backend(history=True)
    ui = MainWindow(backend)
    ui.resize(1000, 640)
    ui.show()
    ui.simulation_device_count.setValue(10)
    yield app, backend, ui
    ui._network_task_cancel.set()
    wait_for_ui(ui)
    ui._is_exiting = True
    ui.close()
    backend.stop()
    ui.deleteLater()
    app.processEvents()


def enter(ui):
    ui.enter_simulation_mode()
    wait_for_ui(ui)


def test_banner_count_control_and_stranger_button_work(window):
    app, backend, ui = window
    enter(ui)
    assert ui.simulation_banner.isVisible()
    assert len(backend.list_devices()) == 10
    assert all(backend.get_device_status(d) == "Online" for d in backend.list_devices())
    ui.simulation_device_count.setValue(100)
    ui.simulation_scenario.setCurrentIndex(ui.simulation_scenario.findData("stranger"))
    ui.run_simulation_scenario()
    wait_for_ui(ui)
    assert len(backend.list_devices()) == 101
    assert ui.alert_list.count() >= 1
    ui.exit_simulation_mode()
    wait_for_ui(ui)
    assert ui.simulation_banner.isHidden()
    assert backend.get_alert_context()["mode"] == "history"


def test_dns_web_rows_survive_refresh_and_unknown_is_gray(window):
    _, backend, ui = window
    enter(ui)
    ui.show_quick_check_result([QuickCheckStep("DNS", "unknown", "Unavailable")])
    ui.refresh_diagnosis()
    assert ui.measurement_table.rowCount() == 5
    assert [ui.measurement_table.item(i, 0).text() for i in (3, 4)] == ["DNS", "Web/HTTPS"]
    assert ui.measurement_table.item(3, 4).foreground().color().name() == BADGES["offline"][1].lower()
    ui.show_quick_check_result(backend.run_quick_check())
    ui.refresh_diagnosis()
    assert ui.measurement_table.item(3, 4).foreground().color().name() == BADGES["success"][1].lower()
    assert ui.measurement_table.item(4, 4).foreground().color().name() == BADGES["success"][1].lower()


@pytest.mark.parametrize("status,tone", [("ok", "success"), ("error", "danger"), ("unknown", "offline")])
def test_status_colors_are_painted_by_the_table_delegate(window, status, tone):
    app, _, ui = window
    ui.tabs.setCurrentIndex(2)
    ui.show_quick_check_result([QuickCheckStep("DNS", status, "DNS status")])
    app.processEvents()
    item = ui.measurement_table.item(3, 4)
    rect = ui.measurement_table.visualItemRect(item)
    rendered = ui.measurement_table.viewport().grab(rect).toImage()
    expected = BADGES[tone][1].lower()
    assert any(rendered.pixelColor(x, y).name() == expected
               for x in range(rendered.width()) for y in range(rendered.height()))


def test_quick_worker_progress_uses_gui_thread_and_does_not_block(window, monkeypatch):
    _, backend, ui = window
    enter(ui)
    original = backend._simulation._dns_probe
    def delayed(*args):
        time.sleep(.15)
        return original(*args)
    monkeypatch.setattr(backend._simulation, "_dns_probe", delayed)
    ticks, threads, intermediate = [], [], []
    timer = QTimer(ui)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start(10)
    gui_thread = threading.get_ident()
    display = ui.show_quick_check_result
    def record(steps):
        threads.append(threading.get_ident())
        intermediate.append(len(steps))
        display(steps)
    monkeypatch.setattr(ui, "show_quick_check_result", record)
    ui.run_quick_check()
    assert not ui.quick_check_button.isEnabled()
    wait_for_ui(ui)
    timer.stop()
    assert len(ticks) >= 5
    assert threads and set(threads) == {gui_thread}
    assert 1 in intermediate and 4 in intermediate
    assert ui.quick_check_button.isEnabled()
    assert ui.measurement_table.item(3, 0).text() == "DNS"


def test_exit_cancels_pending_quick_check_and_discards_late_progress(window, monkeypatch):
    _, backend, ui = window
    enter(ui)
    old_context = backend.get_connection_status()
    original = backend._simulation._dns_probe
    def delayed(*args):
        time.sleep(.15)
        return original(*args)
    monkeypatch.setattr(backend._simulation, "_dns_probe", delayed)
    ui.run_quick_check()
    request = ui._network_task_request
    QTest.qWait(20)
    ui.exit_simulation_mode()
    wait_for_ui(ui)
    QTest.qWait(200)
    assert backend.get_alert_context()["mode"] == "history"
    ui._on_network_task_progress({"request": request, "context": old_context,
                                  "step": QuickCheckStep("DNS", "error", "STALE")})
    assert "STALE" not in ui.measurement_table.item(3, 4).text()


def test_live_quick_check_is_available_without_simulation(window):
    _, backend, ui = window
    ui.run_quick_check()
    wait_for_ui(ui)
    assert backend.get_alert_context()["mode"] == "history"
    assert all(step.status == "unknown" for step in backend.get_latest_measurements()["checks"])
    assert ui.verdict_label.text() == "Chưa đủ dữ liệu"


@pytest.mark.parametrize("scenario,label", [("stable", "Ổn định"), ("dns_slow", "DNS chậm"),
                         ("dns_error", "DNS lỗi"), ("web_error", "Không truy cập được Web")])
def test_scenario_verdicts_are_distinct_on_screen(window, scenario, label):
    _, _, ui = window
    enter(ui)
    ui.simulation_scenario.setCurrentIndex(ui.simulation_scenario.findData(scenario))
    ui.run_simulation_scenario()
    wait_for_ui(ui)
    assert ui.verdict_label.text() == label
