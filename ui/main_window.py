from __future__ import annotations

# Mở trực tiếp file/module cũng đi qua cùng đường khởi động dữ liệu thật.
if __name__ == "__main__":
    import sys
    from pathlib import Path

    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from main import main

    raise SystemExit(main())

from models import now
from config import SIMULATION_DEFAULT_DEVICE_COUNT
from html import escape
from pathlib import Path
import math
import threading

from PySide6.QtCore import QDateTime, Qt, Slot, QTimer, QTimeZone, QThreadPool, QSize
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QCheckBox,
    QDateTimeEdit,
    QDialog,
    QDoubleSpinBox,
    QSpinBox,
    QScrollArea,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QSystemTrayIcon,
    QToolButton,
    QWidgetAction,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidgetItem,
    QTabWidget,
    QHeaderView,
    QVBoxLayout,
    QWidget,
)

from ui.formatting import fmt_ms, device_status_label, verdict_label
from ui.diagnostic_tools import TracePanel, WifiPanel
from ui.diagnosis_panels import MeasurementCard
from ui.network_tasks import NetworkTask
from ui.history_views import read_route_history
from ui.alert_widgets import AlertRow, alert_presentation
from ui.report_preview import PreviewJob, ReportPreview, ReportStatus
from ui.report_widgets import ReportFlowLayout, download_icon, report_font_family, report_stylesheet
from ui.device_columns import DeviceColumn as Col
from ui.device_details import DeviceTable, DeviceDetailsWidget
from ui.theme import ATTENTION_ROLE, NOTE_ROLE, BADGES, CHART_COLORS, TOKENS, HeaderTabs, LightTable, settings_icon, apply_light_theme, badge_stylesheet

try:
    from pyqtgraph import mkPen
    from ui.network_plot import HistoryPlot as PlotWidget, history_series, history_window
except Exception:  # pragma: no cover - fallback nếu môi trường thiếu pyqtgraph
    PlotWidget = QWidget

from backend import BackendBase
from models import Alert, Device, Diagnosis
from extras.device_identity import DEVICE_TYPES, device_title, manufacturer_label, type_label


class _DeviceOrderItem(QTableWidgetItem):
    priority = 0

    def __lt__(self, other):
        return self.priority < other.priority


class DeviceDialog(QDialog):
    """Hộp thoại sửa tên và ghi chú thiết bị."""

    def __init__(self, device: Device, parent=None):
        super().__init__(parent)
        self.device = device
        self.setWindowTitle("Chi tiết và nhận diện thiết bị")
        self.resize(TOKENS["device_dialog_width"], TOKENS["device_dialog_height"])

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(device.name or "")
        self.name_edit.setPlaceholderText(device_title(device))
        self.note_edit = QPlainTextEdit()
        self.note_edit.setPlainText(device.note or "")
        self.note_edit.setFixedHeight(TOKENS["note_edit_height"])
        self.type_combo = QComboBox()
        self.type_combo.addItem("Tự nhận diện", "")
        for kind, label in DEVICE_TYPES.items():
            if kind != "unknown":
                self.type_combo.addItem(label, kind)
        self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(device.type_override)))
        form.addRow("Tên gợi nhớ:", self.name_edit)
        form.addRow("Ghi chú:", self.note_edit)
        form.addRow("Xác nhận loại thiết bị:", self.type_combo)
        for label, value in (
            ("Tên phát hiện:", device.discovered_name or device.hostname or "Chưa có"),
            ("Địa chỉ MAC:", device.mac), ("Địa chỉ IP:", device.ip),
            ("Hãng / linh kiện mạng:", manufacturer_label(device)),
            ("Hãng đăng ký MAC:", device.vendor if device.vendor != "Unknown" else "Chưa xác định"),
            ("Model tự công bố:", device.model or "Chưa có"),
            ("Loại tự nhận diện:", type_label(device, automatic=True)),
            ("Thông tin LAN cập nhật:", device.identity_seen.strftime("%d/%m/%Y %H:%M:%S")
             if device.identity_seen else "Chưa có phản hồi tên/dịch vụ"),
        ):
            text = QLabel(value)
            text.setTextFormat(Qt.PlainText)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow(label, text)
        layout.addLayout(form)
        evidence = QLabel(device.identity_evidence or "Chưa đủ thông tin nhận diện. Bấm Làm mới mạng để thử lại.")
        evidence.setTextFormat(Qt.PlainText)
        evidence.setWordWrap(True)
        evidence.setObjectName("identityEvidence")
        layout.addWidget(evidence)
        explanation = QLabel("Thông tin tự công bố chỉ là gợi ý. Bạn có thể xác nhận loại thiết bị ở trên.")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)

        buttons = QHBoxLayout()
        save_btn = QPushButton("Lưu")
        save_btn.setProperty("primary", True)
        cancel_btn = QPushButton("Huỷ")
        save_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        buttons.addStretch()
        buttons.addWidget(save_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

    def values(self):
        return self.name_edit.text(), self.note_edit.toPlainText()

    def type_override(self) -> str:
        return self.type_combo.currentData()


class MainWindow(QMainWindow):
    """Cửa sổ chính của NetGuard, tích hợp các màn hình monitor và báo cáo."""

    def __init__(self, backend: BackendBase, *, warnings: list[str] | None = None):
        super().__init__()
        self.backend = backend
        from ui.desktop_notifications import DesktopNotifications
        from core.settings import load, DEFAULTS
        self.notifications = DesktopNotifications(self)
        self._notification_context = backend.get_alert_context()
        try:
            self.notification_values = load()
        except (OSError, ValueError, TypeError):
            self.notification_values = dict(DEFAULTS)
        self._alert_refresh_timer = QTimer(self)
        self._alert_refresh_timer.setSingleShot(True)
        self._alert_refresh_timer.timeout.connect(self.refresh_alerts)
        apply_light_theme(QApplication.instance())
        self._device_rows: dict[str, int] = {}
        self._expanded_device_mac: str | None = None
        self._device_detail_widget = None
        self._refreshing = False
        self._device_cache = {}
        self._service_statuses = {}
        self._initial_scan_complete = False
        self._scan_context = None
        self._display_alert_context = None
        self._device_offset = 0
        self._device_page_size = 6
        self._device_filter = None
        self._stat_cards = {}
        self._device_timer = QTimer(self)
        self._device_timer.setSingleShot(True)
        self._device_timer.timeout.connect(self.refresh_devices)
        self._diagnosis_timer = QTimer(self)
        self._diagnosis_timer.setSingleShot(True)
        self._diagnosis_timer.timeout.connect(self.refresh_diagnosis)
        self._network_refresh_running = False
        self._network_refresh_request_id = 0
        self._latest_diagnosis = backend.get_latest_diagnosis()
        self._measurements = backend.get_latest_measurements()
        self._network_pool = QThreadPool(self)
        self._network_pool.setMaxThreadCount(1)
        self._network_task_request = 0
        self._network_task_running = False
        self._network_task_cancel = threading.Event()
        self._quick_steps = []
        self._pending_network_action = None
        self._simulation_timer = QTimer(self)
        self._simulation_timer.setInterval(1000)
        self._simulation_timer.timeout.connect(self._simulation_tick)

        from core import network_mode
        self.setWindowTitle("NetGuard Full - Giám sát mạng LAN" if network_mode.PACKET_CAPTURE else
                            "NetGuard - Giám sát mạng LAN")
        self.setWindowIcon(QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "netguard.svg")))

        # Initialize Windows System Tray
        self._is_exiting = False

        self.tray_icon = QSystemTrayIcon(
            self.windowIcon(), self
        )
        self.tray_icon.setToolTip("NetGuard")

        self.tray_menu = QMenu(self)
        self.tray_menu.addAction(
            "Mở NetGuard", self._open_from_tray
        )
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(
            "Thoát", self._exit_from_tray
        )

        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.activated.connect(
            self._on_tray_activated
        )

        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.show()
        self.setMinimumSize(TOKENS["window_min_width"], TOKENS["window_min_height"])
        self.resize(TOKENS["window_width"], TOKENS["window_height"])

        brand = QLabel("NetGuard")
        brand.setObjectName("brand")
        logo = QWidget()
        logo.setFixedHeight(TOKENS["header_height"])
        logo_layout = QHBoxLayout(logo)
        logo_layout.setContentsMargins(TOKENS["space_16"], TOKENS["space_0"], TOKENS["logo_gap"], TOKENS["space_0"])
        logo_layout.addWidget(brand)
        self.report_brand_icon = QLabel()
        self.report_brand_icon.setPixmap(self.windowIcon().pixmap(18, 18))
        self.report_brand_icon.hide()
        logo_layout.insertWidget(0, self.report_brand_icon)

        self.refresh_action = QPushButton("Làm mới mạng")
        self.refresh_action.setToolTip("Đọc lại kết nối và đo mới. Với mạng lớn, quét phần kế tiếp; xem tiến độ phủ subnet bên dưới.")
        self.refresh_action.setProperty("primary", True)
        self.refresh_action.clicked.connect(self.request_network_refresh)

        self.trust_action = QPushButton("Tin cậy")
        self.trust_action.clicked.connect(self.toggle_selected_trust)

        self.trust_all_action = QPushButton("Tin cậy tất cả")
        self.trust_all_action.clicked.connect(self.trust_all_devices)

        self.rename_action = QPushButton("Chi tiết / Sửa tên")
        self.rename_action.clicked.connect(self.rename_selected_device)

        central = QWidget()
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"])
        main_layout.setSpacing(TOKENS["space_12"])
        self.simulation_banner = QFrame(central)
        self.simulation_banner.setObjectName("simulationBanner")
        self.simulation_banner.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.simulation_banner.setFixedHeight(TOKENS["simulation_bar_height"])
        self.simulation_banner.hide()
        self.simulation_layout = QGridLayout(self.simulation_banner)
        self.simulation_layout.setContentsMargins(12, 9, 12, 9)
        self.simulation_layout.setSpacing(8)
        self.simulation_layout.setColumnStretch(2, 1)
        self._simulation_identity_layout = QHBoxLayout()
        self._simulation_choices_layout = QHBoxLayout()
        self._simulation_actions_layout = QHBoxLayout()
        for row in (self._simulation_identity_layout, self._simulation_choices_layout, self._simulation_actions_layout):
            row.setSpacing(8)
        self.simulation_layout.addLayout(self._simulation_identity_layout, 0, 0)
        self.simulation_layout.addLayout(self._simulation_choices_layout, 0, 1)
        self.simulation_layout.addLayout(self._simulation_actions_layout, 0, 2)
        self._simulation_stacked = False
        simulation_layout = self._simulation_identity_layout
        self.simulation_state = QLabel()
        self.simulation_state.setObjectName("simulationState")
        self.simulation_state.setFixedSize(8, 8)
        simulation_layout.addWidget(self.simulation_state)
        simulation_title = QLabel("Mô phỏng")
        simulation_title.setObjectName("simulationTitle")
        simulation_title.setToolTip("Dữ liệu thử nghiệm được lưu riêng với dữ liệu mạng thật.")
        simulation_layout.addWidget(simulation_title)
        self.simulation_device_count = QSpinBox()
        self.simulation_device_count.setRange(10, 300)
        self.simulation_device_count.setValue(SIMULATION_DEFAULT_DEVICE_COUNT)
        self.simulation_device_count.setFixedWidth(TOKENS["simulation_count_width"])
        self.simulation_device_count.setAccessibleName("Số thiết bị mô phỏng")
        self.simulation_device_count.setToolTip("Tổng số thiết bị, gồm router. Bấm Tạo lại hoặc Chạy để áp dụng.")
        simulation_count_label = QLabel("Thiết bị")
        simulation_count_label.setObjectName("subtitle")
        simulation_count_label.setBuddy(self.simulation_device_count)
        simulation_layout.addWidget(simulation_count_label)
        simulation_layout.addWidget(self.simulation_device_count)
        simulation_layout = self._simulation_choices_layout
        from core.simulation import SCENARIO_GROUPS
        self.simulation_group = QComboBox()
        self.simulation_group.setFixedWidth(TOKENS["simulation_group_width"])
        self.simulation_group.setAccessibleName("Nhóm kịch bản mô phỏng")
        self.simulation_group.currentTextChanged.connect(self.simulation_group.setToolTip)
        for key, (label, _) in SCENARIO_GROUPS.items():
            self.simulation_group.addItem(label, key)
        simulation_layout.addWidget(self.simulation_group)
        self.simulation_scenario = QComboBox()
        self.simulation_scenario.setFixedWidth(TOKENS["simulation_scenario_width"])
        self.simulation_scenario.setAccessibleName("Kịch bản mô phỏng")
        self.simulation_scenario.currentTextChanged.connect(self.simulation_scenario.setToolTip)
        self.simulation_group.currentIndexChanged.connect(self._update_simulation_scenarios)
        self._update_simulation_scenarios()
        simulation_layout.addWidget(self.simulation_scenario)
        self.simulation_run = QPushButton("Chạy")
        self.simulation_run.setProperty("primary", True)
        self.simulation_run.clicked.connect(self.run_simulation_scenario)
        simulation_layout.addWidget(self.simulation_run)
        simulation_layout.addStretch()
        simulation_layout = self._simulation_actions_layout
        simulation_layout.addStretch()
        self.simulation_status = QLabel()
        self.simulation_status.setObjectName("simulationStatus")
        self.simulation_status.setWordWrap(False)
        self.simulation_status.setMinimumWidth(1)
        simulation_layout.addWidget(self.simulation_status)
        self.simulation_pause = QPushButton("Tạm dừng")
        self.simulation_pause.setFixedWidth(84)
        self.simulation_pause.clicked.connect(self.toggle_simulation_pause)
        simulation_layout.addWidget(self.simulation_pause)
        self.simulation_more = QToolButton()
        self.simulation_more.setObjectName("simulationMore")
        self.simulation_more.setText("⋯")
        self.simulation_more.setAccessibleName("Thêm thao tác mô phỏng")
        self.simulation_more.setToolTip("Thêm thao tác mô phỏng")
        self.simulation_more.setFixedWidth(TOKENS["simulation_control_height"])
        self.simulation_more.setPopupMode(QToolButton.InstantPopup)
        simulation_menu = QMenu(self.simulation_more)
        simulation_menu.setToolTipsVisible(True)
        self.simulation_recover = simulation_menu.addAction("Khôi phục mạng", self.recover_simulation)
        self.simulation_recover.setToolTip("Gỡ sự cố, đưa thiết bị trở lại mạng và giữ nguyên lịch sử phiên.")
        self.simulation_reset = simulation_menu.addAction("Tạo lại", self.enter_simulation_mode)
        self.simulation_reset.setToolTip("Tạo phiên mới theo số thiết bị đã chọn; xóa lịch sử và cảnh báo của phiên mô phỏng này.")
        self.simulation_more.setMenu(simulation_menu)
        simulation_layout.addWidget(self.simulation_more)
        self.simulation_exit = QPushButton("Thoát")
        self.simulation_exit.setObjectName("simulationExit")
        self.simulation_exit.setToolTip("Thoát và xóa phiên tạm. Xuất báo cáo trước nếu muốn giữ tổng kết demo.")
        self.simulation_exit.clicked.connect(self.exit_simulation_mode)
        simulation_layout.addWidget(self.simulation_exit)
        for control in (simulation_title, self.simulation_device_count, self.simulation_group, self.simulation_scenario,
                        self.simulation_run, self.simulation_exit,
                        self.simulation_pause, self.simulation_more, self.simulation_status):
            control.setFixedHeight(TOKENS["simulation_control_height"])
        self.network_overview = QWidget()
        self.network_overview.setObjectName("networkOverview")
        overview_layout = QVBoxLayout(self.network_overview)
        overview_layout.setContentsMargins(TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"])
        overview_layout.setSpacing(TOKENS["space_4"])
        self.connection_label = QLabel()
        self.connection_label.setObjectName("connection")
        self.connection_label.setTextFormat(Qt.RichText)
        self.connection_label.setWordWrap(False)
        self.connection_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.refresh_status_label = QLabel()
        self.refresh_status_label.setTextFormat(Qt.PlainText)
        self.refresh_status_label.setWordWrap(True)
        self.refresh_status_label.hide()
        overview_layout.addWidget(self.refresh_status_label)
        self.scan_progress_label = QLabel()
        self.scan_progress_label.setObjectName("scanProgress")
        self.scan_progress_label.setTextFormat(Qt.PlainText)
        self.scan_progress_label.setWordWrap(False)
        self.scan_progress_label.hide()
        self.device_hint_label = QLabel("Nhận diện ⓘ")
        self.device_hint_label.setToolTip("Loại có chữ “gợi ý” chưa được xác nhận. Chọn thiết bị để xem Chi tiết / Sửa tên.")
        self.enable_alerts_link = QPushButton("Bật cảnh báo")
        self.enable_alerts_link.setObjectName("enableAlertsLink")
        self.enable_alerts_link.clicked.connect(self.finish_setup)
        self.baseline_label = QLabel()
        self.baseline_label.setObjectName("connectionStatus")
        self.service_status_label = QLabel()
        self.service_status_label.setObjectName("connectionStatus")
        self.service_status_label.hide()
        self.connection_summary = QWidget()
        connection_row = QHBoxLayout(self.connection_summary)
        connection_row.setContentsMargins(TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"])
        connection_row.setSpacing(TOKENS["space_8"])
        connection_row.addWidget(self.connection_label, 1)
        for label in (self.scan_progress_label, self.device_hint_label, self.enable_alerts_link, self.baseline_label, self.service_status_label):
            label.setProperty("connectionHint", True)
            if isinstance(label, QLabel):
                label.setTextFormat(Qt.PlainText)
                label.setWordWrap(False)
            label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            connection_row.addWidget(label)
        overview_layout.insertWidget(0, self.connection_summary)
        self._environment_warnings = list(warnings or [])
        self._vpn_strips = []
        self.environment_label = QLabel("\n".join(self._environment_warnings))
        self.environment_label.setObjectName("environment")
        self.environment_label.setTextFormat(Qt.PlainText)
        self.environment_label.setWordWrap(True)
        self.environment_label.setVisible(bool(warnings))
        overview_layout.addWidget(self.environment_label)
        self._stat_values = {}
        statistics = QHBoxLayout()
        statistics.setSpacing(TOKENS["space_16"])
        for key, label, color in (
            ("total", "Tổng thiết bị đã biết", TOKENS["accent"]),
            ("online", "Đang online", BADGES["success"][1]),
            ("pending", "Chưa thấy trong phiên", BADGES["pending"][1]),
            ("untrusted", "Chưa tin cậy", BADGES["warning"][1]),
        ):
            card = QPushButton()
            card.setObjectName("statCard")
            card.setCheckable(True)
            card.clicked.connect(lambda checked, key=key: self._filter_stat_card(key, checked))
            self._stat_cards[key] = card
            card.setFixedHeight(TOKENS["stat_height"])
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(TOKENS["space_16"], TOKENS["space_6"], TOKENS["space_16"], TOKENS["space_6"])
            card_layout.setSpacing(TOKENS["space_2"])
            caption = QLabel(label)
            caption.setObjectName("statCaption")
            value = QLabel("0")
            value.setObjectName("statValue")
            self._stat_values[key] = value
            caption.setAttribute(Qt.WA_TransparentForMouseEvents)
            value.setAttribute(Qt.WA_TransparentForMouseEvents)
            value.setProperty("statTone", key)
            card_layout.addWidget(value)
            card_layout.addWidget(caption, 1)
            shadow = QGraphicsDropShadowEffect(card)
            shadow.setBlurRadius(6)
            shadow.setOffset(0, 1)
            shadow.setColor(QColor(TOKENS["shadow"]))
            card.setGraphicsEffect(shadow)
            statistics.addWidget(card)
        overview_layout.insertLayout(1, statistics)
        self.tabs = HeaderTabs()
        self.tabs.setCornerWidget(logo, Qt.TopLeftCorner)
        self.settings_button = QToolButton()
        self.settings_button.setIcon(settings_icon())
        self.settings_button.setIconSize(QSize(TOKENS["gear_size"], TOKENS["gear_size"]))
        self.settings_button.setObjectName("settingsButton")
        self.settings_button.setAccessibleName("Cài đặt và dữ liệu")
        self.settings_button.setToolTip("Cài đặt và dữ liệu")
        self.settings_button.setPopupMode(QToolButton.InstantPopup)
        settings_menu = QMenu(self.settings_button)
        settings_menu.addAction("Cài đặt…", self.show_settings)
        settings_menu.addSeparator()
        settings_menu.addAction("CHẾ ĐỘ MÔ PHỎNG…", self.enter_simulation_mode)
        settings_menu.addSeparator()
        settings_menu.addAction("Sao lưu CSDL mạng hiện tại…", self.backup_database)
        settings_menu.addAction("Xem hồ sơ mạng / lịch sử cũ…", self.select_history)
        settings_menu.addSeparator()
        restore = QPushButton("Khôi phục CSDL mạng hiện tại…")
        restore.setObjectName("restoreMenuAction")
        restore.clicked.connect(settings_menu.close)
        restore.clicked.connect(self.restore_database)
        restore_action = QWidgetAction(settings_menu)
        restore_action.setDefaultWidget(restore)
        settings_menu.addAction(restore_action)
        self.settings_button.setMenu(settings_menu)
        settings_corner = QWidget()
        settings_layout = QHBoxLayout(settings_corner)
        settings_layout.setContentsMargins(TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_24"], TOKENS["space_0"])
        settings_layout.addWidget(self.settings_button)
        settings_corner.setFixedHeight(TOKENS["header_height"])
        self.tabs.setCornerWidget(settings_corner, Qt.TopRightCorner)
        main_layout.addWidget(self.tabs)
        self.setCentralWidget(central)
        self.statusBar().messageChanged.connect(self._sync_status_bar_visibility)
        self.statusBar().hide()

        self.devices_tab = QWidget()
        self.alerts_tab = QWidget()
        self.diagnosis_tab = QWidget()
        self.report_tab = QWidget()

        self.tabs.addTab(self.devices_tab, "Thiết bị")
        self.tabs.addTab(self.alerts_tab, "Cảnh báo")
        self.tabs.addTab(self.diagnosis_tab, "Chẩn đoán")
        self.tabs.addTab(self.report_tab, "Báo cáo")

        self._init_devices_tab()
        self._init_alerts_tab()
        self._init_diagnosis_tab()
        self._init_report_tab()
        self.tabs.currentChanged.connect(self._place_simulation_banner)

        self._set_environment_warnings(self._environment_warnings)
        self._connect_backend_signals()
        self.on_connection_changed(backend.get_connection_status())
        self._latest_diagnosis = backend.get_latest_diagnosis()
        self._measurements = backend.get_latest_measurements()
        self.refresh_devices()
        self.refresh_alerts()
        self.refresh_diagnosis()
        self.on_network_refresh_changed(backend.get_refresh_status())
        self.on_scan_progress_changed(backend.get_scan_progress())

    def enter_simulation_mode(self) -> None:
        count = self.simulation_device_count.value()
        self.select_simulation_scenario("stable")
        self._start_network_task("simulation", lambda progress: self.backend.enter_simulation(count))

    def _update_simulation_scenarios(self, *_):
        from core.simulation import SCENARIOS, SCENARIO_GROUPS
        previous = self.simulation_scenario.currentData()
        _, scenarios = SCENARIO_GROUPS[self.simulation_group.currentData()]
        self.simulation_scenario.clear()
        for key in scenarios:
            self.simulation_scenario.addItem(SCENARIOS[key], key)
        if previous in scenarios:
            self.simulation_scenario.setCurrentIndex(self.simulation_scenario.findData(previous))

    def select_simulation_scenario(self, key):
        from core.simulation import SCENARIO_GROUPS
        for group, (_, scenarios) in SCENARIO_GROUPS.items():
            if key in scenarios:
                self.simulation_group.setCurrentIndex(self.simulation_group.findData(group))
                self.simulation_scenario.setCurrentIndex(self.simulation_scenario.findData(key))
                return
        raise ValueError("Kịch bản mô phỏng không hợp lệ.")

    def _sync_simulation_mode(self, *, refresh_preview=True):
        active = self.backend.get_alert_context()["mode"] == "simulation"
        self._place_simulation_banner()
        self.simulation_banner.setVisible(active)
        if not active:
            self.simulation_banner.parentWidget().layout().removeWidget(self.simulation_banner)
        self._latest_diagnosis = self.backend.get_latest_diagnosis()
        self._measurements = self.backend.get_latest_measurements()
        self._quick_steps = []
        self.on_scan_progress_changed(self.backend.get_scan_progress())
        self.refresh_devices()
        self.refresh_alerts()
        self.refresh_diagnosis()
        summary = self.backend.get_simulation_summary()
        if summary:
            self.simulation_pause.setText("Tiếp tục" if summary["paused"] else "Tạm dừng")
            text = f"{summary['sample_count']} mẫu · {summary['alert_count']} cảnh báo"
            self.simulation_status.setText(text)
            self.simulation_status.setToolTip(text)
            state = "paused" if summary["paused"] else "running"
            if self.simulation_state.property("state") != state:
                self.simulation_state.setProperty("state", state)
                self.simulation_state.style().unpolish(self.simulation_state)
                self.simulation_state.style().polish(self.simulation_state)
            state_text = "Tạm dừng" if summary["paused"] else "Đang chạy"
            self.simulation_state.setAccessibleName(f"Mô phỏng: {state_text}")
            self.simulation_state.setToolTip(f"{state_text} · 1 giây/lượt\n{summary['scenario']} · {text}")
            self._update_simulation_status_visibility()
        if active and summary and not summary["paused"] and not self._is_exiting:
            if not self._simulation_timer.isActive():
                self._simulation_timer.start()
        else:
            self._simulation_timer.stop()
        self.report_follow_simulation.setVisible(active)
        for editor in (self.start_time, self.end_time):
            editor.setDisplayFormat("dd/MM/yyyy HH:mm:ss" if active else "dd/MM/yyyy HH:mm")
        self._align_simulation_report_range(summary)
        if refresh_preview or (active and self.tabs.currentWidget() is self.report_tab):
            self._schedule_report_preview(show_loading=refresh_preview)
        self._refresh_service_status()

    def _simulation_tick(self):
        if self._is_exiting or self._network_task_running:
            return
        report = getattr(self.backend, "_report_thread", None)
        if report and report.is_alive():
            return
        if self.backend.get_alert_context()["mode"] != "simulation":
            self._simulation_timer.stop()
            return
        self._start_network_task("tick", self.backend.tick_simulation)

    def toggle_simulation_pause(self):
        self._simulation_timer.stop()
        def work(progress):
            summary = self.backend.get_simulation_summary()
            if summary:
                self.backend.set_simulation_paused(not summary["paused"])
        self._start_network_task("pause", work)

    def recover_simulation(self):
        self.select_simulation_scenario("stable")
        self._start_network_task("scenario", lambda progress: self.backend.run_simulation_scenario("stable"))

    def _place_simulation_banner(self, index=None):
        if self.backend.get_alert_context()["mode"] != "simulation":
            return
        page = self.tabs.currentWidget()
        parent = self.simulation_banner.parentWidget()
        if parent is not page:
            parent.layout().removeWidget(self.simulation_banner)
            self.simulation_banner.setParent(page)
        if page.layout().indexOf(self.simulation_banner) < 0:
            page.layout().insertWidget(0, self.simulation_banner)
        self.simulation_banner.show()
        QTimer.singleShot(0, self._update_simulation_status_visibility)

    def _update_simulation_status_visibility(self):
        layout = self.simulation_layout
        margins = layout.contentsMargins()
        actions_width = sum(max(w.minimumWidth(), w.sizeHint().width()) for w in (
            self.simulation_pause, self.simulation_more, self.simulation_exit)) + 16
        required = (margins.left() + margins.right() + 2 * self.simulation_banner.frameWidth()
                    + self._simulation_identity_layout.minimumSize().width()
                    + self._simulation_choices_layout.minimumSize().width() + actions_width + 16)
        stacked = self.simulation_banner.width() < required
        if stacked != self._simulation_stacked:
            self._simulation_stacked = stacked
            for row in (self._simulation_identity_layout, self._simulation_choices_layout, self._simulation_actions_layout):
                layout.removeItem(row)
            layout.addLayout(self._simulation_identity_layout, 0, 0)
            if stacked:
                layout.addLayout(self._simulation_actions_layout, 0, 1, 1, 2)
                layout.addLayout(self._simulation_choices_layout, 1, 0, 1, 3)
            else:
                layout.addLayout(self._simulation_choices_layout, 0, 1)
                layout.addLayout(self._simulation_actions_layout, 0, 2)
            self.simulation_banner.setFixedHeight(TOKENS["simulation_bar_height"] + (42 if stacked else 0))
        status_width = self.simulation_status.sizeHint().width() + 8
        available = self.simulation_banner.width() - margins.left() - margins.right()
        status_required = (self._simulation_identity_layout.minimumSize().width() + actions_width + 8
                           if stacked else required - margins.left() - margins.right())
        self.simulation_status.setVisible(available >= status_required + status_width)

    def exit_simulation_mode(self) -> None:
        self._simulation_timer.stop()
        self._pending_network_action = None
        self._network_task_cancel.set()
        if self._network_task_running:
            self._exit_after_task = True
            return
        self._start_network_task("simulation", lambda progress: self.backend.exit_simulation())

    def run_simulation_scenario(self) -> None:
        key = self.simulation_scenario.currentData()
        count = self.simulation_device_count.value()
        def work(progress):
            if self.backend._simulation.device_count != count:
                self.backend.enter_simulation(count)
            return self.backend.run_simulation_scenario(key)
        self._start_network_task("scenario", work)

    def run_quick_check(self) -> None:
        if self._network_task_running:
            return
        self._quick_steps = []
        self._measurements = {**self._measurements, "checks": []}
        self.refresh_diagnosis()
        timeout = self.quick_timeout.value()
        self._start_network_task("quick", lambda progress: self.backend.run_quick_check(
            timeout, on_step=progress, cancel=self._network_task_cancel))

    def _start_network_task(self, kind, work):
        if self._network_task_running:
            if kind != "tick" and getattr(self, "_network_task_kind", "") == "tick":
                self._pending_network_action = (kind, work)
                self._set_network_controls(False)
            return
        self._network_task_running = True
        self._network_task_kind = kind
        self._network_task_request += 1
        self._network_task_cancel = threading.Event()
        context = self.backend.get_connection_status()
        if kind in {"simulation", "scenario"}:
            self._preview_timer.stop()
            self._preview_request += 1
            original_work = work
            def transition(progress):
                if not self._preview_pool.waitForDone(3000):
                    raise RuntimeError("Xem trước báo cáo chưa đọc xong; hãy thử chuyển chế độ lại.")
                return original_work(progress)
            work = transition
        job = NetworkTask(self._network_task_request, kind, context,
                          (lambda progress: work()) if kind == "tick" else work)
        job.signals.progress.connect(self._on_network_task_progress)
        job.signals.finished.connect(self._on_network_task_finished)
        self._network_job = job
        if kind != "tick":
            self._set_network_controls(False)
            self.statusBar().showMessage("Đang kiểm tra từng bước…" if kind == "quick" else "Đang chuẩn bị dữ liệu…")
        self._network_pool.start(job)

    def _set_network_controls(self, enabled):
        for control in (self.quick_check_button, self.quick_timeout, self.simulation_run,
                        self.simulation_pause, self.simulation_recover, self.simulation_more,
                        self.simulation_reset, self.simulation_device_count, self.simulation_group, self.simulation_scenario,
                        self.refresh_action, self.settings_button, self.trust_action,
                        self.trust_all_action, self.rename_action,
                        self.trace_panel.run_button, self.wifi_panel.run_button):
            control.setEnabled(enabled)
        self.quick_check_button.setText("Kiểm tra nhanh" if enabled else "Đang chạy…")

    @Slot(object)
    def _on_network_task_progress(self, payload):
        if (payload["request"] != self._network_task_request or self._network_task_cancel.is_set()
                or payload["context"] != self.backend.get_connection_status()):
            return
        self._quick_steps.append(payload["step"])
        self.show_quick_check_result(self._quick_steps)

    @Slot(object)
    def _on_network_task_finished(self, payload):
        if payload["request"] != self._network_task_request:
            return
        self._network_task_running = False
        self._set_network_controls(True)
        if getattr(self, "_close_after_task", False):
            self._is_exiting = True
            self.close()
            return
        if getattr(self, "_exit_after_task", False):
            self._exit_after_task = False
            self.exit_simulation_mode()
            return
        pending, self._pending_network_action = self._pending_network_action, None
        if pending:
            self._start_network_task(*pending)
            return
        if payload.get("error"):
            if payload["kind"] == "tick":
                self._simulation_timer.stop()
                self.backend.set_simulation_paused(True)
                self._sync_simulation_mode(refresh_preview=False)
            self.statusBar().showMessage(payload["error"], 15000)
            return
        if payload["kind"] == "quick" and (self._network_task_cancel.is_set()
                or payload["context"] != self.backend.get_connection_status()):
            return
        self._sync_simulation_mode(refresh_preview=payload["kind"] != "tick")
        if payload["kind"] != "tick":
            self.statusBar().showMessage("Đã kiểm tra xong từng bước." if payload["kind"] == "quick"
                                         else "Đã cập nhật chế độ và dữ liệu.", 5000)

    def show_quick_check_result(self, steps) -> None:
        self._quick_steps = list(steps)
        self._measurements = {**self._measurements, "checks": list(steps)}
        self.refresh_diagnosis()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "simulation_status"):
            QTimer.singleShot(0, self._update_simulation_status_visibility)
        if hasattr(self, "overview_scroll"):
            # Cuộn riêng Tổng quan; luôn chừa chỗ cho bảng và phân trang.
            self.overview_scroll.setFixedHeight(min(TOKENS["overview_max_height"], TOKENS["overview_min_height"] + max(0, self.height() - TOKENS["overview_height_base"])))
        if hasattr(self, "alert_list"):
            self._resize_alert_rows()
            QTimer.singleShot(0, self._resize_alert_rows)

    def _connect_backend_signals(self) -> None:
        self.backend.device_updated.connect(self.on_device_updated)
        self.backend.alert_raised.connect(self.on_alert_raised)
        self.backend.diagnosis_changed.connect(self.on_diagnosis_changed)
        self.backend.ping_result.connect(self.on_ping_result)
        self.backend.connection_changed.connect(self.on_connection_changed)
        self.backend.measurement_changed.connect(self.on_measurement_changed)
        self.backend.devices_refreshed.connect(self.schedule_devices)
        self.backend.network_refresh_changed.connect(self.on_network_refresh_changed)
        self.backend.scan_progress_changed.connect(self.on_scan_progress_changed)
        self.backend.service_status_changed.connect(self.on_service_status)
        self.backend.report_finished.connect(self.on_report_finished)
        self.backend.utility_finished.connect(self.on_wifi_finished)
        self.backend.traceroute_done.connect(self.on_traceroute_finished)

    @Slot()
    def request_network_refresh(self) -> None:
        if self.backend.get_alert_context()["mode"] == "simulation":
            self._start_network_task("scenario", lambda progress: self.backend.refresh_network())
            return
        try:
            self.backend.refresh_network()
            self.on_network_refresh_changed(self.backend.get_refresh_status())
        except Exception as exc:
            self.on_network_refresh_changed({
                "running": False,
                "message": f"Không thể làm mới mạng: {exc}",
                "errors": [str(exc)],
            })

    @Slot(object)
    def on_network_refresh_changed(self, status: dict) -> None:
        request_id = status.get("request_id", self._network_refresh_request_id)
        if request_id < self._network_refresh_request_id:
            return  # Qt có thể còn đang giao signal của lượt làm mới trước.
        self._network_refresh_request_id = request_id
        running = bool(status.get("running"))
        began = running and not self._network_refresh_running
        self._network_refresh_running = running
        self.refresh_action.setEnabled(not running)
        self.refresh_action.setText("Đang làm mới…" if running else "Làm mới mạng")
        message = status.get("message", "")
        self.refresh_status_label.setText(message)
        self.refresh_status_label.setVisible(bool(message))
        tone = "pending" if running else "danger" if status.get("errors") else "success"
        self.refresh_status_label.setStyleSheet(badge_stylesheet(tone, compact=True))
        if not running and hasattr(self, "device_table"):
            self.refresh_devices()
            if request_id:
                from core.interfaces import get_warnings
                self._set_environment_warnings(get_warnings())
        if began:
            self._latest_diagnosis = None
            self._measurements = {}
            self.refresh_devices()
            self.refresh_diagnosis()

    def _init_devices_tab(self) -> None:
        layout = QVBoxLayout(self.devices_tab)
        layout.setContentsMargins(TOKENS["page_margin"], TOKENS["page_top"], TOKENS["page_margin"], TOKENS["page_top"])
        layout.setSpacing(TOKENS["space_6"])
        self.overview_scroll = QScrollArea()
        self.overview_scroll.setObjectName("overviewScroll")
        self.overview_scroll.setFrameShape(QFrame.NoFrame)
        self.overview_scroll.setWidgetResizable(True)
        self.overview_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.overview_scroll.setWidget(self.network_overview)
        self.overview_scroll.setFixedHeight(TOKENS["overview_min_height"])
        layout.addWidget(self.overview_scroll)
        options = QHBoxLayout()
        for button in (self.refresh_action, self.trust_action, self.trust_all_action, self.rename_action):
            options.addWidget(button)
        options.addStretch()
        self.csv_action = QPushButton("Xuất CSV")
        self.csv_action.clicked.connect(self.export_csv)
        options.insertWidget(4, self.csv_action)
        self.device_search = QLineEdit()
        self.device_search.setPlaceholderText("Tìm theo tên, IP, MAC…")
        self.device_search.setMinimumWidth(TOKENS["search_min_width"])
        self.device_search.textChanged.connect(self._search_devices)
        options.addWidget(self.device_search)
        layout.addLayout(options)
        self.setup_banner = QFrame()
        self.setup_banner.setObjectName("setupNotice")
        notice = QHBoxLayout(self.setup_banner)
        notice.setContentsMargins(TOKENS["space_8"], TOKENS["space_4"], TOKENS["space_8"], TOKENS["space_4"])
        notice.addWidget(QLabel("Cảnh báo thiết bị lạ chưa bật."), 1)
        complete = QPushButton("Hoàn tất thiết lập")
        complete.setObjectName("enableAlertsLink")
        complete.clicked.connect(self.finish_setup)
        notice.addWidget(complete)
        layout.addWidget(self.setup_banner)
        self.device_table = DeviceTable()
        self.device_table.setObjectName("deviceTable")
        self.device_table.setColumnCount(len(Col))
        self.device_table.setHorizontalHeaderLabels([
            "THIẾT BỊ", "LOẠI THIẾT BỊ", "TRẠNG THÁI", "THẤY GẦN NHẤT", "TIN CẬY", "",
        ])
        self.device_table.setAlternatingRowColors(True)
        self.device_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.device_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.device_table.cellChanged.connect(self._handle_device_cell_edit)
        self.device_table.itemChanged.connect(self._handle_device_item_changed)
        self.device_table.itemSelectionChanged.connect(self._update_device_selection_actions)
        self._update_device_selection_actions()
        self.device_table.details_requested.connect(self._toggle_device_details)
        self.device_table.configure_columns()
        self.device_table.verticalHeader().setDefaultSectionSize(TOKENS["device_row_height"])
        self.device_table.horizontalHeader().setFixedHeight(TOKENS["device_header_height"])
        self.device_table.setMinimumHeight(TOKENS["device_table_min_height"])
        layout.addWidget(self.device_table, 1)
        pages = QHBoxLayout()
        self.device_page_label = QLabel()
        pages.addWidget(self.device_page_label, 1)
        self.device_previous = QPushButton("Trang trước")
        self.device_next = QPushButton("Trang sau")
        self.device_previous.clicked.connect(lambda: self.change_device_page(-1))
        self.device_next.clicked.connect(lambda: self.change_device_page(1))
        pages.addWidget(self.device_previous)
        pages.addWidget(self.device_next)
        self.device_footer = QWidget()
        self.device_footer.setObjectName("deviceFooter")
        self.device_footer.setLayout(pages)
        pages.setContentsMargins(TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"], TOKENS["space_0"])
        layout.addWidget(self.device_footer)

    def _filter_stat_card(self, key, checked):
        self._device_filter = key if checked else None
        for card_key, card in self._stat_cards.items():
            card.setChecked(card_key == self._device_filter)
        self._device_offset = 0
        self.refresh_devices()

    def _search_devices(self):
        self._device_offset = 0
        self.refresh_devices()

    def _matches_device_filter(self, device, status):
        query = self.device_search.text().strip().casefold()
        text = " ".join((device_title(device), device.name, device.hostname, device.ip, device.mac,
                         device.vendor, device.manufacturer)).casefold()
        if query and query not in text:
            return False
        return (self._device_filter in (None, "total")
                or self._device_filter == "online" and status == "Online"
                or self._device_filter == "pending" and status.startswith("Chưa xác minh")
                or self._device_filter == "untrusted" and not device.trusted)

    def _update_device_selection_actions(self) -> None:
        rows = {index.row() for index in self.device_table.selectedIndexes()
                if self._row_to_device(index.row()) is not None}
        enabled = len(rows) == 1
        self.trust_action.setEnabled(enabled)
        self.rename_action.setEnabled(enabled)

    def change_device_page(self, direction):
        if self.device_table.state() == QAbstractItemView.EditingState:
            self.device_table.setFocus()  # Chốt editor trước khi đổi trang.
        self._device_offset = max(0, self._device_offset + direction * self._device_page_size)
        self.refresh_devices()
        self.device_table.scrollToTop()

    def _reindex_device_rows(self) -> None:
        self._device_rows = {}
        for row in range(self.device_table.rowCount()):
            item = self.device_table.item(row, Col.NAME)
            if item and item.data(Qt.UserRole):
                self._device_rows[item.data(Qt.UserRole)] = row

    def _order_device_rows(self, devices) -> None:
        macs = [device.mac for device in devices]
        if list(self._device_rows) == macs:
            return
        table = self.device_table
        for priority, mac in enumerate(macs):
            table.item(self._device_rows[mac], Col.NAME).priority = priority * 2
        detail_row = self._detail_row()
        if detail_row >= 0:
            # Chi tiết đi cùng thiết bị, giữ widget và nội dung đang tương tác.
            table.item(detail_row, Col.NAME).priority = macs.index(self._expanded_device_mac) * 2 + 1
        table.clearSpans()
        table.sortItems(Col.NAME, Qt.AscendingOrder)
        self._reindex_device_rows()
        for row in range(table.rowCount()):
            table.setRowHeight(row, TOKENS["device_row_height"])
        detail_row = self._detail_row()
        if detail_row >= 0:
            table.setSpan(detail_row, 0, 1, len(Col))

    def _detail_row(self) -> int:
        if self._device_detail_widget is not None:
            for row in range(self.device_table.rowCount()):
                if self.device_table.cellWidget(row, 0) is self._device_detail_widget:
                    return row
        return -1

    def _remove_detail_row(self) -> None:
        row = self._detail_row()
        if row >= 0:
            self.device_table.removeRow(row)
        self._device_detail_widget = None
        self._reindex_device_rows()

    def _sync_device_details(self) -> None:
        mac = self._expanded_device_mac
        if mac not in self._device_rows:
            self._remove_detail_row()
        else:
            row = self._device_rows[mac] + 1
            if self._detail_row() != row:
                self._remove_detail_row()
                row = self._device_rows[mac] + 1
                self.device_table.insertRow(row)
                placeholder = _DeviceOrderItem()
                placeholder.setFlags(Qt.NoItemFlags)
                self.device_table.setItem(row, 0, placeholder)
                self.device_table.setSpan(row, 0, 1, len(Col))
                self._device_detail_widget = DeviceDetailsWidget(self._device_cache[mac])
                self._device_detail_widget.history_requested.connect(lambda mac=mac: self._show_device_history(mac))
                self._device_detail_widget.gateway_requested.connect(lambda mac=mac: self._accept_device_gateway(mac))
                self._device_detail_widget.height_changed.connect(self._resize_device_detail_row)
                self._device_detail_widget.edit_note_requested.connect(lambda mac=mac: self._edit_device_note(mac))
                self.device_table.setCellWidget(row, 0, self._device_detail_widget)
                self._reindex_device_rows()
            else:
                self._device_detail_widget.update_device(self._device_cache[mac])
            device = self._device_cache[mac]
            try:
                events = self.backend.get_device_history(mac, 24)
            except Exception:
                events = []
            self._device_detail_widget.update_context(events, device.ip == self.backend.get_connection_status().get("gateway"))
            self.device_table.setRowHeight(row, self._device_detail_widget.sizeHint().height() + 2)
        for device_mac, row in self._device_rows.items():
            button = self.device_table.cellWidget(row, Col.EXPAND)
            expanded = device_mac == mac
            button.setText("▾" if expanded else "▸")
            action = "Đóng" if expanded else "Mở"
            button.setAccessibleName(f"{action} chi tiết {device_title(self._device_cache[device_mac])}")
            button.setToolTip(f"{action} chi tiết thiết bị (Enter / Space)")

    def _toggle_device_details(self, mac: str) -> None:
        if mac not in self._device_rows:
            return
        table = self.device_table
        scroll = table.verticalScrollBar().value()
        self._refreshing = True
        table.setUpdatesEnabled(False)
        try:
            self._remove_detail_row()
            self._expanded_device_mac = None if self._expanded_device_mac == mac else mac
            self._sync_device_details()
            table.setCurrentCell(self._device_rows[mac], Col.EXPAND)
            table.verticalScrollBar().setValue(scroll)
            if self._expanded_device_mac:
                self._scroll_to_device_details(mac)
                QTimer.singleShot(0, lambda mac=mac: self._scroll_to_device_details(mac))
        finally:
            self._refreshing = False
            table.setUpdatesEnabled(True)

    def _resize_device_detail_row(self) -> None:
        row = self._detail_row()
        if row >= 0:
            self.device_table.setRowHeight(row, self._device_detail_widget.sizeHint().height() + TOKENS["space_2"])

    def _edit_device_note(self, mac: str) -> None:
        if mac in self._device_rows:
            self.device_table.setCurrentCell(self._device_rows[mac], Col.NAME)
            self.rename_selected_device()

    def _scroll_to_device_details(self, mac: str) -> None:
        if self._expanded_device_mac != mac or mac not in self._device_rows:
            return
        table = self.device_table
        table.doItemsLayout()
        row = self._device_rows[mac]
        parent = table.item(row, Col.NAME)
        combined = table.rowHeight(row) + table.rowHeight(row + 1)
        if combined > table.viewport().height():
            table.scrollToItem(parent, QAbstractItemView.PositionAtTop)
        else:
            top = table.rowViewportPosition(row)
            bottom = top + combined
            if top < 0:
                table.verticalScrollBar().setValue(table.verticalScrollBar().value() + top)
            elif bottom > table.viewport().height():
                table.verticalScrollBar().setValue(table.verticalScrollBar().value() + bottom - table.viewport().height())

    def _create_vpn_strip(self) -> QLabel:
        strip = QLabel()
        strip.setObjectName("vpnStrip")
        strip.setTextFormat(Qt.PlainText)
        strip.setWordWrap(False)
        strip.hide()
        self._vpn_strips.append(strip)
        return strip

    def _set_environment_warnings(self, warnings: list[str]) -> None:
        self._environment_warnings = list(warnings)
        other = [warning for warning in warnings if "vpn" not in warning.casefold()]
        self.environment_label.setText("\n".join(other))
        self.environment_label.setVisible(bool(other))
        vpn = [warning for warning in warnings if "vpn" in warning.casefold()]
        for strip in self._vpn_strips:
            strip.setText("VPN đang bật: kết quả ping/traceroute có thể sai" if vpn else "")
            strip.setToolTip("\n".join(vpn))
            strip.setVisible(bool(vpn))

    def _init_alerts_tab(self) -> None:
        layout = QVBoxLayout(self.alerts_tab)
        layout.setContentsMargins(TOKENS["page_margin"], TOKENS["page_top"], TOKENS["page_margin"], TOKENS["page_top"])
        filters = QHBoxLayout()
        self.alert_search = QLineEdit()
        self.alert_search.setPlaceholderText("Tìm cảnh báo")
        self.alert_search.returnPressed.connect(lambda: self.change_alert_page(0, reset=True))
        filters.addWidget(self.alert_search, 1)
        self.alert_scope_label = QLabel()
        self.alert_scope_label.setObjectName("subtitle")
        filters.addWidget(self.alert_scope_label)
        self.acknowledge_alert_button = QPushButton("Đánh dấu đã xử lý")
        self.acknowledge_alert_button.clicked.connect(self.acknowledge_selected_alert)
        filters.addWidget(self.acknowledge_alert_button)
        layout.addLayout(filters)
        self._alert_offset = 0
        self.alert_banner = QLabel("Chưa có cảnh báo")
        self.alert_banner.setObjectName("emptyState")
        self.alert_banner.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.alert_banner)
        self.alert_list = QListWidget()
        self.alert_list.setObjectName("alertList")
        self.alert_list.setWordWrap(True)
        self.alert_list.itemSelectionChanged.connect(self._sync_alert_selection)
        layout.addWidget(self.alert_list, 1)
        pages = QHBoxLayout()
        self.alert_page_label = QLabel()
        pages.addWidget(self.alert_page_label, 1)
        previous = QPushButton("Trước")
        previous.clicked.connect(lambda: self.change_alert_page(-100))
        following = QPushButton("Sau")
        following.clicked.connect(lambda: self.change_alert_page(100))
        pages.addWidget(previous)
        pages.addWidget(following)
        layout.addLayout(pages)

    def _init_diagnosis_tab(self) -> None:
        layout = QVBoxLayout(self.diagnosis_tab)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)
        layout.addWidget(self._create_vpn_strip())
        self.diagnosis_status = QFrame()
        self.diagnosis_status.setObjectName("diagnosisStatus")
        top = QHBoxLayout(self.diagnosis_status)
        top.setContentsMargins(10, 8, 10, 8)
        top.setSpacing(8)
        self.verdict_label = QLabel("Đang chờ dữ liệu...")
        self.verdict_label.setStyleSheet(badge_stylesheet("pending", compact=True))
        self.verdict_label.setWordWrap(True)
        self.verdict_label.setMaximumWidth(180)
        top.addWidget(self.verdict_label)
        self.diagnosis_text = QLabel("Chưa có kết quả chẩn đoán.")
        self.diagnosis_text.setTextFormat(Qt.PlainText)
        self.diagnosis_text.setWordWrap(True)
        self.diagnosis_text.setObjectName("diagnosisText")
        self.diagnosis_text.setMaximumHeight(34)
        self.diagnosis_text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.diagnosis_text.setStyleSheet("font-size: 11px;")
        top.addWidget(self.diagnosis_text, 1)
        self.diagnosis_details_button = QPushButton("Xem chi tiết lỗi")
        self.diagnosis_details_button.setObjectName("diagnosisDetails")
        self.diagnosis_details_button.clicked.connect(self.show_diagnosis_details)
        top.addWidget(self.diagnosis_details_button)
        timeout_label = QLabel("Thời gian chờ")
        timeout_label.setStyleSheet("font-size: 11px;")
        top.addWidget(timeout_label)
        self.quick_timeout = QSpinBox()
        self.quick_timeout.setProperty("chevronArrows", True)
        self.quick_timeout.setRange(100, 2500)
        self.quick_timeout.setValue(800)
        self.quick_timeout.setSuffix(" ms")
        self.quick_timeout.setToolTip("Thời hạn mỗi bước; toàn lượt tối đa 3,5 giây (mặc định khoảng 3,2 giây).")
        self.quick_timeout.setAccessibleName("Thời hạn mỗi bước kiểm tra")
        top.addWidget(self.quick_timeout)
        self.quick_check_button = QPushButton("Kiểm tra nhanh")
        self.quick_check_button.setProperty("primary", True)
        self.quick_check_button.clicked.connect(self.run_quick_check)
        top.addWidget(self.quick_check_button)
        layout.addWidget(self.diagnosis_status)
        self.diagnosis_tab.setStyleSheet(f"""
            QFrame#diagnosisStatus {{ background: white; border: 1px solid {TOKENS['border']}; border-radius: 6px; }}
            QFrame#diagnosisStatus[tone="danger"] {{ border-color: #fecaca; }}
            QFrame#diagnosisStatus QPushButton {{ font-size: 11px; padding: 5px 8px; }}
            QPushButton#diagnosisDetails {{ border: none; color: {TOKENS['accent']}; text-decoration: underline; font-weight: 400; }}
            QFrame#diagnosisStatus QSpinBox {{ font-size: 11px; padding: 4px 20px 4px 8px; }}
            QTabWidget#chartTabs::pane {{ background: white; border: 1px solid {TOKENS['border']}; border-radius: 6px; }}
        """)
        self.measurement_cards_panel = QWidget()
        cards = QHBoxLayout(self.measurement_cards_panel)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(8)
        self.measurement_cards = {}
        for key, name in (("router", "Router"), ("isp", "Hop sau gateway"), ("external", "Internet"),
                          ("dns", "DNS"), ("web", "Web/HTTPS")):
            card = MeasurementCard(name)
            self.measurement_cards[key] = card
            cards.addWidget(card, 1)
        layout.addWidget(self.measurement_cards_panel)

        self.chart_tabs = QTabWidget()
        self.chart_tabs.setObjectName("chartTabs")
        self.chart_tabs.tabBar().setFixedHeight(TOKENS["chart_tab_height"])
        self.chart_tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        chart_controls = QWidget()
        controls = QHBoxLayout(chart_controls)
        controls.setContentsMargins(0, 0, 6, 0)
        controls.setSpacing(6)
        range_label = QLabel("Khoảng xem")
        range_label.setStyleSheet("font-size: 11px;")
        controls.addWidget(range_label)
        self.history_range = QComboBox()
        for title, minutes in (("Vừa khít dữ liệu", None), ("1 phút", 1), ("5 phút", 5), ("30 phút", 30)):
            self.history_range.addItem(title, minutes)
        self.history_range.setAccessibleName("Khoảng xem biểu đồ")
        self.history_range.setStyleSheet("font-size: 11px; padding: 3px 22px 3px 6px;")
        self.history_range.currentIndexChanged.connect(lambda _: self.refresh_diagnosis())
        controls.addWidget(self.history_range)
        self.expand_charts_button = QPushButton("Phóng to biểu đồ")
        self.expand_charts_button.setCheckable(True)
        self.expand_charts_button.setStyleSheet("font-size: 11px; padding: 3px 8px;")
        self.expand_charts_button.toggled.connect(self._expand_diagnosis_charts)
        controls.addWidget(self.expand_charts_button)
        self.chart_tabs.setCornerWidget(chart_controls, Qt.TopRightCorner)

        self.rtt_scroll = QScrollArea()
        self.rtt_scroll.setFrameShape(QFrame.NoFrame)
        self.rtt_scroll.setWidgetResizable(True)
        self.rtt_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rtt_content = QWidget()
        rtt_content.setStyleSheet("background: white;")
        rtt_layout = QVBoxLayout(rtt_content)
        rtt_layout.setContentsMargins(8, 4, 8, 4)
        rtt_layout.setSpacing(2)
        self.plot_hover_label = QLabel("Rê chuột lên biểu đồ để xem giá trị tại từng thời điểm.")
        self.plot_hover_label.setStyleSheet(f"font-size: 11px; color: {TOKENS['secondary']};")
        self.plot_hover_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        rtt_layout.addWidget(self.plot_hover_label)
        self.diagnosis_plot = PlotWidget()
        self.internet_plot = PlotWidget()
        self.plot_summaries = {}
        self.plot_titles = []
        for title, plot, keys in (("Mạng nội bộ (ms)", self.diagnosis_plot, ("router", "isp")),
                                  ("Internet (ms)", self.internet_plot, ("external",))):
            heading = QHBoxLayout()
            label = QLabel(title)
            self.plot_titles.append(label)
            label.setStyleSheet("font-size: 11px; font-weight: 600;")
            heading.addWidget(label)
            for key in keys:
                summary = QLabel()
                summary.setStyleSheet(f"font-size: 10px; color: {CHART_COLORS[key]};")
                summary.setTextFormat(Qt.PlainText)
                summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                summary.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.plot_summaries[key] = summary
                heading.addWidget(summary, 1)
            rtt_layout.addLayout(heading)
            rtt_layout.addWidget(plot, 1)
            if PlotWidget is not QWidget:
                plot.hovered.connect(self.plot_hover_label.setText)
        self.rtt_scroll.setWidget(rtt_content)
        self.loss_plot = PlotWidget(kind="loss") if PlotWidget is not QWidget else QWidget()
        self.chart_tabs.addTab(self.rtt_scroll, "Lịch sử RTT")
        self.chart_tabs.addTab(self.loss_plot, "Mất gói")
        self.trace_panel = TracePanel(self.trace_route)
        self.wifi_panel = WifiPanel(self.show_wifi)
        self.chart_tabs.addTab(self.trace_panel, "Traceroute")
        self.chart_tabs.addTab(self.wifi_panel, "Wi-Fi")
        self.chart_tabs.setTabToolTip(0, "Hai biểu đồ RTT riêng · Khoảng trống là mẫu không có phản hồi")
        layout.addWidget(self.chart_tabs, 1)
        self._curves, self._loss_curves = {}, {}
        if PlotWidget is not QWidget:
            self.loss_plot.addLegend(colCount=3, offset=(TOKENS["space_10"], TOKENS["space_6"]), labelTextColor=TOKENS["value"], brush=QColor(TOKENS["legend_surface"]))
            for target, label in (("router", "Router"), ("isp", "Hop sau gateway"), ("external", "Đích ngoài")):
                color = CHART_COLORS[target]
                pen = mkPen(color, width=1.6, style=Qt.DashLine if target == "isp" else Qt.SolidLine)
                plot = self.internet_plot if target == "external" else self.diagnosis_plot
                self._curves[target] = plot.plot([], [], pen=pen, name=label, connect="finite")
                self._loss_curves[target] = self.loss_plot.plot([], [], pen=pen, name=label, connect="finite")
            self.loss_plot.setYRange(0, 100, padding=0)

    def _expand_diagnosis_charts(self, expanded):
        self.measurement_cards_panel.setVisible(not expanded)
        self.expand_charts_button.setText("Thu gọn biểu đồ" if expanded else "Phóng to biểu đồ")

    def show_diagnosis_details(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Chi tiết chẩn đoán mạng")
        dialog.resize(680, 420)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(self.verdict_label.text() + "\n" + self.diagnosis_text.toolTip() + "\n\n"
                          + "\n\n".join(card.toolTip() for card in self.measurement_cards.values()))
        layout.addWidget(text)
        close = QPushButton("Đóng")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        dialog.exec()

    def _init_report_tab(self) -> None:
        self.report_tab.setObjectName("reportPage")
        self.report_tab.setStyleSheet(report_stylesheet())
        layout = QVBoxLayout(self.report_tab)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(self._create_vpn_strip())
        self.report_toolbar = QWidget()
        toolbar = ReportFlowLayout(self.report_toolbar)
        date_fields = QWidget()
        dates = QHBoxLayout(date_fields)
        dates.setContentsMargins(0, 0, 0, 0)
        dates.setSpacing(8)
        initial = QDateTime.fromString(now().isoformat(timespec="seconds") + "+07:00", Qt.ISODate)
        self.start_time = QDateTimeEdit(initial.addSecs(-3600))
        self.end_time = QDateTimeEdit(initial)
        for name, editor in (("Từ:", self.start_time), ("Đến:", self.end_time)):
            editor.setProperty("chevronArrows", True)
            editor.setTimeZone(QTimeZone(7*3600))
            editor.setDisplayFormat("dd/MM/yyyy HH:mm")
            editor.setFixedSize(184, 36)
            dates.addWidget(QLabel(name))
            dates.addWidget(editor)
        toolbar.addWidget(date_fields)
        quick_group = QWidget()
        quick = QHBoxLayout(quick_group)
        quick.setContentsMargins(0, 0, 0, 0)
        quick.setSpacing(12)
        separator = QFrame()
        separator.setFrameShape(QFrame.VLine)
        separator.setFixedHeight(24)
        quick.addWidget(separator)
        ranges = QFrame()
        ranges.setObjectName("reportRanges")
        ranges_layout = QHBoxLayout(ranges)
        ranges_layout.setContentsMargins(1, 1, 1, 1)
        ranges_layout.setSpacing(0)
        self.report_range_buttons = {}
        for days, label in ((1, "24 giờ"), (7, "7 ngày"), (31, "31 ngày")):
            button = QPushButton(label)
            button.setFixedHeight(32)
            button.clicked.connect(lambda checked=False, days=days: self._set_report_days(days))
            ranges_layout.addWidget(button)
            self.report_range_buttons[days] = button
        quick.addWidget(ranges)
        self.report_follow_simulation = QCheckBox("Theo phiên mô phỏng")
        self.report_follow_simulation.setChecked(True)
        self.report_follow_simulation.hide()
        self.report_follow_simulation.toggled.connect(lambda: self._sync_simulation_mode())
        quick.addWidget(self.report_follow_simulation)
        toolbar.addWidget(quick_group)
        actions_group = QWidget()
        actions = QHBoxLayout(actions_group)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.export_btn = QPushButton("Xuất PDF")
        self.export_btn.setObjectName("reportExport")
        self.export_btn.setIcon(download_icon())
        self.export_btn.setFixedHeight(36)
        self.export_btn.setProperty("primary", True)
        self.export_btn.clicked.connect(self.export_report)
        actions.addWidget(self.export_btn)
        self.cancel_export_btn = QPushButton("Hủy xuất")
        self.cancel_export_btn.setObjectName("reportCancel")
        self.cancel_export_btn.setFixedHeight(36)
        self.cancel_export_btn.setEnabled(False)
        self.cancel_export_btn.hide()
        self.cancel_export_btn.clicked.connect(lambda: self.backend.cancel_report())
        actions.addWidget(self.cancel_export_btn)
        toolbar.addWidget(actions_group)
        layout.addWidget(self.report_toolbar)
        self.report_text = ReportStatus()
        self.report_text.setObjectName("subtitle")
        self.report_text.setWordWrap(True)
        self.report_text.hide()
        layout.addWidget(self.report_text)
        self.report_preview = ReportPreview()
        layout.addWidget(self.report_preview, 1)
        self._preview_request = 0
        self._preview_pool = QThreadPool(self)
        self._preview_pool.setMaxThreadCount(1)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._load_report_preview)
        for editor in (self.start_time, self.end_time):
            editor.dateTimeChanged.connect(self._report_range_edited)
            editor.dateTimeChanged.connect(self._schedule_report_preview)
        self.tabs.currentChanged.connect(lambda index: self._schedule_report_preview() if self.tabs.widget(index) is self.report_tab else None)
        self.tabs.currentChanged.connect(self._sync_report_header)

    def _sync_report_header(self, *_):
        active = self.tabs.currentWidget() is self.report_tab
        self.setMinimumWidth(TOKENS["report_min_width"] if active else TOKENS["window_min_width"])
        family = report_font_family()
        self.tabs.set_report_header(active, family)
        self.report_brand_icon.setVisible(active)
        brand = self.tabs.cornerWidget(Qt.TopLeftCorner).findChild(QLabel, "brand")
        brand.setStyleSheet(f"font-family: '{family}'; font-size: 17px; font-weight: 600; padding: 0;" if active else "")

    def _set_report_days(self, days):
        if self.backend.get_alert_context()["mode"] == "simulation":
            self.report_follow_simulation.setChecked(False)
        end = QDateTime.fromString(now().isoformat(timespec="seconds") + "+07:00", Qt.ISODate)
        self.start_time.blockSignals(True)
        self.end_time.blockSignals(True)
        self.end_time.setDateTime(end)
        self.start_time.setDateTime(end.addDays(-days))
        self.start_time.blockSignals(False)
        self.end_time.blockSignals(False)
        self._schedule_report_preview()

    def _report_range_edited(self):
        if self.backend.get_alert_context()["mode"] == "simulation":
            self.report_follow_simulation.setChecked(False)

    def _align_simulation_report_range(self, summary=None):
        if not self.report_follow_simulation.isChecked():
            return
        summary = summary or self.backend.get_simulation_summary()
        if not summary:
            return
        started = QDateTime.fromString(summary["started"] + "+07:00", Qt.ISODateWithMs)
        end = QDateTime.fromString(now().isoformat() + "+07:00", Qt.ISODateWithMs).addMSecs(1)
        for editor, value in ((self.start_time, started), (self.end_time, end)):
            editor.blockSignals(True)
            editor.setDateTime(value)
            editor.blockSignals(False)

    def _schedule_report_preview(self, *, show_loading=True):
        self._preview_request += 1
        if self._is_exiting or (self._network_task_running and self._network_task_kind in {"simulation", "scenario"}):
            return
        if self.tabs.currentWidget() is self.report_tab:
            if show_loading:
                self.report_preview.empty.setText("Đang tải xem trước…")
                self.report_preview.empty.show()
                self.report_preview.content.hide()
            self._preview_timer.start(150)

    def _load_report_preview(self):
        if self._is_exiting or (self._network_task_running and self._network_task_kind in {"simulation", "scenario"}):
            return
        self._preview_context = self.backend.get_alert_context()
        job = PreviewJob(self._preview_request, self._preview_context.get("network_id"),
                         self.start_time.dateTime().toPython(), self.end_time.dateTime().toPython())
        job.signals.ready.connect(self._on_report_preview)
        self._preview_job = job
        self._preview_pool.start(job)

    @Slot(int, object)
    def _on_report_preview(self, request, data):
        if request == self._preview_request and self._preview_context == self.backend.get_alert_context():
            self.report_preview.set_data(data)

    def _open_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason):
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._open_from_tray()

    def _exit_from_tray(self):
        self._is_exiting = True
        if self.close():
            QApplication.instance().quit()

    def closeEvent(self, event):
        self._is_exiting = True
        self._simulation_timer.stop()
        self._pending_network_action = None
        if self._network_task_running:
            self._network_task_cancel.set()
            self._close_after_task = True
            event.ignore()
            return
        self._network_task_request += 1
        self.notifications.close_all()
        self._alert_refresh_timer.stop()
        self.tray_icon.hide()
        self._preview_timer.stop()
        self._preview_request += 1
        self._preview_pool.waitForDone(3000)
        super().closeEvent(event)

    def schedule_devices(self):
        if not self._device_timer.isActive():
            self._device_timer.start(75)

    def refresh_devices(self) -> None:
        if self.device_table.state() == QAbstractItemView.EditingState:
            self._device_timer.start(250)
            return
        try:
            devices = self.backend.list_devices()
            statuses = [self.backend.get_device_status(device) for device in devices]
        except Exception as exc:
            self.statusBar().showMessage(f"Không tải được thiết bị: {exc}", 15000)
            return
        all_devices, all_statuses = devices, statuses
        visible = [(device, status) for device, status in zip(devices, statuses) if self._matches_device_filter(device, status)]
        visible.sort(key=lambda pair: (not pair[0].trusted, {"Online": 0, "Offline": 1}.get(pair[1], 2)))
        devices, statuses = [pair[0] for pair in visible], [pair[1] for pair in visible]
        self._display_connection = self.backend.get_connection_status()
        scroll = self.device_table.verticalScrollBar().value()
        self._refreshing = True
        self.device_table.setUpdatesEnabled(False)
        try:
            self._device_cache = {d.mac: d for d in all_devices}
            self._device_offset = min(self._device_offset, max(0, (len(devices)-1)//self._device_page_size)*self._device_page_size)
            start, end = self._device_offset, self._device_offset + self._device_page_size
            page_devices, page_statuses = devices[start:end], statuses[start:end]
            page_macs = {device.mac for device in page_devices}
            self.device_page_label.setText(f"Hiện {start+1 if devices else 0}–{min(end, len(devices))} / {len(devices)} thiết bị đã biết")
            if self._device_filter or self.device_search.text().strip():
                self.device_page_label.setText(f"Hiện {start+1 if devices else 0}–{min(end, len(devices))} / {len(devices)} thiết bị khớp · Tổng {len(all_devices)} đã biết")
            if devices:
                page = start // self._device_page_size + 1
                pages = (len(devices) + self._device_page_size - 1) // self._device_page_size
                self.device_page_label.setText(self.device_page_label.text() + f" · Trang {page}/{pages}")
            self.device_previous.setEnabled(start > 0)
            self.device_next.setEnabled(end < len(devices))
            if self._expanded_device_mac not in page_macs:
                self._remove_detail_row()
            for row in reversed(range(self.device_table.rowCount())):
                item = self.device_table.item(row, Col.NAME)
                if item and item.data(Qt.UserRole) and item.data(Qt.UserRole) not in page_macs:
                    self.device_table.removeRow(row)
            self._reindex_device_rows()
            for key, value in {"total": len(all_devices), "online": all_statuses.count("Online"),
                               "pending": sum(v.startswith("Chưa xác minh") for v in all_statuses),
                               "untrusted": sum(not d.trusted for d in all_devices)}.items():
                pending_scan = self._is_initial_scan_pending() and key in ("online", "pending")
                self._stat_values[key].setText("…" if pending_scan else str(value))
            for device, status in zip(page_devices, page_statuses):
                row = self._device_rows.get(device.mac)
                if row is None:
                    row = self.device_table.rowCount()
                    self.device_table.insertRow(row)
                    self._device_rows[device.mac] = row
                values = [device_title(device), type_label(device), device_status_label(status),
                          device.last_seen.strftime("%d/%m %H:%M:%S"), ""]
                for column, value in enumerate(values):
                    item = self.device_table.item(row, column)
                    if item is None:
                        item = _DeviceOrderItem() if column == Col.NAME else QTableWidgetItem()
                        if column not in (Col.NAME, Col.TRUSTED):
                            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                        if column == Col.TRUSTED:
                            item.setFlags((item.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
                        self.device_table.setItem(row, column, item)
                    if item.text() != str(value):
                        item.setText(str(value))
                    item.setData(Qt.UserRole, device.mac)
                    item.setToolTip(str(value) + ("\n" + device.identity_evidence if column == Col.TYPE and device.identity_evidence else ""))
                    if column == Col.NAME:
                        item.setData(NOTE_ROLE, bool(device.note))
                        item.setData(ATTENTION_ROLE, "warning" if not device.trusted else None)
                        item.setToolTip(f"{value}\nMAC: {device.mac}\nIP: {device.ip}" + ("\nCó ghi chú" if device.note else ""))
                    if column == Col.TRUSTED:
                        state = Qt.Checked if device.trusted else Qt.Unchecked
                        if item.checkState() != state:
                            item.setCheckState(state)
                if self.device_table.cellWidget(row, Col.EXPAND) is None:
                    button = QPushButton("▸")
                    button.setObjectName("deviceExpander")
                    button.clicked.connect(lambda checked=False, mac=device.mac: self._toggle_device_details(mac))
                    self.device_table.setCellWidget(row, Col.EXPAND, button)
            self._order_device_rows(page_devices)
            self._sync_device_details()
            self.device_table.verticalScrollBar().setValue(scroll)
            try:
                first = self.backend.is_first_run()
                self.setup_banner.setVisible(first)
                self.enable_alerts_link.setVisible(first)
                self.baseline_label.setVisible(not first)
                self.baseline_label.setText("Cảnh báo: đang bật" if not first else "")
                self.baseline_label.setToolTip("Chưa bật cảnh báo thiết bị chưa tin cậy. Kiểm tra danh sách, sau đó chọn Công cụ → Hoàn tất thiết lập." if first else "Đã bật cảnh báo thiết bị chưa tin cậy cho hồ sơ mạng này. MAC/ARP là thông tin quan sát, không xác thực danh tính.")
                self.enable_alerts_link.setToolTip(self.baseline_label.toolTip())
                self._set_connection_status_tone(self.baseline_label, "success")
            except Exception as exc:
                self.enable_alerts_link.hide()
                self.baseline_label.show()
                self.baseline_label.setText("Cảnh báo: chưa rõ")
                self.baseline_label.setToolTip(f"Chưa đọc được trạng thái thiết lập: {exc}")
                self._set_connection_status_tone(self.baseline_label, "pending")
        finally:
            self._refreshing = False
            self.device_table.setUpdatesEnabled(True)
            self._update_device_selection_actions()

    def show_alert_group(self, group_id, context):
        dialog = QDialog(self)
        dialog.setWindowTitle("Chi tiết nhóm cảnh báo")
        dialog.resize(760, 520)

        layout = QVBoxLayout(dialog)
        heading = QLabel()
        layout.addWidget(heading)

        members_list = QListWidget()
        members_list.setWordWrap(True)
        layout.addWidget(members_list)

        controls = QHBoxLayout()
        previous = QPushButton("Trang trước")
        following = QPushButton("Trang sau")
        close_button = QPushButton("Đóng")

        controls.addWidget(previous)
        controls.addWidget(following)
        controls.addStretch()
        controls.addWidget(close_button)
        layout.addLayout(controls)

        offset = 0
        page_size = 100

        def refresh_members():
            members_list.clear()

            try:
                if context != self.backend.get_alert_context():
                    raise ValueError("Hồ sơ mạng đã đổi. Hãy đóng và mở lại chi tiết nhóm.")

                members = self.backend.get_alert_group(
                    group_id,
                    limit=page_size + 1,
                    offset=offset,
                    context=context,
                )

                visible = members[:page_size]

                heading.setText(
                    f"Thiết bị: {offset + 1 if visible else 0}–{offset + len(visible)}"
                )

                for alert in visible:
                    status = (
                        "Đã xử lý"
                        if alert.acknowledged
                        else "Chưa xử lý"
                    )

                    members_list.addItem(
                        f"{alert.ts:%d/%m/%Y %H:%M:%S} | {status}\n"
                        f"{alert.message}\n"
                        f"MAC: {alert.device_mac or '-'}"
                    )

                previous.setEnabled(offset > 0)
                following.setEnabled(len(members) > page_size)

            except Exception as exc:
                heading.setText(str(exc))
                previous.setEnabled(False)
                following.setEnabled(False)

        def move_page(delta):
            nonlocal offset
            offset = max(0, offset + delta)
            refresh_members()

        previous.clicked.connect(
            lambda: move_page(-page_size)
        )

        following.clicked.connect(
            lambda: move_page(page_size)
        )

        close_button.clicked.connect(dialog.accept)

        refresh_members()
        def on_context_changed(_status):
            refresh_members()
        self.backend.connection_changed.connect(on_context_changed)
        try:
            dialog.exec()
        finally:
            self.backend.connection_changed.disconnect(on_context_changed)
            dialog.deleteLater()

    def refresh_alerts(self) -> None:
        context = self.backend.get_alert_context()
        self._sync_notification_context(context)
        if context != self._display_alert_context:
            self.alert_list.clear()
            self._alert_offset = 0
            self.alert_search.clear()
            self.statusBar().clearMessage()
            self._display_alert_context = context
        self.alert_list.clear()
        alerts = []
        error = ""
        if context.get("network_id") is not None:
            try:
                alerts = self.backend.get_alert_cards(limit=100, offset=self._alert_offset, query=self.alert_search.text())
            except Exception as exc:
                error = f"Không tải được cảnh báo: {exc}"
        if context != self.backend.get_alert_context():
            return
        scope = ("Lịch sử: " if context.get("mode") == "history" else "") + (context.get("label") or "Chưa có kết nối")
        self.alert_scope_label.setText(f"{len(alerts)} cảnh báo gần nhất · {scope}")
        self.alert_scope_label.setToolTip(scope)
        self.alert_banner.setText(error or "Chưa có cảnh báo")
        self.alert_banner.setVisible(not alerts)
        self.alert_list.setVisible(bool(alerts))
        self.alert_page_label.setText(f"Hiện {self._alert_offset + 1 if alerts else 0}–{self._alert_offset + len(alerts)}")
        from ui.alert_widgets import AlertGroupRow

        for alert, count in alerts:
            level, _, message = alert_presentation(alert)
            show_group = bool(alert.group_id and (count > 1 or context.get("mode") != "simulation"))

            if show_group:
                message = f"C\u00f3 {count} thi\u1ebft b\u1ecb m\u1edbi"
            item = QListWidgetItem(f"{level} · {alert.ts:%d/%m %H:%M:%S}\n{message}" + (" · Đã xử lý" if alert.acknowledged else ""))
            item.setData(Qt.UserRole, alert.id)
            item.setData(Qt.UserRole + 1, context)
            item.setData(Qt.UserRole + 2, alert.group_id)
            self.alert_list.addItem(item)
            choose = lambda checked, item=item: self._choose_alert(item, checked)

            if show_group:
                card = AlertGroupRow(
                    alert,
                    count,
                    choose,
                    lambda group_id=alert.group_id, context=context:
                        self.show_alert_group(group_id, context),
                )
            else:
                card = AlertRow(alert, choose)
            self.alert_list.setItemWidget(item, card)
            item.setSizeHint(card.fitting_size(max(1, self.alert_list.viewport().width() - TOKENS["space_8"])))
        self._sync_alert_selection()

    def _resize_alert_rows(self):
        for row in range(self.alert_list.count()):
            item = self.alert_list.item(row)
            card = self.alert_list.itemWidget(item)
            if card:
                item.setSizeHint(card.fitting_size(max(1, self.alert_list.viewport().width() - TOKENS["space_8"])))

    def _choose_alert(self, item, checked):
        if checked:
            self.alert_list.setCurrentItem(item)
            item.setSelected(True)
        else:
            self.alert_list.clearSelection()

    def _sync_alert_selection(self):
        selected = self.alert_list.selectedItems()
        self.acknowledge_alert_button.setEnabled(bool(selected))
        for row in range(self.alert_list.count()):
            item = self.alert_list.item(row)
            card = self.alert_list.itemWidget(item)
            if card:
                card.set_selected(item.isSelected())

    def change_alert_page(self, delta, reset=False):
        self._alert_offset = 0 if reset else max(0, self._alert_offset+delta)
        self.refresh_alerts()

    def acknowledge_selected_alert(self):
        item = self.alert_list.currentItem()

        if not item or not item.data(Qt.UserRole):
            return

        try:
            context = item.data(Qt.UserRole + 1)
            group_id = item.data(Qt.UserRole + 2)

            if group_id:
                self.backend.acknowledge_alert_group(
                    group_id,
                    context=context,
                )
            else:
                self.backend.acknowledge_alert(
                    item.data(Qt.UserRole),
                    context=context,
                )

            self.notifications.dismiss((context["network_id"], group_id or item.data(Qt.UserRole)))
            self.refresh_alerts()

        except Exception as exc:
            self.refresh_alerts()
            QMessageBox.warning(
                self,
                "NetGuard",
                str(exc),
            )


    def refresh_diagnosis(self) -> None:
        history = {
            target: self.backend.get_ping_history(target, 30)
            for target in ("router", "isp", "external")
        }
        latest = self._latest_diagnosis
        verdict = latest.verdict if latest else "unknown"
        self.verdict_label.setText(verdict_label(verdict) if latest else "Chưa đủ dữ liệu")
        tone = "success" if verdict == "ok" else (
            "danger" if verdict in {"home_issue", "isp_issue", "internet_issue", "dns_issue", "dns_slow", "web_issue"} else "offline"
        )
        self.verdict_label.setStyleSheet(badge_stylesheet(tone, compact=True))
        description = latest.text if latest else "Chưa có kết luận từ bộ chẩn đoán trong phiên hiện tại."
        self.diagnosis_text.setText(description.split(". ", 1)[0])
        self.diagnosis_text.setToolTip(description)
        self.diagnosis_status.setProperty("tone", tone)
        self.diagnosis_status.style().unpolish(self.diagnosis_status)
        self.diagnosis_status.style().polish(self.diagnosis_status)
        results = self._measurements.get("results", {})
        statuses = self._measurements.get("status", {})
        addresses = self._measurements.get("addresses", {})
        external_address = addresses.get("external")
        self.plot_titles[1].setText(f"Internet {external_address} (ms)" if external_address else "Internet (ms)")
        for target in ("router", "isp", "external"):
            result = results.get(target)
            samples = [s for s in history[target] if s.status in {"ok", "timeout"} and (not addresses.get(target) or s.address == addresses.get(target) or not s.address)][-30:]
            loss = sum(sample.loss_pct for sample in samples) / len(samples) if samples else None
            rtt = fmt_ms(result.rtt_ms) if result else "—"
            status = statuses.get(target, "Chưa đo trong phiên")
            if result:
                status = ("Có phản hồi" if result.rtt_ms is not None else "Không có phản hồi") + f" lúc {result.ts:%H:%M:%S}"
            card_tone = "success" if result and result.rtt_ms is not None else "danger" if result else "offline"
            detail = f"Mất gói {loss:.1f}% ({len(samples)} mẫu)" if loss is not None else "Chưa có mẫu mất gói"
            if not result:
                detail = status
            self.measurement_cards[target].set_measurement(
                addresses.get(target) or (result.address if result else ""), rtt,
                status.split(" lúc ", 1)[0], detail, card_tone)

        checks = {step.name: step for step in self._measurements.get("checks", [])}
        for name, target in (("Router", "router"), ("Internet", "external"), ("DNS", "dns"), ("Web/HTTPS", "web")):
            step = checks.get(name)
            if step is None and target in {"router", "external"}:
                continue
            current_ping = results.get(target) if target in {"router", "external"} else None
            if step and current_ping and current_ping.ts > step.ts:
                continue
            card_tone = "success" if step and step.status == "ok" else "danger" if step and step.status == "error" else "offline"
            detail = f"{step.detail} · {step.ts:%H:%M:%S}" if step else "Chưa kiểm tra"
            status = "Thành công" if card_tone == "success" else "Lỗi" if card_tone == "danger" else "Chưa xác định"
            if target in {"router", "external"}:
                status = "Có phản hồi" if card_tone == "success" else "Không phản hồi" if card_tone == "danger" else status
                detail = self.measurement_cards[target].detail_label.text() + " · " + detail
            if target == "web" and card_tone == "danger" and any(code in detail.casefold() for code in ("ssl", "certificate", "chứng chỉ")):
                status = "Lỗi SSL"
            self.measurement_cards[target].set_measurement(
                step.address if step else "", fmt_ms(step.elapsed_ms) if step and step.status != "unknown" else "—",
                status, detail, card_tone)

        if PlotWidget is QWidget:
            self.diagnosis_plot.setVisible(False)
            self.internet_plot.setVisible(False)
            self.loss_plot.setVisible(False)
            return

        stamp = now()
        history_minutes = history_window(history, self.history_range.currentData(), stamp)
        for plot in (self.diagnosis_plot, self.internet_plot, self.loss_plot):
            plot.set_time_window(history_minutes)
        values_by_target, hover_by_target = {}, {}
        has_loss = False
        for target, label, color in [
            ("router", "Router", CHART_COLORS["router"]),
            ("isp", "Hop sau gateway", CHART_COLORS["isp"]),
            ("external", "Internet", CHART_COLORS["external"]),
        ]:
            xx, yy, loss_y = history_series(history.get(target, []), stamp, history_minutes)
            valid = [value for value in yy if math.isfinite(value)]
            values_by_target[target] = valid
            hover_by_target[target] = (label, xx, yy)
            summary = f"TB {sum(valid) / len(valid):.1f} · cao nhất {max(valid):.1f} ms" if valid else "chưa có dữ liệu"
            dash = "┄" if target == "isp" else "━"
            self.plot_summaries[target].setText(f"{dash} {label} · {summary}")
            self.plot_summaries[target].setToolTip(self.plot_summaries[target].text())
            self._curves[target].setData(xx, yy, connect="finite")
            self._loss_curves[target].setData(xx, loss_y, connect="finite")
            has_loss = has_loss or any(math.isfinite(v) for v in loss_y)
        local_values = values_by_target["router"] + values_by_target["isp"]
        self.diagnosis_plot.update_rtt_scale(local_values)
        self.internet_plot.update_rtt_scale(values_by_target["external"])
        self.diagnosis_plot.set_empty(not local_values)
        self.internet_plot.set_empty(not values_by_target["external"])
        self.loss_plot.set_empty(not has_loss)
        self.diagnosis_plot.set_hover_series([hover_by_target["router"], hover_by_target["isp"]], stamp)
        self.internet_plot.set_hover_series([hover_by_target["external"]], stamp)
        if not local_values and not values_by_target["external"]:
            self.plot_hover_label.setText("Chưa có dữ liệu RTT. Đang chờ mẫu đo mới…")
        elif self.plot_hover_label.text().startswith("Chưa có dữ liệu RTT."):
            self.plot_hover_label.setText("Rê chuột lên biểu đồ để xem giá trị tại từng thời điểm.")

    @Slot(object)
    def on_connection_changed(self, status: dict) -> None:
        current = self.backend.get_connection_status()
        if any(current.get(key, False if key == "connected" else "") != value for key, value in status.items()):
            return
        self._sync_notification_context(self.backend.get_alert_context())
        context = (status.get("generation"), status.get("ip"), status.get("connected"))
        if context != self._scan_context:
            self._quick_steps = []
            self._network_task_cancel.set()
            self._scan_context = context
            self._initial_scan_complete = False
        self._measurements = {}
        self._latest_diagnosis = None
        self._device_offset = 0
        self.on_scan_progress_changed(self.backend.get_scan_progress())
        if status.get("connected"):
            connection_summary = (
                f"Card: {status['name']} · IPv4: {status['ip']}/{status['netmask']} · "
                f"Gateway: {status.get('gateway') or 'chưa có'}"
            )
            self.connection_label.setText(
                f"<b style='color:{TOKENS['text']}'>{escape(status['name'])}</b> · "
                f"{escape(status['ip'])} · "
                f"{escape(status.get('gateway') or 'chưa có')}"
            )
        elif self.backend.get_alert_context()["mode"] == "history":
            self.connection_label.setText("Đang xem hồ sơ lịch sử đã chọn; giám sát đang dừng.")
        else:
            self.connection_label.setText("Chưa có kết nối LAN hợp lệ; đang chờ kết nối.")
        self.connection_label.setToolTip(
            connection_summary if status.get("connected") else self.connection_label.text())
        if hasattr(self, "trace_panel"):
            self.trace_panel.set_running(False)
            try:
                self.trace_panel.set_history(read_route_history(self.backend.get_alert_context().get("network_id")))
            except Exception as exc:
                self.trace_panel.status.setText(f"Không đọc được lịch sử: {exc}")
        if hasattr(self, "_preview_timer"):
            self.report_preview.set_data({"pings": {}, "diagnoses": [], "routes": []})
            self._schedule_report_preview()
        self.refresh_alerts()
        if hasattr(self, "diagnosis_plot"):
            self.refresh_diagnosis()
            self.refresh_devices()

    @Slot(object)
    def on_measurement_changed(self, measurements: dict) -> None:
        if self.backend.get_latest_measurements() != measurements:
            return
        self._measurements = measurements
        self.refresh_diagnosis()

    @Slot(object)
    def on_device_updated(self, device: Device) -> None:
        self.schedule_devices()

    @Slot(object)
    def on_alert_raised(self, alert: Alert) -> None:
        context = self.backend.get_alert_context()
        simulation_popup = context["mode"] == "simulation" and alert.kind == "stranger"
        if context["network_id"] is None or (context["mode"] != "live" and not simulation_popup):
            return
        if alert.network_id and alert.network_id != context["network_id"]:
            return
        if self._is_exiting:
            return
        self._sync_notification_context(context)
        # Keep the visible alert list independent of popup throttling.
        if not alert.group_id or not self._alert_refresh_timer.isActive():
            self.refresh_alerts()
        if alert.group_id:
            self._alert_refresh_timer.start(75)
        if context != self.backend.get_alert_context():
            return
        group_id = alert.group_id if alert.level != "danger" else ""
        key = (context["network_id"], group_id or alert.id)
        try:
            # Re-read persisted state before reserving a popup slot, including
            # after startup/rate delays. Processed or purged alerts stay silent.
            target = self.backend.notification_target(alert.id, group_id, context, pending_only=True)
            if not target:
                self.notifications.dismiss(key)
                return
            message = alert.message if simulation_popup else (f"Có {target} thiết bị mới" if group_id else target.message)
            self.statusBar().showMessage(f"Cảnh báo NetGuard: {message}", 10000)
            if key in self.notifications.policy.seen:
                return
            enabled = self.notification_values["notifications_enabled"]
            danger = alert.level == "danger"
            delay = self.notifications.policy.retry_delay(danger, enabled, skip_startup=simulation_popup)
            if delay > 0:
                def deliver():
                    if not self._is_exiting and context == self.backend.get_alert_context():
                        self.on_alert_raised(alert)
                self.notifications.defer(key, delay, deliver)
                return
            if not self.notifications.policy.accept(key, danger, enabled, skip_startup=simulation_popup):
                return
            try:
                self.notifications.show(message, lambda: self.open_notification(alert.id, group_id, context),
                                        self.notification_values["notification_sound"], danger, key=key)
            except Exception:
                self.notifications.policy.release(key)
                raise
        except Exception as exc:
            self.statusBar().showMessage(str(exc), 10000)

    def _sync_notification_context(self, context):
        if context != self._notification_context:
            self.notifications.close_all()
            self._alert_refresh_timer.stop()
            self._notification_context = context

    def open_notification(self, identifier, group_id, context):
        self._open_from_tray()
        self.tabs.setCurrentWidget(self.alerts_tab)
        try:
            target = self.backend.notification_target(identifier, group_id, context)
            if not target:
                raise ValueError("Cảnh báo không còn tồn tại.")
            if group_id:
                self.show_alert_group(group_id, context)
            else:
                dialog = QDialog(self)
                dialog.setWindowTitle("Chi tiết cảnh báo NetGuard")
                layout = QVBoxLayout(dialog)
                label = QLabel(target.message)
                label.setTextFormat(Qt.PlainText)
                label.setWordWrap(True)
                layout.addWidget(label)
                layout.addWidget(QLabel(target.ts.strftime("%d/%m/%Y %H:%M:%S")))
                close = QPushButton("Đóng")
                close.clicked.connect(dialog.accept)
                layout.addWidget(close)
                dialog.resize(500, 200)
                dialog.exec()
        except Exception as exc:
            QMessageBox.warning(self, "NetGuard", str(exc))

    @Slot(object)
    def on_diagnosis_changed(self, diagnosis: Diagnosis) -> None:
        if self.backend.get_latest_diagnosis() != diagnosis:
            return
        self._latest_diagnosis = diagnosis
        if not self._diagnosis_timer.isActive():
            self._diagnosis_timer.start(75)

    @Slot(object)
    def on_ping_result(self, result) -> None:
        pass  # measurement_changed giao một snapshot cho cả chu kỳ.

    def _can_edit_displayed(self):
        if getattr(self, "_display_connection", None) != self.backend.get_connection_status():
            self.statusBar().showMessage("Kết nối đã đổi; chọn lại thiết bị sau khi bảng cập nhật. Chưa lưu vào hồ sơ mới.", 15000)
            self.schedule_devices()
            return False
        return True

    def _handle_device_item_changed(self, item):
        if self._refreshing or item is None:
            return
        if item.column() != Col.TRUSTED:
            return
        if not self._can_edit_displayed():
            return
        checked = item.checkState() == Qt.Checked
        mac = item.data(Qt.UserRole)
        if mac:
            try:
                self.backend.set_trusted(mac, checked)
            except Exception as exc:
                self.statusBar().showMessage(f"Không lưu được tin cậy: {exc}", 15000)
                self.schedule_devices()

    def _handle_device_cell_edit(self, row, col):
        if self._refreshing:
            return
        if col != Col.NAME:
            return
        if not self._can_edit_displayed():
            return
        item = self.device_table.item(row, col)
        if item is None:
            return
        device = self._row_to_device(row)
        if device is None:
            return
        name = self.device_table.item(row, Col.NAME).text().strip()
        note = device.note
        try:
            self.backend.rename(device.mac, name, note)
        except Exception as exc:
            self.statusBar().showMessage(f"Không lưu được thiết bị: {exc}", 15000)
            self.schedule_devices()

    def _row_to_device(self, row_index: int) -> Device | None:
        item = self.device_table.item(row_index, Col.NAME)
        return self._device_cache.get(item.data(Qt.UserRole)) if item else None

    def trust_all_devices(self) -> None:
        if not self._can_edit_displayed():
            return
        if QMessageBox.question(self, "Tin cậy tất cả", "Đánh dấu tin cậy tất cả thiết bị trong hồ sơ mạng hiện tại?") != QMessageBox.Yes:
            return
        try:
            for device in self.backend.list_devices():
                if not device.trusted:
                    self.backend.set_trusted(device.mac, True)
        except Exception as exc:
            QMessageBox.warning(self, "Không lưu được tin cậy", str(exc))
        self.schedule_devices()

    def toggle_selected_trust(self) -> None:
        if not self._can_edit_displayed():
            return
        selected_rows = sorted({index.row() for index in self.device_table.selectedIndexes()})
        if not selected_rows:
            return
        try:
            for row in selected_rows:
                device = self._row_to_device(row)
                if device is not None:
                    self.backend.set_trusted(device.mac, not device.trusted)
        except Exception as exc:
            QMessageBox.warning(self, "Không lưu được tin cậy", str(exc))

    def rename_selected_device(self) -> None:
        if not self._can_edit_displayed():
            return
        row = self.device_table.currentRow()
        if row < 0:
            return
        device = self._row_to_device(row)
        if device is None:
            return
        displayed_connection = self.backend.get_connection_status()
        dialog = DeviceDialog(device, self)
        if dialog.exec() == QDialog.Accepted:
            if self.backend.get_connection_status() != displayed_connection:
                QMessageBox.warning(self, "Thiết bị", "Kết nối đã đổi trong khi mở chi tiết; chọn lại thiết bị ở mạng hiện tại.")
                return
            name, note = dialog.values()
            try:
                self.backend.rename(device.mac, name, note)
                self.backend.set_device_type(device.mac, dialog.type_override())
            except Exception as exc:
                QMessageBox.critical(self, "Không lưu được thiết bị", str(exc))

    def export_report(self) -> None:
        self._align_simulation_report_range()
        start = self.start_time.dateTime().toPython()
        end = self.end_time.dateTime().toPython()
        if end < start:
            QMessageBox.warning(self, "Báo cáo", "Thời gian kết thúc phải sau thời gian bắt đầu.")
            return

        default_path = "netguard_report.pdf"
        save_path, _ = QFileDialog.getSaveFileName(
            self, "Lưu báo cáo PDF", default_path, "PDF Files (*.pdf)",
            options=QFileDialog.DontUseNativeDialog,
        )
        if not save_path:
            return
        try:
            self.backend.export_report_async(start, end, save_path)
            self.export_btn.setEnabled(False)
            self.cancel_export_btn.setEnabled(True)
            self.cancel_export_btn.show()
            self.report_text.setPlainText("Đang tổng hợp dữ liệu và dựng PDF ở nền…")
        except Exception as exc:  # pragma: no cover - UI-level handling
            QMessageBox.critical(self, "Lỗi xuất báo cáo", str(exc))

    def _is_initial_scan_pending(self):
        return (self.backend.get_connection_status().get("connected") is not False
                and self.backend.get_alert_context().get("mode") != "history"
                and not self._initial_scan_complete)

    @Slot(object)
    def on_scan_progress_changed(self, progress):
        if progress != self.backend.get_scan_progress():
            return
        if not progress:
            pending = self._is_initial_scan_pending()
            self.scan_progress_label.setText("Đang quét…" if pending else "")
            self.scan_progress_label.setVisible(pending)
            self.scan_progress_label.setToolTip("Đang chờ lượt quét đầu tiên hoàn tất; chưa kết luận số thiết bị online.")
            return
        total, completed = progress["total_hosts"], progress["completed_hosts"]
        def number(value):
            return f"{value:,}".replace(",", ".")
        complete = bool(progress.get("sweep_complete", completed >= total))
        text = f"Dải {progress['network']}: đã kiểm tra {number(completed)}/{number(total)} địa chỉ trong vòng quét."
        text += " Thiết bị được bổ sung dần; chỉ địa chỉ đã quét mới được tính vắng mặt."
        self.scan_progress_label.setText(f"Đang quét {number(completed)}/{number(total)}")
        self.scan_progress_label.setToolTip(text)
        self.scan_progress_label.setVisible(not complete)
        if complete:
            self._initial_scan_complete = True
        if hasattr(self, "device_table"):
            self.refresh_devices()

    def _sync_status_bar_visibility(self, message):
        self.statusBar().setVisible(bool(message))

    @staticmethod
    def _set_connection_status_tone(label, tone):
        if label.property("tone") != tone:
            label.setProperty("tone", tone)
            label.style().unpolish(label)
            label.style().polish(label)

    @Slot(object)
    def on_service_status(self, status):
        service = status.get("service", "")
        if service == "traceroute" and status.get("error"):
            self.trace_panel.set_running(False)
            self.trace_panel.status.setText(status["error"])
        self._service_statuses[service] = dict(status)
        self._refresh_service_status()
        if status.get("error") and self.backend.get_alert_context()["mode"] != "simulation":
            names = {"arp_listener": "ARP", "arp": "ARP", "scan": "Quét mạng", "traceroute": "Traceroute"}
            self.statusBar().showMessage(f"{names.get(service, service)}: {status['error']} - dữ liệu có thể đã cũ.", 20000)

    def _refresh_service_status(self):
        if self.backend.get_alert_context()["mode"] == "simulation":
            self.service_status_label.setText("Giám sát: mô phỏng")
            self.service_status_label.setToolTip("Đang hiển thị dữ liệu mô phỏng. Giám sát mạng thật tạm dừng cho đến khi thoát mô phỏng.")
            self._set_connection_status_tone(self.service_status_label, "offline")
            self.service_status_label.show()
            return
        if not self._service_statuses:
            self.service_status_label.hide()
            return
        names = {"arp_listener": "ARP", "arp": "ARP", "scan": "Quét mạng", "traceroute": "Traceroute"}
        lines = []
        for key, state in self._service_statuses.items():
            name = names.get(key, key)
            state_text = state.get("error") or ("đang hoạt động" if state.get("running") else "đã dừng")
            lines.append(f"{name}: {state_text}")
        errors = any(state.get("error") for state in self._service_statuses.values())
        observed = (self._service_statuses.get("arp_listener") or self._service_statuses.get("arp")
                    or next(reversed(self._service_statuses.values())))
        name = names.get(observed.get("service"), "Giám sát")
        self.service_status_label.setText("Giám sát: có lỗi" if errors else f"{name}: hoạt động" if observed.get("running") else f"{name}: đã dừng")
        self.service_status_label.setToolTip("\n".join(lines))
        self._set_connection_status_tone(self.service_status_label, "danger" if errors else "success" if observed.get("running") else "offline")
        self.service_status_label.show()

    @Slot(object)
    def on_report_finished(self, result):
        self.export_btn.setEnabled(True)
        self.cancel_export_btn.setEnabled(False)
        self.cancel_export_btn.hide()
        self.report_text.setPlainText(f"Xuất PDF thành công:\n{result['path']}" if result.get("ok") else f"Xuất PDF chưa hoàn tất: {result.get('error', '')}")

    def finish_setup(self):
        devices = self.backend.list_devices()
        if not devices:
            QMessageBox.information(self, "Thiết lập", "Hãy làm mới mạng và kiểm tra danh sách trước.")
            return
        if QMessageBox.question(self, "Bật cảnh báo", f"Đã kiểm tra {len(devices)} thiết bị của mạng hiện tại? Các thiết bị chưa được đánh dấu Tin cậy sẽ được cảnh báo, kể cả thiết bị đã có trong danh sách. MAC không xác thực danh tính.") != QMessageBox.Yes:
            return
        try:
            self.backend.finish_baseline()
            self.refresh_devices()
        except Exception as exc:
            QMessageBox.critical(self, "Thiết lập", str(exc))

    def accept_gateway(self):
        if not self._can_edit_displayed():
            return
        context = self.backend.get_connection_status()
        device = self._row_to_device(self.device_table.currentRow())
        if device and QMessageBox.question(self, "Xác nhận router", f"Bạn đã kiểm tra router thực tế và xác nhận MAC {device.mac}? Thay đổi này cập nhật mốc so sánh gateway của mạng hiện tại.") == QMessageBox.Yes:
            try:
                self.backend.accept_gateway(device.mac, context=context)
                if self._device_detail_widget is not None:
                    self._device_detail_widget.gateway_notice.setText("Đã cập nhật MAC mốc.")
                else:
                    self.statusBar().showMessage("Đã cập nhật mốc MAC router cho mạng hiện tại.", 10000)
            except Exception as exc:
                QMessageBox.critical(self, "Router", str(exc))

    def trace_route(self):
        target = self.trace_panel.target.text().strip()
        if not target:
            self.trace_panel.status.setText("Nhập địa chỉ đích để chạy traceroute.")
            return
        self.trace_panel.set_running(True)
        self.trace_panel.status.setText("Đang traceroute trong nền…")
        try:
            self.backend.run_traceroute(target)
        except Exception as exc:
            self.trace_panel.set_running(False)
            self.trace_panel.status.setText(str(exc))

    @Slot(object)
    def on_traceroute_finished(self, hops):
        self.trace_panel.set_running(False)
        records = list(reversed(self.trace_panel._history))
        records.append({"ts": now(), "hops": hops})
        self.trace_panel.set_history(records)
        self.trace_panel.status.setText(f"Đã đo {len(hops)} hop · {now():%H:%M:%S}")

    @Slot(object)
    def on_wifi_finished(self, result):
        self.wifi_panel.set_result(result)

    def _accept_device_gateway(self, mac):
        if mac in self._device_rows:
            self.device_table.setCurrentCell(self._device_rows[mac], Col.NAME)
            self.accept_gateway()

    def show_presence(self):
        device = self._row_to_device(self.device_table.currentRow())
        if device:
            self._show_device_history(device.mac)

    def _show_device_history(self, mac):
        dialog = QDialog(self)
        dialog.setWindowTitle("Lịch sử thiết bị · 24 giờ")
        dialog.resize(TOKENS["history_dialog_width"], TOKENS["history_dialog_height"])
        layout = QVBoxLayout(dialog)
        table = LightTable(0, 2)
        table.setHorizontalHeaderLabels(["THỜI GIAN", "TRẠNG THÁI QUAN SÁT"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for stamp, online in self.backend.get_device_history(mac, 24):
            row = table.rowCount()
            table.insertRow(row)
            table.setItem(row, 0, QTableWidgetItem(stamp.strftime("%d/%m/%Y %H:%M:%S")))
            table.setItem(row, 1, QTableWidgetItem("Không có dữ liệu" if online is None else "Có phản hồi" if online else "Vắng ARP"))
        layout.addWidget(table)
        dialog.exec()

    def export_csv(self):
        from extras.csv_export import export_devices
        path, _ = QFileDialog.getSaveFileName(self, "Xuất thiết bị", "netguard_devices.csv", "CSV (*.csv)")
        if path:
            try:
                export_devices(self.backend.list_devices(), path)
                self.statusBar().showMessage(f"Đã xuất CSV: {path}", 10000)
            except Exception as exc:
                QMessageBox.warning(self, "CSV", str(exc))

    def show_wifi(self):
        self.wifi_panel.set_running(True)
        self.wifi_panel.status.setText("Đang quét Wi-Fi trong nền…")
        try:
            self.backend.run_wifi_scan()
        except Exception as exc:
            self.wifi_panel.set_running(False)
            self.wifi_panel.status.setText(str(exc))

    def show_settings(self):
        from core.settings import load, save, DEFAULTS
        try:
            values = load()
        except (OSError, ValueError, TypeError):
            values = dict(DEFAULTS)
        dialog = QDialog(self)
        dialog.setWindowTitle("Cài đặt - có hiệu lực sau khi mở lại")
        dialog.resize(TOKENS["settings_dialog_width"], TOKENS["settings_dialog_height"])
        layout = QVBoxLayout(dialog)
        from core import network_mode
        label = QLabel("Chọn card/dải quét và điều chỉnh ngưỡng theo mạng của bạn. Thay đổi có hiệu lực khi mở lại NetGuard. " +
                       ("Quét và nghe ARP bằng Npcap; mỗi phần quét tối đa 1.024 địa chỉ." if network_mode.PACKET_CAPTURE else
                        "Mỗi phần quét tối đa 128 địa chỉ; mạng lớn được quét tiếp ở các phần sau. Giám sát ARP định kỳ, không bắt gói thụ động."))
        label.setWordWrap(True)
        layout.addWidget(label)
        form = QFormLayout()
        editors = {}
        for key, title, low, high, integer in (
            ("scan_interval", "Chu kỳ quét (giây)", 5, 3600, False),
            ("ping_interval", "Chu kỳ ping (giây)", .2, 300, False),
            ("ping_timeout", "Chờ phản hồi ping (giây)", .1, 10, False),
            ("retention_days", "Giữ lịch sử (ngày)", 1, 3650, True),
            ("loss_bad_pct", "Ngưỡng mất gói (%)", 0, 100, False),
            ("router_rtt_ms", "Ngưỡng RTT router (ms)", 1, 1000, False),
            ("external_rtt_ms", "Ngưỡng RTT đích ngoài (ms)", 1, 5000, False)):
            editor = QSpinBox() if integer else QDoubleSpinBox()
            editor.setRange(low, high)
            editor.setValue(values[key])
            if key.endswith("_rtt_ms"):
                editor.setDecimals(1)
            editors[key] = editor
            form.addRow(title, editor)
        for key, title, hint in (
            ("external_target", "Địa chỉ IPv4 đích ngoài", "Ví dụ 1.1.1.1"),
            ("scan_cidr", "Dải quét tùy chọn", "Để trống: toàn subnet; ví dụ 192.168.1.0/24"),
            ("interface_name", "Tên card ưu tiên", "Để trống: tự chọn; ví dụ Wi-Fi hoặc Ethernet"),
            ("network_label", "Nhãn hồ sơ mạng bổ sung", "Dùng nhãn riêng nếu Windows không nhận được hồ sơ mạng")):
            editor = QLineEdit(values[key])
            editor.setPlaceholderText(hint)
            editors[key] = editor
            form.addRow(title, editor)
        for key, title in (("notifications_enabled", "Bật thông báo"),
                           ("notification_sound", "Bật âm báo")):
            editor = QCheckBox()
            editor.setChecked(values[key])
            editors[key] = editor
            form.addRow(title, editor)
        test_button = QPushButton("Gửi thông báo thử")
        def test_notification():
            if editors["notifications_enabled"].isChecked():
                self.notifications.show("Thông báo thử NetGuard", self._open_from_tray,
                                        editors["notification_sound"].isChecked())
            else:
                QMessageBox.information(dialog, "NetGuard", "Thông báo đang tắt.")
        test_button.clicked.connect(test_notification)
        layout.addLayout(form)
        layout.addWidget(test_button)
        button = QPushButton("Lưu cấu hình")
        def store():
            try:
                result = {key: editor.text().strip() if isinstance(editor, QLineEdit) else editor.isChecked() if isinstance(editor, QCheckBox) else editor.value() for key, editor in editors.items()}
                save(result)
                self.notification_values = result
                if not result["notifications_enabled"]:
                    self.notifications.close_all()
                dialog.accept()
            except Exception as exc:
                QMessageBox.warning(dialog, "Cấu hình chưa hợp lệ", str(exc))
        button.clicked.connect(store)
        layout.addWidget(button)
        dialog.exec()

    def backup_database(self):
        path, _ = QFileDialog.getSaveFileName(self, "Sao lưu mạng hiện tại", "netguard_backup.sqlite", "SQLite (*.sqlite)")
        if path:
            try:
                self.backend.backup_database(path)
                self.statusBar().showMessage(f"Đã sao lưu: {path}", 10000)
            except Exception as exc:
                QMessageBox.critical(self, "Sao lưu", str(exc))

    def restore_database(self):
        path, _ = QFileDialog.getOpenFileName(self, "Khôi phục mạng hiện tại", "", "SQLite (*.sqlite *.db)")
        if path and QMessageBox.question(self, "Khôi phục", "Khôi phục sẽ ghi đè dữ liệu trong hồ sơ mạng hiện tại. Bạn có chắc muốn tiếp tục? Ứng dụng sẽ dừng theo dõi và sao lưu dữ liệu hiện tại trước.") == QMessageBox.Yes:
            try:
                self.backend.restore_database(path)
                self.refresh_devices()
                self.refresh_alerts()
            except Exception as exc:
                QMessageBox.critical(self, "Khôi phục", str(exc))

    def select_history(self):
        choices = self.backend.available_profiles()
        selected, ok = QInputDialog.getItem(self, "Hồ sơ mạng", "Chọn hồ sơ lịch sử (dừng theo dõi), hoặc quay lại theo dõi:", ["Theo dõi kết nối hiện tại"] + choices, 0, False)
        if ok:
            try:
                if selected == "Theo dõi kết nối hiện tại":
                    self.backend.start()
                else:
                    self.backend.select_history(selected)
                self.refresh_devices()
                self.refresh_alerts()
                self.refresh_diagnosis()
            except Exception as exc:
                QMessageBox.critical(self, "Hồ sơ mạng", str(exc))

