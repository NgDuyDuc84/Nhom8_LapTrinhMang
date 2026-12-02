"""Bảng màu sáng và thành phần vẽ dùng chung cho NetGuard."""

from string import Template
from pathlib import Path
import math

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap, QFont, QFontMetrics, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QTableWidget, QTabWidget
from ui.device_columns import DeviceColumn as Col

BACKGROUND = "#F4F6FA"
TEXT = "#1E293B"
SECONDARY = "#64748B"
MUTED = "#94A3B8"
ACCENT = "#2563EB"
BORDER = "#E3E8F0"
BADGES = {
    "success": ("#DCFCE7", "#15803D"),
    "pending": ("#FEF3C7", "#B45309"),
    "warning": ("#FFEDD5", "#C2410C"),
    "danger": ("#FEE2E2", "#B91C1C"),
    "offline": ("#F1F5F9", "#64748B"),
}
# Token dùng chung cho QSS, widget, delegate và biểu đồ.
TOKENS = {
    "background": BACKGROUND, "text": TEXT, "secondary": SECONDARY,
    "muted": MUTED, "accent": ACCENT, "border": BORDER,
    "surface": "#FFFFFF", "alternate": "#FAFBFD", "value": "#475569",
    "control_border": "#D5DCE6", "hover": "#F0F5FF", "hover_border": "#B8CCF4",
    "selection": "#E0ECFF", "disabled": "#F1F5F9", "accent_hover": "#1D4ED8",
    "accent_pressed": "#1E40AF", "divider": "#EDF0F5", "header": "#F1F4F9",
    "scrollbar": "#CBD5E1", "warning_border": "#FDE68A",
    "danger_background": BADGES["danger"][0], "success_text": BADGES["success"][1], "danger_text": BADGES["danger"][1],
    "warning_background": BADGES["pending"][0], "warning_text": BADGES["pending"][1],
    "shadow": "#0F0F172A", "legend_surface": "#E6FFFFFF",
    "font_family": "Segoe UI", "font_base": 13, "font_brand": 19,
    "font_title": 22, "font_stat": 24, "font_caption": 12, "font_header": 11,
    "font_diagnosis": 14, "font_badge_large": 16, "font_expander": 20,
    "font_app_points": 10,
    "gear_size": 24, "page_margin": 24, "page_top": 16,
    "device_dialog_width": 640, "device_dialog_height": 520,
    "settings_dialog_width": 640, "settings_dialog_height": 600,
    "window_width": 1024, "window_height": 672,
    "window_min_width": 1000, "window_min_height": 640, "header_height": 64,
    "logo_gap": 32, "device_row_height": 56, "device_header_height": 44,
    "alert_content_inset": 64, "alert_row_extra_height": 52, "alert_min_height": 80, "report_date_width": 220,
    "report_summary_height": 140, "report_route_height": 130,
    "report_text": "#1F2937", "report_secondary": "#5B6472",
    "report_border": "#E5E9F0", "report_header": "#F8FAFC", "report_divider": "#EEF1F5",
    "report_pending_background": "#FEF3C7", "report_pending_text": "#92400E",
    "report_header_height": 48, "report_row_height": 40, "report_radius": 12,
    "report_min_width": 720,
    "tool_row_height": 32,
    "simulation_bar_height": 54, "simulation_count_width": 64,
    "simulation_group_width": 174, "simulation_scenario_width": 204, "simulation_control_height": 34,
    "simulation_button_inner_height": 32, "simulation_paused": "#EAB308",
    "simulation_arrow_up": (Path(__file__).resolve().parent.parent / "assets/icons/chevron-up.svg").as_posix(),
    "simulation_arrow_down": (Path(__file__).resolve().parent.parent / "assets/icons/chevron-down.svg").as_posix(),
    "plot_min_height": 240, "plot_grid_alpha": .15, "chart_tab_height": 28,
    "measurement_row_height": 24, "measurement_header_height": 28,
    "diagnosis_text_max_height": 48,
    "detail_compact_caption_width": 98, "compact_detail_row_height": 36,
    "expander_max_height": 260, "detail_extra_height": 74, "search_min_width": 180,
    "presence_height": 24, "presence_online": BADGES["success"][1],
    "presence_offline": "#475569", "presence_unknown": "#E3E8F0",
    "history_dialog_width": 720, "history_dialog_height": 480,
    "note_max_height": 140, "note_min_height": 32, "note_edit_height": 64,
    "detail_row_height": 48, "detail_row_padding": 8, "detail_action_width": 112, "detail_action_inner_width": 90,
    "detail_caption_width": 235, "note_dot_size": 6,
    "cell_padding": 16, "stat_height": 72, "stat_content_height": 54, "overview_max_height": 148,
    "overview_min_height": 96, "overview_height_base": 640,
    "device_table_min_height": 160, "manufacturer_width": 140, "note_width": 100, "trust_width": 72, "expander_width": 40,
    "radius_card": 10, "radius_banner": 8, "radius_control": 7, "radius_small": 4,
    **{f"space_{n}": n for n in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 16, 18, 20, 24, 32)},
}
CHART_COLORS = {"router": "#1d5fd6", "isp": "#b84f06", "external": "#15753f"}

ATTENTION_ROLE = int(Qt.UserRole) + 10
NOTE_ROLE = int(Qt.UserRole) + 11

STYLESHEET = Template("""
QWidget { color: ${text}; font-family: '${font_family}'; font-size: ${font_base}px; }
QMainWindow, QDialog { background: ${background}; }
QToolTip { background: ${surface}; color: ${text}; border: 1px solid ${border}; padding: ${space_6}px; }
QLabel { background: transparent; }
QLabel#brand { font-size: ${font_brand}px; font-weight: 700; padding: ${space_4}px ${space_16}px ${space_4}px ${space_8}px; }
QLabel#pageTitle { font-size: ${font_title}px; font-weight: 700; }
QLabel#subtitle { color: ${secondary}; }
QLabel#connection { color: ${value}; font-size: ${font_caption}px; padding: ${space_0}px; border: none; }
QLabel#environment { background: ${warning_background}; color: ${warning_text}; padding: ${space_4}px ${space_8}px;
    border: 1px solid ${warning_border}; border-radius: ${radius_banner}px; }
QToolButton#settingsButton { background: transparent; border: none; font-size: ${font_expander}px; padding: ${space_8}px; }
QToolButton#settingsButton::menu-indicator { image: none; }
QToolButton#settingsButton:hover { background: ${hover}; }
QToolButton#settingsButton:pressed { background: ${selection}; }
QFrame#alertRow QLabel#subtitle { color: ${value}; }
QPushButton#restoreMenuAction { color: ${danger_text}; border: none; text-align: left; }
QFrame#setupNotice { background: ${warning_background}; border: 1px solid ${warning_border}; border-radius: ${radius_banner}px; }
QFrame#simulationBanner { background: ${surface}; border: 1px solid ${border}; border-radius: ${radius_banner}px; }
QFrame#simulationBanner QWidget { font-size: ${font_caption}px; }
QLabel#simulationTitle { background: transparent; color: ${text}; border: none; padding: 0; font-weight: 600; }
QLabel#simulationStatus { color: ${secondary}; }
QLabel#simulationState { border: none; border-radius: 4px; }
QLabel#simulationState[state="running"] { background: ${success_text}; }
QLabel#simulationState[state="paused"] { background: ${simulation_paused}; }
QFrame#simulationBanner QPushButton { min-height: ${simulation_button_inner_height}px;
    max-height: ${simulation_button_inner_height}px; padding: 0 ${space_12}px; }
QFrame#simulationBanner QSpinBox { padding: 0 20px 0 ${space_8}px; }
QFrame#simulationBanner QComboBox { padding: 0 26px 0 ${space_8}px; }
QFrame#simulationBanner QSpinBox::up-button, QAbstractSpinBox[chevronArrows="true"]::up-button {
    subcontrol-origin: border; subcontrol-position: top right;
    width: 18px; height: 16px; background: transparent; border: none; margin: 1px 1px 0 0; }
QFrame#simulationBanner QSpinBox::down-button, QAbstractSpinBox[chevronArrows="true"]::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right;
    width: 18px; height: 16px; background: transparent; border: none; margin: 0 1px 1px 0; }
QFrame#simulationBanner QSpinBox::up-button:hover, QFrame#simulationBanner QSpinBox::down-button:hover,
QAbstractSpinBox[chevronArrows="true"]::up-button:hover,
QAbstractSpinBox[chevronArrows="true"]::down-button:hover { background: ${hover}; }
QFrame#simulationBanner QSpinBox::up-arrow, QAbstractSpinBox[chevronArrows="true"]::up-arrow {
    image: url('${simulation_arrow_up}'); width: 8px; height: 6px; }
QFrame#simulationBanner QSpinBox::down-arrow, QAbstractSpinBox[chevronArrows="true"]::down-arrow {
    image: url('${simulation_arrow_down}'); width: 8px; height: 6px; }
QFrame#simulationBanner QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: right;
    width: 24px; background: transparent; border: none; }
QFrame#simulationBanner QComboBox::down-arrow { image: url('${simulation_arrow_down}'); width: 10px; height: 6px; }
QToolButton#simulationMore { background: ${surface}; color: ${secondary}; border: 1px solid ${control_border};
    border-radius: ${radius_control}px; padding: 0; font-size: 18px; }
QToolButton#simulationMore::menu-indicator { image: none; }
QToolButton#simulationMore:hover { background: ${hover}; border-color: ${hover_border}; }
QToolButton#simulationMore:focus { border-color: ${accent}; }
QFrame#simulationBanner QPushButton#simulationExit { color: ${danger_text}; background: transparent;
    border: none; min-height: ${simulation_control_height}px; max-height: ${simulation_control_height}px;
    padding: 0 ${space_4}px; font-weight: 400; }
QFrame#simulationBanner QPushButton#simulationExit:hover { background: ${danger_background}; }
QFrame#simulationBanner QPushButton#simulationExit:focus { text-decoration: underline; }
QSpinBox:focus { border-color: ${accent}; }
QLabel#connectionStatus[tone="offline"] { color: ${secondary}; }
QLabel#scanProgress { color: ${warning_text}; background: ${warning_background}; border-radius: ${radius_small}px; font-size: ${font_caption}px; padding: 0 ${space_6}px; }
QLabel[connectionHint="true"] { color: ${secondary}; font-size: ${font_caption}px; }
QPushButton#enableAlertsLink { background: transparent; border: none; color: ${accent}; font-size: ${font_caption}px; padding: 0; min-height: 0; }
QPushButton#enableAlertsLink:hover { text-decoration: underline; }
QLabel#connectionStatus[tone="success"] { color: ${success_text}; }
QLabel#connectionStatus[tone="pending"] { color: ${warning_text}; }
QLabel#connectionStatus[tone="danger"] { color: ${danger_text}; }
QPushButton#statCard { min-height: ${stat_content_height}px; max-height: ${stat_content_height}px; background: ${surface}; border: 1px solid ${border}; border-radius: ${radius_card}px; }
QPushButton#statCard:checked { border: 1px solid ${accent}; }
QLabel#statValue[statTone="online"] { color: ${success_text}; }
QLabel#statValue[statTone="pending"] { color: ${warning_text}; }
QLabel#statValue[statTone="untrusted"] { color: ${danger_text}; }
QLabel#statValue { font-size: ${font_stat}px; font-weight: 700; color: ${text}; }
QLabel#statCaption { color: ${secondary}; font-size: ${font_caption}px; }
QToolBar { background: ${surface}; border: none; border-bottom: 1px solid ${border};
    padding: ${space_6}px ${space_12}px; spacing: 6px; }
QPushButton { background: ${surface}; color: ${text}; border: 1px solid ${control_border};
    border-radius: ${radius_control}px; padding: ${space_8}px ${space_13}px; font-weight: 600; min-height: 18px; }
QPushButton:hover { background: ${hover}; border-color: ${hover_border}; }
QPushButton:pressed { background: ${selection}; }
QPushButton:focus { border-color: ${accent}; }
QPushButton:disabled { color: ${muted}; background: ${disabled}; border-color: ${border}; }
QPushButton[primary="true"] { background: ${accent}; color: ${surface}; border-color: ${accent}; }
QPushButton[primary="true"]:hover { background: ${accent_hover}; border-color: ${accent_hover}; }
QPushButton[primary="true"]:pressed { background: ${accent_pressed}; }
QTabWidget::pane { border: none; background: transparent; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: ${secondary}; border: none;
    border-bottom: 2px solid transparent; padding: ${space_0}px ${space_20}px; min-height: 62px; margin-right: ${space_0}px; font-weight: 600; }
QTabBar::tab:selected { color: ${accent}; border-bottom: 2px solid ${accent}; }
QTabBar::tab:hover:!selected { color: ${text}; background: ${hover}; }
QTabWidget#chartTabs QTabBar::tab { min-height: 26px; padding: ${space_0}px ${space_12}px; font-size: ${font_caption}px; }
QTableWidget, QListWidget, QTextEdit, QPlainTextEdit { background: ${surface}; alternate-background-color: ${alternate};
    color: ${text}; border: 1px solid ${border}; border-radius: ${radius_card}px;
    selection-background-color: ${selection}; selection-color: ${text}; outline: none; }
QTableWidget { gridline-color: ${divider}; }
QHeaderView { background: ${header}; }
QHeaderView::section { background: ${header}; color: ${value}; font-size: ${font_header}px;
    font-weight: 600; padding: ${space_7}px ${space_10}px; border: none; border-bottom: 1px solid ${border}; }
QTableCornerButton::section { background: ${header}; border: none; }
QListWidget { padding: ${space_8}px; }
QListWidget::item { padding: ${space_12}px; margin: ${space_3}px; border: 1px solid ${border}; border-radius: ${radius_banner}px; }
QListWidget::item:hover { background: ${hover}; }
QListWidget::item:selected { background: ${selection}; color: ${text}; }
QLineEdit, QDateTimeEdit, QComboBox, QSpinBox { background: ${surface}; color: ${text};
    border: 1px solid ${control_border}; border-radius: ${radius_control}px; padding: ${space_8}px ${space_10}px;
    selection-background-color: ${selection}; selection-color: ${text}; }
QLineEdit:focus, QDateTimeEdit:focus, QComboBox:focus { border-color: ${accent}; }
QTextEdit { padding: ${space_12}px; }
QMenu { background: ${surface}; color: ${text}; border: 1px solid ${border}; padding: ${space_5}px; }
QMenu::item { padding: ${space_7}px ${space_18}px; border-radius: ${radius_small}px; }
QMenu::item:selected { background: ${hover}; color: ${accent}; }
QMenu::separator { height: 1px; background: ${border}; margin: ${space_5}px; }
QScrollBar:vertical { background: ${background}; width: 10px; margin: ${space_2}px; }
QScrollBar:horizontal { background: ${background}; height: 10px; margin: ${space_2}px; }
QScrollBar::handle { background: ${scrollbar}; border-radius: ${radius_small}px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: ${muted}; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QScrollArea#overviewScroll { background: transparent; border: none; }
QLabel#vpnStrip { background: ${warning_background}; color: ${warning_text};
    border: 1px solid ${warning_border}; border-radius: ${radius_banner}px;
    font-size: ${font_caption}px; padding: ${space_4}px ${space_12}px; }
QLabel#identityEvidence { color: ${secondary}; padding: ${space_8}px ${space_0}px; }
QListWidget#alertList::item { padding: 0; margin: ${space_4}px 0; }
QFrame#alertRow { background: ${surface}; border: none; }
QFrame#alertRow[selected="true"] { background: ${selection}; }
QLabel#alertSeverity { border-radius: ${radius_small}px; padding: ${space_2}px ${space_6}px; font-size: ${font_caption}px; }
QLabel#alertSeverity[tone="info"] { background: ${disabled}; color: ${value}; }
QLabel#alertSeverity[tone="warning"] { background: ${warning_background}; color: ${warning_text}; }
QLabel#alertSeverity[tone="danger"] { background: ${danger_background}; color: ${danger_text}; }
QLabel#emptyState { color: ${secondary}; }
QLabel#plotEmpty { color: ${secondary}; background: transparent; }
QLabel#diagnosisText { font-size: ${font_diagnosis}px; color: ${value}; padding: ${space_2}px; }
QFrame#deviceDetails { background: ${surface}; border: 1px solid ${border}; border-radius: ${radius_card}px; }
QFrame#detailRow { background: ${surface}; border: none; border-top: 1px solid ${border}; }
QFrame#detailFirstRow { background: ${surface}; border: none; border-top: 1px solid transparent; }
QLabel#detailCaption { color: ${text}; }
QLabel#detailValue { color: ${value}; }
QPlainTextEdit#detailNote { color: ${value}; background: ${surface}; border: none; padding: ${space_0}px; }
QPlainTextEdit#detailNote[empty="true"] { color: ${secondary}; }
QPushButton#detailCopy { min-width: 66px; padding: ${space_4}px ${space_10}px; }
QFrame#deviceDetails QPushButton#detailCopy { min-width: 64px; max-width: 100px; min-height: 14px; padding: ${space_2}px ${space_6}px; }
QPushButton#deviceExpander { background: transparent; border: none; border-radius: ${radius_control}px;
    color: ${secondary}; font-size: ${font_expander}px; padding: ${space_0}px; min-height: 0; }
QPushButton#deviceExpander:hover { background: ${hover}; color: ${accent}; }
QPushButton#deviceExpander:focus { border: 1px solid ${accent}; }
""").substitute(TOKENS)


def apply_light_theme(app: QApplication) -> None:
    if app.property("netguardLightTheme"):
        return
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette()
    for role, color in (
        (QPalette.Window, BACKGROUND), (QPalette.WindowText, TEXT),
        (QPalette.Base, TOKENS["surface"]), (QPalette.AlternateBase, TOKENS["alternate"]),
        (QPalette.Text, TEXT), (QPalette.Button, TOKENS["surface"]),
        (QPalette.ButtonText, TEXT), (QPalette.Highlight, TOKENS["selection"]),
        (QPalette.HighlightedText, TEXT), (QPalette.PlaceholderText, MUTED),
        (QPalette.ToolTipBase, TOKENS["surface"]), (QPalette.ToolTipText, TEXT),
        (QPalette.Link, ACCENT), (QPalette.Accent, ACCENT),
    ):
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(MUTED))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(MUTED))
    app.setPalette(palette)
    app.setFont(QFont(TOKENS["font_family"], TOKENS["font_app_points"]))
    app.setStyleSheet(STYLESHEET)
    app.setProperty("netguardLightTheme", True)


def badge_stylesheet(tone: str, *, large: bool = False, compact: bool = False) -> str:
    background, foreground = BADGES[tone]
    vertical = TOKENS["space_3"] if compact else TOKENS["space_8"]
    horizontal = TOKENS["space_8"] if compact else TOKENS["space_12"]
    padding = f"{vertical}px {horizontal}px"
    size = TOKENS["font_caption"] if compact else TOKENS["font_badge_large"] if large else TOKENS["font_base"]
    return (f"background: {background}; color: {foreground}; border-radius: {TOKENS['radius_banner']}px; "
            f"padding: {padding}; font-weight: 600; font-size: {size}px;")


class LightTable(QTableWidget):
    """Theo dõi hàng hover để cả hàng nhận cùng một màu nền."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.hovered_row = -1
        self.setMouseTracking(True)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(46)
        self.horizontalHeader().setMinimumHeight(42)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setAlternatingRowColors(True)
        self.setItemDelegate(LightTableDelegate(self))

    def mouseMoveEvent(self, event):
        row = self.rowAt(int(event.position().y()))
        if row != self.hovered_row:
            self.hovered_row = row
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hovered_row = -1
        self.viewport().update()
        super().leaveEvent(event)


class LightTableDelegate(QStyledItemDelegate):
    """Vẽ badge/checkbox theo cùng palette, giữ dữ liệu và thao tác của bảng."""

    def paint(self, painter: QPainter, option, index):
        table = self.parent()
        painter.save()
        selected = bool(option.state & QStyle.State_Selected)
        hover = index.row() == table.hovered_row
        background = TOKENS["selection"] if selected else TOKENS["hover"] if hover else (
            TOKENS["alternate"] if index.row() % 2 else TOKENS["surface"]
        )
        if index.data(Qt.BackgroundRole) is not None and table.objectName() != "deviceTable":
            brush = index.data(Qt.BackgroundRole)
            if brush.style() != Qt.NoBrush:
                background = brush.color().name()
        painter.fillRect(option.rect, QColor(background))
        painter.setPen(QPen(QColor(TOKENS["divider"]), 1))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        pad = TOKENS["cell_padding"]
        rect = QRectF(option.rect).adjusted(pad, 0, -pad, -1)
        text = str(index.data(Qt.DisplayRole) or "")
        if table.objectName() == "deviceTable" and index.column() == Col.NAME and index.data(NOTE_ROLE):
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ACCENT))
            size = TOKENS["note_dot_size"]
            displayed = painter.fontMetrics().elidedText(text, Qt.ElideRight, max(0, int(rect.width() - TOKENS["space_16"])))
            dot_x = rect.left() + painter.fontMetrics().horizontalAdvance(displayed) + TOKENS["space_8"]
            painter.drawEllipse(QRectF(dot_x, rect.center().y() - size / 2, size, size))
            rect.setRight(dot_x - TOKENS["space_8"])
        tone = None
        if table.objectName() == "deviceTable":
            if index.column() == Col.EXPAND:
                painter.restore()
                return
            if index.column() == Col.STATUS:
                tone = "success" if text == "Online" else "offline" if text == "Offline" else "pending"
            elif index.column() == Col.TYPE:
                tone = "pending" if "(gợi ý)" in text else "success" if "(đã chọn)" in text else None
            if index.column() == Col.TRUSTED:
                box = QRectF(0, 0, 17, 17)
                box.moveCenter(rect.center())
                checked = index.data(Qt.CheckStateRole) == Qt.Checked.value
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(QPen(QColor(ACCENT if checked else TOKENS["scrollbar"]), 1.3))
                painter.setBrush(QColor(ACCENT if checked else TOKENS["surface"]))
                painter.drawRoundedRect(box, TOKENS["radius_small"], TOKENS["radius_small"])
                if checked:
                    path = QPainterPath(QPointF(box.left() + 4, box.top() + 8.5))
                    path.lineTo(box.left() + 7, box.top() + 11.5)
                    path.lineTo(box.left() + 13, box.top() + 5)
                    painter.setPen(QPen(QColor(TOKENS["surface"]), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    painter.drawPath(path)
                painter.restore()
                return
        if tone:
            fill, color = BADGES[tone]
            painter.setRenderHint(QPainter.Antialiasing)
            font = QFont(option.font)
            font.setWeight(QFont.DemiBold)
            painter.setFont(font)
            width = min(rect.width(), painter.fontMetrics().horizontalAdvance(text) + 18)
            badge = QRectF(rect.left(), rect.center().y() - 13, width, 26)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(badge, TOKENS["radius_control"], TOKENS["radius_control"])
            painter.setPen(QColor(color))
            painter.drawText(badge.adjusted(9, 0, -9, 0), Qt.AlignVCenter | Qt.AlignLeft,
                             painter.fontMetrics().elidedText(text, Qt.ElideRight, max(0, int(width - 18))))
        else:
            color = TOKENS["value"] if text in ("", "—", "Chưa xác định") else (
                TOKENS["value"] if (table.objectName() == "deviceTable" and index.column() == Col.LAST_SEEN) else TEXT
            )
            foreground = index.data(Qt.ForegroundRole)
            if table.objectName() != "deviceTable" and foreground is not None and foreground.style() != Qt.NoBrush:
                color = foreground.color().name()
            font = QFont(option.font)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft,
                             painter.fontMetrics().elidedText(text or "—", Qt.ElideRight, max(0, int(rect.width()))))
        if index.column() == 0:
            attention = index.data(ATTENTION_ROLE)
            if attention:
                painter.fillRect(QRectF(option.rect.left(), option.rect.top(), 3, option.rect.height()),
                                 QColor(BADGES[attention][1]))
        painter.restore()

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        font = QFont(option.font)
        if self.parent().objectName() == "deviceTable" and index.column() in (Col.STATUS, Col.TYPE):
            font.setWeight(QFont.DemiBold)
        width = QFontMetrics(font).horizontalAdvance(str(index.data(Qt.DisplayRole) or ""))
        width += 2 * TOKENS["cell_padding"] + 18
        return QSize(max(hint.width(), width), max(TOKENS["device_row_height"], hint.height()))

    def editorEvent(self, event, model, option, index):
        if self.parent().objectName() == "deviceTable" and index.column() == Col.TRUSTED:
            if (event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton) or (
                event.type() == QEvent.KeyPress and event.key() == Qt.Key_Space
            ):
                checked = index.data(Qt.CheckStateRole) == Qt.Checked.value
                return model.setData(index, Qt.Unchecked.value if checked else Qt.Checked.value, Qt.CheckStateRole)
            return False
        return super().editorEvent(event, model, option, index)


class HeaderTabs(QTabWidget):
    """Logo và tab dùng chung một dải; giữ nguyên API của QTabWidget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDocumentMode(True)
        self.tabBar().setDrawBase(False)
        self.tabBar().setExpanding(False)
        self.tabBar().setUsesScrollButtons(False)
        self.tabBar().setElideMode(Qt.ElideNone)
        self.tabBar().setFixedHeight(TOKENS["header_height"])
        self._header_height = TOKENS["header_height"]

    def set_report_header(self, active, family):
        self._header_height = TOKENS["report_header_height"] if active else TOKENS["header_height"]
        self.tabBar().setStyleSheet(f"""
            QTabBar::tab {{ min-height: 46px; padding: 0 20px; background: transparent;
                font-family: '{family}'; color: {TOKENS['report_secondary']}; border-bottom: 2px solid transparent; }}
            QTabBar::tab:selected {{ color: {ACCENT}; background: transparent; border-bottom: 2px solid {ACCENT}; }}
            QTabBar::tab:hover {{ background: transparent; }}
        """ if active else "")
        self.tabBar().setFixedHeight(self._header_height)
        for position in (Qt.TopLeftCorner, Qt.TopRightCorner):
            corner = self.cornerWidget(position)
            if corner is not None:
                corner.setFixedHeight(self._header_height)
        self.updateGeometry()
        self.update()

    def paintEvent(self, event):
        # Fusion đặt corner theo sizeHint nội bộ; ghim logo vào đúng dải header.
        for position in (Qt.TopLeftCorner, Qt.TopRightCorner):
            corner = self.cornerWidget(position)
            if corner is not None and corner.y() != 0:
                corner.move(corner.x(), 0)
        painter = QPainter(self)
        painter.fillRect(0, 0, self.width(), self._header_height, QColor(TOKENS["surface"]))
        painter.setPen(QColor(BORDER))
        painter.drawLine(0, self._header_height - 1, self.width(), self._header_height - 1)
        painter.end()
        # Không gọi QTabWidget.paintEvent: Fusion vẽ thêm viền cục bộ tại corner.


def settings_icon():
    size = TOKENS["gear_size"]
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(size / 2, size / 2)
    path = QPainterPath()
    for index in range(32):
        angle = index * math.pi / 16
        radius = size * (.43 if index % 4 in (0, 1) else .34)
        point = QPointF(math.cos(angle) * radius, math.sin(angle) * radius)
        path.moveTo(point) if index == 0 else path.lineTo(point)
    path.closeSubpath()
    hole = size * .14
    path.addEllipse(QRectF(-hole, -hole, 2 * hole, 2 * hole))
    path.setFillRule(Qt.OddEvenFill)
    painter.fillPath(path, QColor(TEXT))
    painter.end()
    return QIcon(pixmap)
