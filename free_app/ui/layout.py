"""布局骨架与控件工厂：按钮六角色、页头、卡片标题、对话框底栏、滚动页面。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from free_app.ui.theme import (
    BUTTON_DANGER,
    BUTTON_MIN_WIDTH_WIDE,
    BUTTON_NEUTRAL,
    BUTTON_PRIMARY,
    BUTTON_RUN,
    BUTTON_SECONDARY,
    BUTTON_STOP,
    BUTTON_WIDTH,
    BUTTON_WIDTH_BACK,
    BUTTON_WIDTH_ICON,
    BUTTON_WIDTH_NARROW,
    COMBO_WIDTH_NARROW,
    CONTROL_HEIGHT,
)
from free_app.ui.theme_qss import (
    COMMON_CONTROLS_QSS,
    MESSAGE_BOX_QSS,
    PAGE_TITLE_QSS,
    SCROLLBAR_QSS,
)
from free_app.ui.widgets import SettingsComboBox

# --------------------------------------------------------------- 尺寸尺度
# 取值统一来自 theme 令牌；这里转出短名，供页面按既有名字引用。
ROW_BUTTON_HEIGHT = CONTROL_HEIGHT
MAIN_ACTION_BUTTON_WIDTH = BUTTON_WIDTH
MAIN_ICON_BUTTON_WIDTH = BUTTON_WIDTH_ICON
TOOL_BUTTON_WIDTH = BUTTON_WIDTH_NARROW
BACK_BUTTON_WIDTH = BUTTON_WIDTH_BACK
WIDE_BUTTON_MIN_WIDTH = BUTTON_MIN_WIDTH_WIDE
OUTLINE_COMBO_WIDTH = COMBO_WIDTH_NARROW

# 页面级样式表的公共前缀：消息框、滚动条、全部公共控件规则与页头标题。
# 各页面在此之后追加自己的例外规则。
PAGE_BASE_QSS = MESSAGE_BOX_QSS + SCROLLBAR_QSS + COMMON_CONTROLS_QSS + PAGE_TITLE_QSS


def _make_button(
    text: str,
    object_name: str | None,
    size: tuple[int, int] | None,
    minimum: tuple[int, int] | None,
    width: int | None,
) -> QPushButton:

    button = QPushButton(text)

    if object_name is not None:
        button.setObjectName(object_name)

    if size is not None:
        button.setFixedSize(*size)

    if minimum is not None:
        button.setMinimumSize(*minimum)

    if width is not None:
        button.setFixedWidth(width)

    return button


def secondary_button(
    text: str,
    *,
    width: int | None = BUTTON_WIDTH_NARROW,
    object_name: str | None = BUTTON_SECONDARY,
) -> QPushButton:
    """次要按钮（浅绿）：只定宽，高度交给样式表。

    全项目成排按钮都用这一种构造，因此主页动作栏、二级页头、对话框底栏的
    按钮几何天然一致；``width=None`` 表示连宽度也不锁（对话框"取消"等按文字走）。

    对于需要"选中态"的工具按钮（如主页的「显示坐标」），把 ``checkable``
    打开即可——选中态样式已并入同一角色（``:checked``），不必另建 objectName。

    """

    return _make_button(text, object_name, None, None, width)


def primary_button(
    text: str,
    *,
    object_name: str | None = BUTTON_PRIMARY,
    minimum_height: int | None = None,
) -> QPushButton:
    """主操作按钮（绿色渐变），并设为对话框默认按钮。

    ``minimum_height`` 默认交给 QSS（``min-height``）决定；
    需要额外约束的调用方自行传入。

    """

    button = _make_button(text, object_name, None, None, None)

    if minimum_height is not None:
        button.setMinimumHeight(minimum_height)

    button.setDefault(True)

    return button


def outline_button(
    text: str,
    *,
    object_name: str | None = BUTTON_SECONDARY,
    minimum_width: int | None = None,
    height: int | None = None,
) -> QPushButton:
    """表单里的次要按钮（"浏览" / "刷新实例" / "测试识别"）。

    与 :func:`secondary_button` 同角色、同几何；``minimum_width`` 用于兜底，
    避免较长中文标签在缩放分辨率下被裁切。保留本函数是因为调用点很多，
    它表达的"表单行内按钮"意图比几何差异更清楚。

    """

    button = _make_button(text, object_name, None, None, None)

    if minimum_width is not None:
        button.setMinimumWidth(minimum_width)

    if height is not None:
        button.setMinimumHeight(height)

    return button


def danger_button(
    text: str,
    *,
    object_name: str | None = BUTTON_DANGER,
    minimum_width: int | None = None,
) -> QPushButton:
    """不可逆操作按钮（清理日志/截图、删除）。"""

    button = _make_button(text, object_name, None, None, None)

    if minimum_width is not None:
        button.setMinimumWidth(minimum_width)

    return button


def run_button(
    text: str,
    *,
    width: int | None = None,
    object_name: str | None = BUTTON_RUN,
) -> QPushButton:
    """运行按钮（蓝色实心）：用于"运行 / 试运行"这类与保存区分开的操作。"""

    return _make_button(text, object_name, None, None, width)


def stop_button(
    text: str,
    *,
    width: int | None = None,
    object_name: str | None = BUTTON_STOP,
) -> QPushButton:
    """停止按钮（红色渐变）：主页"停止"与调试视图"停止"共用同一角色。"""

    return _make_button(text, object_name, None, None, width)


def back_button() -> QPushButton:
    """构造页头"返回"按钮；点击行为由调用方连接。

    与同排其它按钮一样只定宽，高度由样式表决定。
    """

    return _make_button("返回", BUTTON_NEUTRAL, None, None, BACK_BUTTON_WIDTH)


# --------------------------------------------------------------- 标签/页头


def page_title(text: str) -> QLabel:
    """构造二级页面页头标题标签。"""

    return card_title(text, object_name="settingsPageTitle")


def card_title(text: str, *, object_name: str = "settingsCardTitle") -> QLabel:
    """构造卡片/区块标题标签（默认 14px 加粗，样式见 ``styles``）。"""

    label = QLabel(text)

    label.setObjectName(object_name)

    return label


def page_header(
    title: str, on_back: Callable[[], None] | None = None
) -> tuple[QHBoxLayout, QPushButton]:
    """二级页面页头：标题在左、可选"返回"在右。

    返回 ``(布局, 返回按钮)``，调用方可以继续往右侧插入工具按钮。

    """

    header = QHBoxLayout()

    header.setSpacing(10)

    header.addWidget(page_title(title))

    header.addStretch(1)

    button = back_button()

    if on_back is not None:
        button.clicked.connect(on_back)

    header.addWidget(button)

    return header, button


# ------------------------------------------------------------------ 对话框


def dialog_action_row(
    parent: QWidget,
    on_cancel: Callable[[], Any] | None,
    on_save: Callable[[], Any] | None,
    *,
    cancel_text: str = "取消",
    save_text: str = "保存",
    cancel_name: str = BUTTON_NEUTRAL,
    save_name: str = BUTTON_PRIMARY,
    spacing: int = 10,
    top_margin: int = 14,
) -> tuple[QHBoxLayout, QPushButton, QPushButton]:
    """对话框底栏：右侧「取消 / 保存」，直接装到 ``parent`` 上。

    返回 ``(布局, 取消按钮, 保存按钮)``；主按钮的"默认按钮"语义由

    :func:`primary_button` 建立。

    """

    row = QHBoxLayout(parent)

    row.setContentsMargins(0, top_margin, 0, 0)

    row.setSpacing(spacing)

    row.addStretch(1)

    cancel_button = secondary_button(cancel_text, width=None, object_name=cancel_name)

    save_button = primary_button(save_text, object_name=save_name)

    if on_cancel is not None:
        cancel_button.clicked.connect(on_cancel)

    if on_save is not None:
        save_button.clicked.connect(on_save)

    row.addWidget(cancel_button)

    row.addWidget(save_button)

    return row, cancel_button, save_button


# -------------------------------------------------------------------- 容器


def scrollable_page(
    *,
    margins: tuple[int, int, int, int] = (20, 20, 20, 20),
    spacing: int = 18,
    layout_class: type = QVBoxLayout,
) -> tuple[QFrame, QVBoxLayout, QScrollArea, QWidget, Any]:
    """「页面容器 + 细滚动区 + 内容区」骨架（设置页各分页共用）。

    返回 ``(container, page, scroll, content, content_layout)``：

    ``content_layout`` 用来填内容，填完后交给 :func:`mount_scrollable_page`

    组装。调用方把 ``container`` 挂到导航区即可。

    """

    container = QFrame()

    container.setObjectName("settingsTabPage")

    page = QVBoxLayout(container)

    page.setContentsMargins(0, 0, 0, 0)

    scroll = QScrollArea()

    scroll.setObjectName("settingsScroll")

    scroll.setWidgetResizable(True)

    scroll.setFrameShape(QFrame.Shape.NoFrame)

    content = QWidget()

    content_layout = layout_class(content)

    content_layout.setContentsMargins(*margins)

    content_layout.setSpacing(spacing)

    return container, page, scroll, content, content_layout


def mount_scrollable_page(
    page: QVBoxLayout, scroll: QScrollArea, content: QWidget
) -> None:
    """填充完内容后组装「滚动区 + 内容区」：``scroll.setWidget`` → ``page.addWidget``。

    滚动区与内容区都不自带背景，全部由页面样式绘制，否则会出现一层

    与主题不一致的灰底。

    """

    scroll.setWidget(content)

    scroll.viewport().setAutoFillBackground(False)

    content.setAutoFillBackground(False)

    page.addWidget(scroll)


def expanding(widget: QWidget, *, vertical: str = "fixed") -> QWidget:
    """让控件在水平方向吃满、垂直方向按策略固定（表单行里最常用）。"""

    vertical_policy = (
        QSizePolicy.Policy.Fixed
        if vertical == "fixed"
        else QSizePolicy.Policy.Preferred
    )

    widget.setSizePolicy(QSizePolicy.Policy.Expanding, vertical_policy)

    return widget


def refresh_style(widget: QWidget) -> None:
    """动态属性变化后重新应用样式表。"""

    widget.style().unpolish(widget)

    widget.style().polish(widget)

    widget.update()


# ----------------------------------------------------------- 分页标题


def section_heading(
    title: str,
    subtitle: str | None = None,
    *,
    note: str | None = None,
) -> QWidget:
    """分页标题：主标题 + 可选副标题与右侧备注。"""

    heading = QWidget()
    layout = QVBoxLayout(heading)
    layout.setContentsMargins(2, 0, 2, 2)
    layout.setSpacing(2)
    title_row = QHBoxLayout()
    title_row.setContentsMargins(0, 0, 0, 0)
    title_row.setSpacing(12)
    title_row.addWidget(card_title(title, object_name="settingsSectionTitle"))
    title_row.addStretch(1)
    if note:
        note_label = QLabel(note)
        note_label.setObjectName("settingsSectionNote")
        note_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        title_row.addWidget(note_label)
    layout.addLayout(title_row)
    if subtitle:
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("settingsSectionSubtitle")
        layout.addWidget(subtitle_label)
    return heading


def card_heading(title: str) -> QWidget:
    """卡片内的小标题：标题 + 右侧弹簧。"""

    heading = QWidget()
    layout = QHBoxLayout(heading)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(card_title(title))
    layout.addStretch(1)
    return heading


def settings_form(horizontal_spacing: int) -> QFormLayout:
    """设置页的标准表单布局：左对齐标签、字段可扩展、固定行距。"""

    form = QFormLayout()
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    form.setHorizontalSpacing(horizontal_spacing)
    form.setVerticalSpacing(14)
    return form


def option_card(heading: str | None, form: QFormLayout) -> QFrame:
    """设置页的选项卡片：可选标题 + 表单内容。"""

    card = QFrame()
    card.setObjectName("settingsOptionCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(20, 20, 20, 20)
    layout.setSpacing(16)
    if heading:
        layout.addWidget(card_heading(heading))
    layout.addLayout(form)
    return card


def bool_combo(owner: Any, attr: str) -> SettingsComboBox:
    """构建「开/关」下拉框并挂到 owner 的属性上。"""

    combo = SettingsComboBox()
    combo.addItem("开", True)
    combo.addItem("关", False)
    expanding(combo)
    setattr(owner, attr, combo)
    return combo


def set_bool_combo(combo: SettingsComboBox, value: bool) -> None:
    """把布尔值写进下拉框。"""

    combo.setCurrentIndex(max(0, combo.findData(value)))


def int_field(
    owner: Any,
    form: QFormLayout,
    attr: str,
    label: str,
    low: int,
    high: int,
    placeholder: str | None = None,
) -> QLineEdit:
    """在表单里加一行整数输入框（带范围校验），并挂到 owner 的属性上。"""

    edit = QLineEdit()
    edit.setValidator(QIntValidator(low, high, edit))
    if placeholder is not None:
        edit.setPlaceholderText(placeholder)
    setattr(owner, attr, edit)
    form.addRow(label, edit)
    return edit
