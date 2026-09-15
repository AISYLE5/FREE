"""布局骨架与控件工厂：按钮六角色、页头、卡片标题、对话框底栏、滚动页面。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NamedTuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics, QIntValidator
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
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
    BUTTON_SECONDARY,
    BUTTON_STOP,
    BUTTON_WIDTH,
    BUTTON_WIDTH_BACK,
    BUTTON_WIDTH_ICON,
    BUTTON_WIDTH_NARROW,
    COMBO_WIDTH_NARROW,
    CONTROL_HEIGHT,
    CONTROL_HEIGHT_COMPACT,
    GAP_SM,
)
from free_app.ui.theme_qss import (
    COMMON_CONTROLS_QSS,
    MESSAGE_BOX_QSS,
    PAGE_TITLE_QSS,
    SCROLLBAR_QSS,
    SECTION_QSS,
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
PAGE_BASE_QSS = (
    MESSAGE_BOX_QSS
    + SCROLLBAR_QSS
    + COMMON_CONTROLS_QSS
    + PAGE_TITLE_QSS
    + SECTION_QSS
)

# --------------------------------------------------- 三板块页面统一尺度
# 主页与任务管理页都是「左列表 + 分隔线 + 右内容」三栏结构。
# 两页共用这几个常量，切换页面时板块边界不移动。
PANEL_LEFT_WIDTH = 280
PANEL_DIVIDER_WIDTH = 1
# 页头高度：两页一致。主页页头里最高的是「标题 + 副标题」两行
# （约 61px）与 50px 的动作栏，加上下内边距共需 86px；
# 任务管理页的内容更矮，用同一高度后居中即可。
# 取两者都能放下的值，内容区起点因此相同。
PANEL_HEADER_HEIGHT = 86


def vertical_divider() -> QFrame:
    """三板块之间的竖向分隔线。"""

    line = QFrame()
    line.setObjectName("panelDividerV")
    line.setFixedWidth(PANEL_DIVIDER_WIDTH)
    return line


def horizontal_divider() -> QFrame:
    """页头与内容区之间的横向分隔线。"""

    line = QFrame()
    line.setObjectName("panelDividerH")
    line.setFixedHeight(PANEL_DIVIDER_WIDTH)
    return line


# ------------------------------------------------------- 设置页统一排版尺度
# 四个分页（运行设置 / 任务执行 / OCR 模型 / 邮件通知）共用这一套尺度：
# 页边距、区块间距、标签列宽与行距都从这里取，避免各页各调一套。
# 卡片与内容区边缘之间的**外**间距。比卡片内边距紧一档：
# 外面这一圈是"页面留白"，里面那圈才是"卡片留白"，两者不该同值。
# 左右取 0：卡片外缘直接贴到滚动区边缘，横向留白全部由导航栏间距
# 与窗口外边距承担——否则左侧会叠成「导航间距 + 页边距」两层，
# 比右侧多出一截。
SETTINGS_PAGE_MARGINS = (0, 8, 0, 8)
# 卡片内边距：标签、输入框与卡片边框之间的距离。
# 上下比左右紧：卡片内的行本身已有行距，上下再留 16px 会让卡片顶部
# 空出一大块，第一行看起来浮在卡片中间。
SETTINGS_CARD_PADDING = (16, 12, 16, 12)
# 页内块间距。标题与第一张卡片、卡片与说明文字都用这一档，
# 比卡片之间的间距（SETTINGS_CARD_SPACING）更紧，标题才不像悬在半空。
SETTINGS_PAGE_SPACING = 8
SETTINGS_CARD_SPACING = 14
SETTINGS_ROW_SPACING = 12
SETTINGS_LABEL_WIDTH = 152
# 标签文字与控件之间的余量：标签列按最长标签 + 这段余量定宽。
SETTINGS_LABEL_PADDING = 16
# 卡片内每一行的内边距：表头与数据行都用这一组，行左缘才能对齐。
SETTINGS_ROW_MARGINS = (12, 10, 12, 10)
SETTINGS_LABEL_COLUMN_SPACING = 16

# 卡片内的行：任务执行与 OCR 模型两页共用同一种行样式（objectName 由 QSS 取用）。
SETTINGS_LIST_ROW = "settingsListRow"
SETTINGS_TABLE_HEADER = "settingsTableHeader"
# 页头右侧操作按钮的最小宽度：不同文案的按钮在同一行里宽度一致。
# 取值须容下最长文案（「发送测试邮件」14px 约 90px）加上左右各 16px 内边距，
# 否则文字会被按钮裁掉。
HEADER_ACTION_MIN_WIDTH = 128
# 卡片内行内按钮（浏览 / 刷新 / 重置）的最小宽度。
ROW_ACTION_MIN_WIDTH = 96
# 控件列的最小宽度：窄窗口下输入框与下拉框仍能正常使用。
SETTINGS_CONTROL_MIN_WIDTH = 160
# 卡片内列表行之间的间距：比行内元素松、比区块之间紧。
SETTINGS_LIST_SPACING = 8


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
    minimum_width: int | None = None,
) -> QPushButton:
    """次要按钮（浅绿）：只定宽，高度交给样式表。

    全项目成排按钮都用这一种构造，因此主页动作栏、二级页头、对话框底栏的
    按钮几何天然一致；``width=None`` 表示连宽度也不锁（对话框"取消"等按文字走）。
    表单行内的按钮（"浏览" / "刷新" / "下载"）用 ``minimum_width`` 兜底，
    避免较长中文标签在缩放分辨率下被裁切。

    对于需要"选中态"的工具按钮（如主页的「显示坐标」），把 ``checkable``
    打开即可——选中态样式已并入同一角色（``:checked``），不必另建 objectName。
    """

    # 传了 minimum_width 就说明这条文案比默认宽度长：此时不再锁死宽度，
    # 否则 setFixedWidth 会盖过 setMinimumWidth，按钮按默认宽度把文字裁掉。
    button = _make_button(
        text, object_name, None, None, None if minimum_width is not None else width
    )

    if minimum_width is not None:
        button.setMinimumWidth(minimum_width)

    return button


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


def stop_button(
    text: str,
    *,
    width: int | None = None,
    object_name: str | None = BUTTON_STOP,
) -> QPushButton:
    """停止按钮（危险红实心）：主页"停止"与调试视图"停止"共用同一角色。"""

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
    margins: tuple[int, int, int, int] = SETTINGS_PAGE_MARGINS,
    spacing: int = SETTINGS_PAGE_SPACING,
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
    # 区块标题与下方卡片左缘对齐：卡片有 20px 内边距，这里不再额外缩进。
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(GAP_SM)
    title_row = QHBoxLayout()
    title_row.setContentsMargins(0, 0, 0, 0)
    title_row.setSpacing(SETTINGS_ROW_SPACING)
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


def settings_header(
    title: str,
    *actions: QWidget,
    note: str | None = None,
) -> QWidget:
    """设置页页头：标题在左，右侧放本页的全局操作（测试、刷新等）。

    四个分页的页头都由它生成，标题字号、按钮位置与右侧留白因此一致。
    """

    header = QWidget()
    # 四页高度统一为按钮高度：没有按钮的页（运行设置）也要占同样高度，
    # 否则它的标题和卡片会比其它页高出一截，看起来像两套排版。
    # 按钮的实际高度是 CONTROL_HEIGHT 加上下各 1px 边框，按 CONTROL_HEIGHT
    # 设高会把按钮上下各裁掉 1px。
    header.setFixedHeight(CONTROL_HEIGHT + 2)
    row = QHBoxLayout(header)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(SETTINGS_ROW_SPACING)

    row.addWidget(section_heading(title, note=note), 1, Qt.AlignmentFlag.AlignVCenter)

    for widget in actions:
        row.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
    return header


def settings_page(
    title: str,
    *actions: QWidget,
    note: str | None = None,
) -> tuple[QWidget, QVBoxLayout]:
    """设置页的统一骨架：可滚动页面 + 页头，返回 (页面控件, 内容布局)。

    调用方把卡片依次放进内容布局，最后自行 addStretch(1) 收尾。
    """

    container, page, scroll, content, content_layout = scrollable_page()
    content_layout.addWidget(settings_header(title, *actions, note=note))
    mount_scrollable_page(page, scroll, content)
    return container, content_layout


class SettingsRow(NamedTuple):
    """一行设置的描述：标签 + 依次排列的控件（第一个控件通常占控件列）。"""

    label: str
    widgets: tuple[QWidget | None, ...]


def settings_row(
    label: str,
    *widgets: QWidget | None,
    label_width: int = SETTINGS_LABEL_WIDTH,
) -> SettingsRow:
    """声明一行「标签 + 控件」；真正的排布由 :func:`settings_rows` 统一完成。"""

    del label_width  # 标签列宽由网格统一决定，这里只保留调用签名
    return SettingsRow(label, widgets)


def settings_rows(*rows: SettingsRow) -> QGridLayout:
    """把多行设置铺进**同一张网格**，所有行的控件列因此等宽。

    这是「输入框与下拉框一样长」的实现方式：每个控件都落在同一列，
    宽度由网格一次算定，不随文案或行内容变化。行内按钮与输入框同处
    一条带宽，占用的是输入框的位置，不会另起一列把整行撑宽。
    """

    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(SETTINGS_ROW_SPACING)
    grid.setVerticalSpacing(SETTINGS_ROW_SPACING)

    # 只有两列：定宽标签 + 控件带。控件带内是「输入框 + 可选按钮」，
    # 因此四页的输入框、下拉框都落在同一列、长度一致；
    # 行内按钮则侵占输入框的位置（缩小输入框、留在同一带宽内），
    # 不会把整行撑宽。
    grid.setColumnStretch(0, 0)
    grid.setColumnMinimumWidth(1, SETTINGS_CONTROL_MIN_WIDTH)
    grid.setColumnStretch(1, 1)

    labels: list[QLabel] = []
    for index, row in enumerate(rows):
        label = QLabel(row.label)
        label.setObjectName("settingsFormLabel")
        label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        labels.append(label)
        grid.addWidget(label, index, 0)
        grid.addWidget(_control_band(row.widgets), index, 1)

    # 标签列按本页最长的那条标签定宽：写死宽度会在缩放/长文案下把字裁掉。
    label_width = max(
        SETTINGS_LABEL_WIDTH,
        max(label.fontMetrics().horizontalAdvance(label.text()) for label in labels)
        + SETTINGS_LABEL_PADDING,
    )
    grid.setColumnMinimumWidth(0, label_width)
    for label in labels:
        label.setFixedWidth(label_width)
    return grid


def _control_band(widgets: tuple[QWidget | None, ...]) -> QWidget:
    """控件带：首个控件（输入框 / 下拉框）吃满，其后的按钮按自身宽度排列。

    按钮与输入框同处一条带宽，所以「浏览 / 刷新 / 清理全部日志」
    占用的是输入框原本的位置，而不是另起一列把整行撑宽。
    """

    band = QWidget()
    row = QHBoxLayout(band)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(SETTINGS_ROW_SPACING)

    primary, *actions = widgets
    if primary is not None:
        # 输入框 / 下拉框吃满整条控件带，按钮紧贴其右侧。
        row.addWidget(primary, 1)
    else:
        # 整行都是按钮（如「清理文件」）：先占满空白，按钮贴右缘，
        # 与其它行的控件右缘齐平，行尾不留空白。
        row.addStretch(1)
    for action in actions:
        if action is not None:
            row.addWidget(action, 0)
    return band


def option_card(
    heading: str | None,
    content: QLayout | None = None,
    *,
    margins: tuple[int, int, int, int] = SETTINGS_CARD_PADDING,
) -> QFrame:
    """设置页的内容卡片：可选标题 + 内容布局。

    四个分页的所有内容块都由它生成，卡片的内边距与块间距因此完全一致；
    表单、列表行、说明文字都装进同一种卡片里。``margins`` 只给并排两列
    这类宽度紧张的卡片收紧内边距用。
    """

    card = QFrame()
    card.setObjectName("settingsOptionCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(*margins)
    layout.setSpacing(SETTINGS_CARD_SPACING)
    if heading:
        layout.addWidget(card_heading(heading))
    if content is not None:
        layout.addLayout(content)
    return card


def card_body(card: QFrame) -> QVBoxLayout:
    """返回 option_card() 生成卡片的纵向布局，供需要动态追加行的页面使用。"""

    layout = card.layout()
    if not isinstance(layout, QVBoxLayout):
        raise TypeError("card_body 只接受 option_card() 生成的卡片")
    return layout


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


def int_row(
    owner: Any,
    attr: str,
    label: str,
    low: int,
    high: int,
    placeholder: str | None = None,
) -> SettingsRow:
    """一行整数输入框（带范围校验），并挂到 owner 的属性上。"""

    edit = QLineEdit()
    edit.setValidator(QIntValidator(low, high, edit))
    if placeholder is not None:
        edit.setPlaceholderText(placeholder)
    setattr(owner, attr, edit)
    return settings_row(label, edit)
