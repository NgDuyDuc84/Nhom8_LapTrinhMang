"""Layout và delegate riêng cho Báo cáo; không đọc hoặc biến đổi dữ liệu đo."""
from PySide6.QtCore import Qt, QRect, QRectF, QSize
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLayout, QStyledItemDelegate, QStyleOptionViewItem, QStyle

from ui.theme import TOKENS


def report_font_family():
    return "Inter" if "Inter" in QFontDatabase.families() else "Segoe UI"


def numeric_font():
    font = QFont(report_font_family())
    font.setPixelSize(14)
    font.setFeature(QFont.Tag.fromString("tnum"), 1)
    return font


def report_stylesheet():
    return f"""
        QWidget#reportPage, QWidget#reportPage QWidget {{ font-family: '{report_font_family()}'; }}
        QWidget#reportPage {{ background: {TOKENS['background']}; color: {TOKENS['report_text']}; }}
        QLabel, QDateTimeEdit, QTableWidget, QPushButton {{ color: {TOKENS['report_text']}; }}
        QFrame#reportCard {{ background: white; border: 1px solid {TOKENS['report_border']}; border-radius: 12px; }}
        QLabel[reportTitle="true"] {{ font-size: 14px; font-weight: 600; }}
        QLabel[reportSubtitle="true"] {{ color: {TOKENS['report_secondary']}; font-size: 12px; }}
        QTableWidget {{ background: white; alternate-background-color: white; border: none; border-radius: 0; font-size: 14px; }}
        QTableWidget::item {{ padding: 0 12px; }}
        QHeaderView::section {{ background: {TOKENS['report_header']}; color: {TOKENS['report_secondary']};
            font-size: 12px; font-weight: 600; border: none; border-bottom: 1px solid {TOKENS['report_divider']}; padding: 0 12px; }}
        QDateTimeEdit {{ padding: 0 20px 0 10px; font-size: 14px; border-color: {TOKENS['report_border']}; }}
        QFrame#reportRanges {{ background: white; border: 1px solid {TOKENS['report_border']}; border-radius: 6px; }}
        QFrame#reportRanges QPushButton {{ background: transparent; border: none; border-radius: 0; padding: 0 12px;
            min-height: 32px; max-height: 32px; font-weight: 400; }}
        QFrame#reportRanges QPushButton:hover {{ background: {TOKENS['hover']}; color: {TOKENS['accent']}; }}
        QPushButton#reportExport, QPushButton#reportCancel {{ padding: 0 14px; min-height: 34px; max-height: 34px; }}
        QPushButton#reportExport {{ color: white; background: {TOKENS['accent']}; }}
    """


def download_icon():
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor("white"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawLine(9, 2, 9, 11)
    painter.drawLine(5, 7, 9, 11)
    painter.drawLine(13, 7, 9, 11)
    painter.drawLine(3, 12, 3, 15)
    painter.drawLine(3, 15, 15, 15)
    painter.drawLine(15, 15, 15, 12)
    painter.end()
    return QIcon(pixmap)


class ReportFlowLayout(QLayout):
    """Giữ các nhóm trên một hàng; xuống dòng khi thiếu chỗ, nhóm cuối căn phải."""
    def __init__(self, parent):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(12)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), True)

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def sizeHint(self):
        return QSize(sum(i.sizeHint().width() for i in self._items) + self.spacing() * max(0, len(self._items)-1),
                     max((i.sizeHint().height() for i in self._items), default=0))

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, False)

    def _arrange(self, rect, measure):
        x, y, line_height = rect.x(), rect.y(), 0
        visible = [item for item in self._items if not item.isEmpty()]
        for index, item in enumerate(visible):
            size = item.sizeHint()
            if x > rect.x() and x + size.width() > rect.right() + 1:
                x, y, line_height = rect.x(), y + line_height + self.spacing(), 0
            if index == len(visible) - 1:
                x = max(x, rect.right() + 1 - size.width())
            if not measure:
                item.setGeometry(QRect(x, y, min(size.width(), rect.width()), size.height()))
            x += size.width() + self.spacing()
            line_height = max(line_height, size.height())
        return y + line_height - rect.y()


class ReportTableDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        text = str(index.data(Qt.DisplayRole) or "")
        chip = self.parent().property("reportTrace") and index.column() == 3 and bool(text)
        if chip:
            styled.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.CE_ItemViewItem, styled, painter, option.widget)
        else:
            super().paint(painter, option, index)
        painter.save()
        painter.setPen(QColor(TOKENS["report_divider"]))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        if chip:
            painter.setRenderHint(QPainter.Antialiasing)
            font = QFont(styled.font)
            font.setPixelSize(12)
            painter.setFont(font)
            width = min(option.rect.width() - 20, painter.fontMetrics().horizontalAdvance(text) + 18)
            badge = QRectF(option.rect.left() + 12, option.rect.center().y() - 11, width, 22)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(TOKENS["report_pending_background"]))
            painter.drawRoundedRect(badge, 10, 10)
            painter.setPen(QColor(TOKENS["report_pending_text"]))
            painter.drawText(badge, Qt.AlignCenter, text)
        painter.restore()
