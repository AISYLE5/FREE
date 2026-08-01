"""共享控件：省略号标签、模型行卡片、设置下拉框、执行次数下拉框。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

import free_app.ui.theme as _t
from free_app.ui.message_box import confirm
from free_app.ui.theme_qss import COMBO_POPUP_QSS


class ElidedLabel(QLabel):
    """用省略号代替截断来显示过长文本的 QLabel。"""

    def __init__(self, text: str, parent: QWidget | None = None):

        super().__init__(text, parent)

        self._full_text = text

    def setText(self, text: str) -> None:
        """保存完整（未省略）文本，供下次 resize 时据此重新省略。"""

        self._full_text = str(text)

        super().setText(text)

    def minimumSizeHint(self) -> QSize:

        hint = super().minimumSizeHint()

        return QSize(80, hint.height())

    def resizeEvent(self, event) -> None:

        super().resizeEvent(event)

        metrics = QFontMetrics(self.font())

        # 调用基类 setText，确保完整文本不会被

        # 省略显示的文本覆盖。

        QLabel.setText(
            self,
            metrics.elidedText(
                self._full_text, Qt.TextElideMode.ElideRight, max(1, self.width())
            ),
        )


class ModelRowCard(QFrame):
    """可点击的模型行卡片；任意左键点击都会发出携带模型名的 ``clicked`` 信号。"""

    clicked = Signal(str)

    def __init__(self, model_name: str, parent: QWidget | None = None):

        super().__init__(parent)

        self._model_name = model_name

    def mouseReleaseEvent(self, event) -> None:

        super().mouseReleaseEvent(event)

        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._model_name)


class SettingsComboBox(QComboBox):
    """统一下拉框：使用自绘弹层，滚轮不切换选项。"""

    class _PopupFrame(QFrame):
        """半透明弹层，圆角边框只绘制一次。"""

        def paintEvent(self, event) -> None:

            del event

            painter = QPainter(self)

            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            painter.setPen(QPen(QColor(_t.BRAND_TRACK), 1.0))

            painter.setBrush(QColor(_t.SURFACE_CARD))

            # 把描边控制在窗口内部，让半透明圆角保持透明，

            # 不会多出一个矩形边框。

            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 7, 7)

    _POPUP_STYLE = COMBO_POPUP_QSS

    def __init__(self, parent: QWidget | None = None) -> None:

        super().__init__(parent)

        self._settings_popup: QFrame | None = None

    def paintEvent(self, event) -> None:

        super().paintEvent(event)

        painter = QPainter(self)

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        painter.setPen(
            QPen(
                QColor(_t.TEXT_LABEL),
                1.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )

        center_x = self.width() - 16

        center_y = self.height() // 2

        painter.drawLine(center_x - 4, center_y - 2, center_x, center_y + 2)

        painter.drawLine(center_x, center_y + 2, center_x + 4, center_y - 2)

    def showPopup(self) -> None:

        self.hidePopup()

        popup = self._PopupFrame(
            self,
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )

        popup.setObjectName("settingsComboPopup")

        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        popup.setAutoFillBackground(False)

        popup.setStyleSheet(self._POPUP_STYLE)

        popup_layout = QVBoxLayout(popup)

        # 列表两侧保留相同的视觉留白；

        # 右侧多出的 1px 还避免滚动条贴到边框。

        popup_layout.setContentsMargins(5, 5, 6, 5)

        popup_layout.setSpacing(0)

        option_list = QListWidget(popup)

        option_list.setObjectName("settingsComboPopupList")

        option_list.setFrameShape(QFrame.Shape.NoFrame)

        option_list.setLineWidth(0)

        option_list.setMidLineWidth(0)

        option_list.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        option_list.viewport().setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )

        option_list.setAutoFillBackground(False)

        option_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)

        option_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # 11 行 34px（0–10）正好组成一个完整的弹层。只有更长的

        # 列表才应变为可滚动；否则最后一项会被裁掉。

        has_overflow = self.count() > 11

        option_list.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if has_overflow
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        for index in range(self.count()):
            item = QListWidgetItem(self.itemText(index))

            item.setData(Qt.ItemDataRole.UserRole, index)

            item.setSizeHint(QSize(0, 34))

            model = self.model()
            model_item = (
                model.item(index) if isinstance(model, QStandardItemModel) else None
            )

            if model_item is not None and not model_item.isEnabled():
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)

            option_list.addItem(item)

        option_list.setCurrentRow(max(0, self.currentIndex()))

        option_list.itemClicked.connect(self._accept_popup_item)

        option_list.itemActivated.connect(self._accept_popup_item)

        option_list.setFixedHeight(
            max(34, self.count() * 34) if not has_overflow else 350
        )

        popup_layout.addWidget(option_list)

        # 让弹层的每条边都与所属下拉框精确对齐。最小弹层宽度

        # 会让较短的控件意外地向右侧变宽。

        popup.setFixedWidth(max(1, self.width()))

        popup.setFixedHeight(option_list.height() + 10)

        origin = self.mapToGlobal(QPoint(0, 0))

        below = QPoint(origin.x(), origin.y() + self.height())

        screen = QApplication.screenAt(origin) or QApplication.primaryScreen()

        popup_position = below

        if screen is not None:
            available = screen.availableGeometry()

            parent_window = self.window()

            if parent_window is not None and parent_window.isVisible():
                # 通知必须保持在当前应用程序窗口内，

                # 而不是仅位于物理显示器内。

                available = available.intersected(parent_window.frameGeometry())

            x = max(
                available.left(), min(below.x(), available.right() - popup.width() + 1)
            )

            popup_height = popup.height()

            below_y = below.y()

            above_y = origin.y() - popup_height

            if below_y + popup_height <= available.bottom() + 1:
                y = below_y

            elif above_y >= available.top():
                y = above_y

            else:
                # 即使两侧空间都不足，也要让弹层完整可见

                # （例如在较低或缩放过的显示器上）。

                y = max(available.top(), available.bottom() - popup_height + 1)

            popup_position = QPoint(x, y)

        popup.move(popup_position)

        self._settings_popup = popup

        popup.show()

        # Qt.Popup 显示过程中 Windows 可能自行调整位置；

        # 因此在显示后再应用一次计算好的窗口内位置。

        popup.move(popup_position)

        option_list.setFocus()

    def hidePopup(self) -> None:

        popup = self._settings_popup

        self._settings_popup = None

        if popup is not None:
            popup.close()

            popup.deleteLater()

    def _accept_popup_item(self, item: QListWidgetItem) -> None:

        index = item.data(Qt.ItemDataRole.UserRole)

        if isinstance(index, int) and 0 <= index < self.count():
            self.setCurrentIndex(index)

            self.activated.emit(index)

        self.hidePopup()

    def wheelEvent(self, event) -> None:

        event.ignore()


class ExecutionCountComboBox(SettingsComboBox):
    """选择任务在“执行全部”批量运行中执行次数的下拉框。"""

    def __init__(self, parent: QWidget | None = None):

        super().__init__(parent)

        for count in range(11):
            self.addItem(f"{count} 次", count)

        self.setValue(1)

    def value(self) -> int:

        return int(self.currentData())

    def setValue(self, value: int) -> None:

        index = self.findData(min(10, max(0, int(value))))

        self.setCurrentIndex(max(0, index))


# ----------------------------------------------------------- 确认对话框


def confirm_dialog(parent: QWidget | None, title: str, text: str) -> bool:
    """显示取消在左、确认在右的确认框。"""

    return confirm(parent, title, text)
