"""样式表片段：全项目 QSS 的唯一来源。"""

from __future__ import annotations

from free_app.ui import theme as _t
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
    DARK_PRESSED_VGRAD,
    FONT_TITLE,
    GREEN_DIAG,
    GREEN_VGRAD,
    GREEN_VGRAD_HOVER,
    RED_VGRAD,
    RED_VGRAD_HOVER,
    TEXT_HEADING,
    WEIGHT_BOLD,
)

UNIFIED_FORM_CONTROLS_QSS = (
    "            QLineEdit, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                border: 1px solid {_t.BORDER};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                color: {_t.TEXT};\n"
    f"                selection-background-color: {_t.BRAND_WASH};\n"
    "            }\n"
    "            QLineEdit, QSpinBox, QDoubleSpinBox {\n"
    f"                min-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                max-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                padding: 0 {_t.PAD_SM}px;\n"
    "            }\n"
    "            QTextEdit, QPlainTextEdit {\n"
    f"                padding: {_t.PAD_XS}px {_t.PAD_SM}px;\n"
    "            }\n"
    "            QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QTextEdit:hover, QPlainTextEdit:hover {\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                border-color: {_t.BRAND_LINE_HOVER};\n"
    "            }\n"
    "            QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                border: 2px solid {_t.BRAND};\n"
    "            }\n"
)

# 下拉框（基础、下拉箭头、弹层列表视图）。所有页面共用。

UNIFIED_COMBO_QSS = (
    "            QComboBox {\n"
    f"                min-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                max-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                padding: 0 34px 0 {_t.PAD_SM}px;\n"
    f"                border: 1px solid {_t.BORDER};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                color: {_t.TEXT};\n"
    f"                selection-background-color: {_t.BRAND_WASH};\n"
    "            }\n"
    "            QComboBox:hover {\n"
    f"                border-color: {_t.BRAND_LINE_HOVER};\n"
    f"                background: {_t.SURFACE_CARD};\n"
    "            }\n"
    "            QComboBox::down-arrow {\n"
    "                image: none;\n"
    "                width: 0px;\n"
    "                height: 0px;\n"
    "            }\n"
    "            QComboBox:focus {\n"
    f"                border: 2px solid {_t.BRAND};\n"
    f"                background: {_t.SURFACE_CARD};\n"
    "            }\n"
    "            QComboBox::drop-down {\n"
    "                subcontrol-origin: padding;\n"
    "                subcontrol-position: top right;\n"
    "                width: 32px;\n"
    "                border: none;\n"
    "                border-left: none;\n"
    f"                border-top-right-radius: {_t.RADIUS_MD}px;\n"
    f"                border-bottom-right-radius: {_t.RADIUS_MD}px;\n"
    f"                background: {_t.SURFACE_CARD};\n"
    "            }\n"
    "            QComboBox QAbstractItemView {\n"
    f"                min-width: {_t.BUTTON_MIN_WIDTH_WIDE}px;\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                color: {_t.TEXT_SECTION};\n"
    f"                border: 1px solid {_t.BORDER_STRONG};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                padding: {_t.GAP_SM}px;\n"
    "                outline: 0;\n"
    f"                selection-background-color: {_t.BRAND_WASH};\n"
    f"                selection-color: {_t.BRAND_TEXT};\n"
    "            }\n"
    "            QComboBox QAbstractItemView::item {\n"
    f"                min-height: {_t.CONTROL_HEIGHT_COMPACT}px;\n"
    f"                padding: 0 {_t.PAD_SM}px;\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    "            }\n"
    "            QComboBox QAbstractItemView::item:hover {\n"
    f"                background: {_t.BRAND_WASH_HOVER};\n"
    f"                color: {_t.BRAND_TEXT};\n"
    "            }\n"
)

# 复选框（基础 + 指示器）。动作编辑器共用。

UNIFIED_CHECKBOX_QSS = (
    "            QCheckBox {\n"
    f"                color: {_t.TEXT};\n"
    f"                spacing: {_t.PAD_XS}px;\n"
    "            }\n"
    "            QCheckBox::indicator {\n"
    "                width: 18px;\n"
    "                height: 18px;\n"
    f"                border: 2px solid {_t.BORDER_STRONG};\n"
    f"                border-radius: {_t.RADIUS_SM}px;\n"
    f"                background: {_t.SURFACE_CARD};\n"
    "            }\n"
    "            QCheckBox::indicator:checked {\n"
    f"                background: {GREEN_DIAG};\n"
    f"                border-color: {_t.BRAND};\n"
    "            }\n"
    "            QCheckBox::indicator:hover {\n"
    f"                border-color: {_t.BRAND_LINE_HOVER};\n"
    "            }\n"
)

# 通用按钮：**六个语义角色**，每个角色三态（常态 / 悬停 / 按下）。
#
# 角色名即 objectName，定义在 ``ui_tokens``（BUTTON_*）。控件通过
# ``ui_common`` 的工厂函数设置角色，两侧不会各写一遍字符串字面量。
#
# 所有角色共用同一套几何（高度 / 圆角 / 内边距 / 字重），差异只在配色，
# 因此按钮不会因角色不同而在成排布局里跳动。

_GEOMETRY_QSS = (
    "            QPushButton, QToolButton {\n"
    f"                min-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                min-width: {_t.BUTTON_WIDTH_BACK}px;\n"
    f"                padding: 0 {_t.PAD_MD}px;\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                font-weight: {_t.WEIGHT_SEMIBOLD};\n"
    "            }\n"
)

_STATE_QSS = (
    "            QPushButton:disabled, QToolButton:disabled {\n"
    f"                color: {_t.TEXT_DISABLED};\n"
    f"                background: {_t.SURFACE_DISABLED};\n"
    f"                border-color: {_t.BORDER_FAINT};\n"
    "            }\n"
)

# 次要按钮：浅绿，最常用的默认外观。
_SECONDARY_QSS = (
    f"            QPushButton#{BUTTON_SECONDARY} {{\n"
    f"                color: {_t.BRAND_TEXT_SOFT};\n"
    f"                background: {_t.BRAND_FILL};\n"
    f"                border: 1px solid {_t.BRAND_LINE_SOFT};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_SECONDARY}:hover {{\n"
    f"                background: {_t.BRAND_WASH};\n"
    f"                border-color: {_t.BRAND_LINE_HOVER};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_SECONDARY}:pressed {{\n"
    f"                background: {_t.BRAND_WASH_PRESSED};\n"
    f"                border-color: {_t.BRAND_LINE};\n"
    "            }\n"
    # 可切换的次要按钮：选中时实心主色（原「显示坐标」工具按钮）。
    f"            QPushButton#{BUTTON_SECONDARY}:checked {{\n"
    f"                color: {_t.TEXT_ON_BRAND};\n"
    f"                background: {_t.BRAND};\n"
    f"                border-color: {_t.BRAND};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_SECONDARY}:checked:hover {{\n"
    f"                background: {_t.BRAND_DARK};\n"
    f"                border-color: {_t.BRAND_DARK};\n"
    "            }\n"
)

# 主按钮：绿色渐变，白字。:default 一并纳入，让对话框默认按钮自动获得同款。
_PRIMARY_QSS = (
    f"            QPushButton#{BUTTON_PRIMARY}, QPushButton:default {{\n"
    f"                min-width: {_t.BUTTON_WIDTH_NARROW}px;\n"
    f"                padding: 0 {_t.PAD_LG}px;\n"
    f"                color: {_t.TEXT_ON_BRAND};\n"
    f"                background: {GREEN_VGRAD};\n"
    "                border: none;\n"
    "            }\n"
    f"            QPushButton#{BUTTON_PRIMARY}:hover, QPushButton:default:hover {{\n"
    f"                background: {GREEN_VGRAD_HOVER};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_PRIMARY}:pressed, QPushButton:default:pressed {{\n"
    f"                background: {DARK_PRESSED_VGRAD};\n"
    "            }\n"
)

# 中性按钮：浅灰，用于取消 / 返回这类"退出"语义。
_NEUTRAL_QSS = (
    f"            QPushButton#{BUTTON_NEUTRAL} {{\n"
    f"                color: {_t.TEXT_BUTTON};\n"
    f"                background: {_t.SURFACE_SUBTLE};\n"
    f"                border: 1px solid {_t.BORDER};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_NEUTRAL}:hover {{\n"
    f"                background: {_t.BRAND_WASH_HOVER};\n"
    f"                border-color: {_t.BRAND_LINE_HOVER};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_NEUTRAL}:pressed {{\n"
    f"                background: {_t.BRAND_WASH_PRESSED};\n"
    "            }\n"
)

# 危险按钮：浅红，不可逆操作。
_DANGER_QSS = (
    f"            QPushButton#{BUTTON_DANGER} {{\n"
    f"                color: {_t.DANGER_TEXT};\n"
    f"                background: {_t.DANGER_FILL};\n"
    f"                border: 1px solid {_t.DANGER_LINE};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_DANGER}:hover {{\n"
    f"                background: {_t.DANGER_FILL_HOVER};\n"
    f"                border-color: {_t.DANGER_LINE_HOVER};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_DANGER}:pressed {{\n"
    f"                background: {_t.DANGER_FILL_PRESSED};\n"
    f"                border-color: {_t.DANGER_LINE_PRESSED};\n"
    "            }\n"
)

# 运行按钮：蓝色实心，用于"运行 / 试运行"这类与保存区分开的操作。
_RUN_QSS = (
    f"            QPushButton#{BUTTON_RUN} {{\n"
    f"                color: {_t.TEXT_ON_BRAND};\n"
    f"                background: {_t.RUN_BLUE};\n"
    f"                border: 1px solid {_t.RUN_BLUE};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_RUN}:hover {{\n"
    f"                background: {_t.RUN_BLUE_HOVER};\n"
    f"                border-color: {_t.RUN_BLUE_HOVER};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_RUN}:pressed {{\n"
    f"                background: {_t.RUN_BLUE_PRESSED};\n"
    f"                border-color: {_t.RUN_BLUE_PRESSED};\n"
    "            }\n"
)

# 停止按钮：红色渐变。主页"停止"与调试视图"停止"共用同一角色。
_STOP_QSS = (
    f"            QPushButton#{BUTTON_STOP} {{\n"
    f"                color: {_t.TEXT_ON_BRAND};\n"
    f"                background: {RED_VGRAD};\n"
    "                border: none;\n"
    "            }\n"
    f"            QPushButton#{BUTTON_STOP}:hover {{\n"
    f"                background: {RED_VGRAD_HOVER};\n"
    "            }\n"
    f"            QPushButton#{BUTTON_STOP}:disabled {{\n"
    f"                color: {_t.TEXT_DISABLED};\n"
    f"                background: {_t.SURFACE_DISABLED};\n"
    f"                border: 1px solid {_t.BORDER_FAINT};\n"
    "            }\n"
)

# 主页执行按钮的四种运行状态，通过 [runState] 动态属性切换。
# 仅覆盖配色，几何仍由上面的角色规则决定。
_RUNSTATE_QSS = (
    f'            QPushButton[runState="busy"]:disabled {{\n'
    f"                color: {_t.TEXT_MUTED_ALT};\n"
    f"                background: {_t.SURFACE_DISABLED};\n"
    f"                border-color: {_t.BORDER};\n"
    "            }\n"
    f'            QPushButton[runState="stop"] {{\n'
    f"                color: {_t.TEXT_ON_BRAND};\n"
    f"                background: {_t.DANGER_SOLID};\n"
    f"                border: 1px solid {_t.DANGER_SOLID};\n"
    "            }\n"
    f'            QPushButton[runState="stop"]:hover {{\n'
    f"                background: {_t.DANGER_SOLID_HOVER};\n"
    f"                border-color: {_t.DANGER_SOLID_HOVER};\n"
    "            }\n"
    f'            QPushButton[runState="stop"]:pressed {{\n'
    f"                background: {_t.DANGER_SOLID_PRESSED};\n"
    f"                border-color: {_t.DANGER_SOLID_PRESSED};\n"
    "            }\n"
    f'            QPushButton[runState="stopping"]:disabled {{\n'
    f"                color: {_t.WARN_TEXT};\n"
    f"                background: {_t.WARN_FILL_DEEP};\n"
    f"                border-color: {_t.WARN_LINE_ALT};\n"
    "            }\n"
)

UNIFIED_BUTTONS_QSS = (
    _GEOMETRY_QSS
    + _STATE_QSS
    + _SECONDARY_QSS
    + _PRIMARY_QSS
    + _NEUTRAL_QSS
    + _DANGER_QSS
    + _RUN_QSS
    + _STOP_QSS
    + _RUNSTATE_QSS
)

# 页面级样式表的唯一入口：所有公共控件的基础规则，

# 按固定顺序排列，使页面无法为同一公共控件追加第二条

# 略有不同的基础规则。

COMMON_CONTROLS_QSS = (
    UNIFIED_FORM_CONTROLS_QSS
    + UNIFIED_COMBO_QSS
    + UNIFIED_CHECKBOX_QSS
    + UNIFIED_BUTTONS_QSS
)

# 嵌入式面板（查看器、对话框、任务管理页）的公共部分：透明背景。

PANEL_BASE_QSS = (
    f"            QWidget {{ background: transparent; color: {_t.TEXT}; }}\n"
)

# 面板内的白色圆角内容区：JSON/运行日志文本框与 UI 树共用同一外观。

PANEL_CONTENT_QSS = (
    "            QPlainTextEdit, QTreeWidget {\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                border: 1px solid {_t.BORDER};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                color: {_t.TEXT_SECTION};\n"
    "                outline: 0;\n"
    "            }\n"
    "            QPlainTextEdit {\n"
    f"                padding: {_t.PAD_MD}px;\n"
    f"                selection-background-color: {_t.BRAND_WASH};\n"
    f"                font-size: {_t.FONT_MD}px;\n"
    "            }\n"
    "            QTreeWidget::item {\n"
    "                min-height: 28px;\n"
    f"                padding: {_t.RADIUS_SM}px {_t.PAD_XS}px;\n"
    "                border: none;\n"
    "            }\n"
    "            QTreeWidget::item:selected {\n"
    f"                background: {_t.BRAND_WASH};\n"
    f"                color: {_t.BRAND_TEXT};\n"
    "            }\n"
    "            QTreeWidget::item:hover {\n"
    f"                background: {_t.BRAND_WASH_HOVER};\n"
    "            }\n"
)

# 设置页与所有应用视图共用的细滚动条。

SCROLLBAR_QSS = (
    "            QScrollBar:vertical {\n"
    f"                width: {_t.GAP_SM}px;\n"
    f"                margin: {_t.RADIUS_SM}px 2px {_t.RADIUS_SM}px 0;\n"
    "                background: transparent;\n"
    "            }\n"
    "            QScrollBar:horizontal {\n"
    f"                height: {_t.GAP_SM}px;\n"
    f"                margin: 0 {_t.RADIUS_SM}px 2px {_t.RADIUS_SM}px;\n"
    "                background: transparent;\n"
    "            }\n"
    "            QScrollBar::handle:vertical, QScrollBar::handle:horizontal {\n"
    f"                min-height: {_t.PAD_LG}px;\n"
    f"                min-width: {_t.PAD_LG}px;\n"
    f"                border-radius: {_t.RADIUS_SM}px;\n"
    f"                background: {_t.BRAND_TRACK};\n"
    "            }\n"
    "            QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {\n"
    f"                background: {_t.BRAND_TRACK_HOVER};\n"
    "            }\n"
    "            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,\n"
    "            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {\n"
    "                width: 0; height: 0; border: none; background: transparent;\n"
    "            }\n"
    "            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical,\n"
    "            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {\n"
    "                background: transparent;\n"
    "            }\n"
)

# 父控件使用透明背景时，保持系统消息框可读。

# 没有这些规则，Windows 可能在保留应用深色文字颜色的同时

# 暴露出黑色对话框主体。

MESSAGE_BOX_QSS = (
    "            QMessageBox, QMessageBox QWidget {\n"
    f"                background: {_t.SURFACE_PAGE_ALT};\n"
    f"                color: {_t.TEXT};\n"
    "            }\n"
    "            QMessageBox QLabel {\n"
    f"                background: {_t.SURFACE_PAGE_ALT};\n"
    f"                color: {_t.TEXT};\n"
    "            }\n"
    "            QMessageBox QPushButton {\n"
    f"                min-width: 72px;\n"
    f"                min-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                padding: 0 {_t.GAP_LG}px;\n"
    f"                border: 1px solid {_t.BORDER};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                color: {_t.TEXT_BUTTON};\n"
    f"                font-weight: {_t.WEIGHT_SEMIBOLD};\n"
    "            }\n"
    "            QMessageBox QPushButton:hover {\n"
    f"                background: {_t.BRAND_WASH_HOVER};\n"
    f"                border-color: {_t.BRAND_LINE_HOVER};\n"
    "            }\n"
    "            QMessageBox QPushButton:pressed {\n"
    f"                background: {_t.BRAND_WASH_PRESSED};\n"
    f"                border-color: {_t.BRAND_LINE};\n"
    "            }\n"
    f"            QMessageBox QPushButton#{_t.BUTTON_DIALOG} {{\n"
    f"                min-width: 96px;\n"
    f"                min-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                padding: 0 {_t.PAD_MD}px;\n"
    "            }\n"
    "            QMessageBox QPushButton:default {\n"
    f"                min-width: 96px;\n"
    f"                min-height: {_t.CONTROL_HEIGHT}px;\n"
    f"                padding: 0 {_t.PAD_MD}px;\n"
    f"                color: {_t.TEXT_ON_BRAND};\n"
    f"                background: {GREEN_VGRAD};\n"
    "                border: none;\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                font-weight: {_t.WEIGHT_SEMIBOLD};\n"
    "            }\n"
    "            QMessageBox QPushButton:default:hover {\n"
    f"                background: {GREEN_VGRAD_HOVER};\n"
    "            }\n"
    "            QMessageBox QPushButton:default:pressed {\n"
    f"                background: {DARK_PRESSED_VGRAD};\n"
    "            }\n"
)

# 面板小标签。多个对话框/控件共用。

CARD_TITLE_QSS = (
    "            QLabel#settingsCardTitle {\n"
    f"                color: {_t.TEXT_SECTION};\n"
    f"                font-size: {_t.FONT_LG}px;\n"
    f"                font-weight: {_t.WEIGHT_SEMIBOLD};\n"
    f"                padding: {_t.RADIUS_SM}px 0;\n"
    "            }\n"
)

OCR_FEEDBACK_QSS = (
    "            QLabel#settingsOcrFeedback {\n"
    f"                color: {_t.TEXT_MUTED_ALT};\n"
    f"                font-size: {_t.FONT_SM}px;\n"
    f"                padding: {_t.RADIUS_SM}px {_t.PAD_XS}px;\n"
    f"                background: {_t.SURFACE_SUBTLE};\n"
    f"                border-radius: {_t.RADIUS_SM}px;\n"
    "            }\n"
)

# SettingsComboBox 自绘下拉弹层，而非使用 Qt 原生弹层。

# 该弹层的公共下拉样式也统一放在这里。

COMBO_POPUP_QSS = f"""

    QFrame#settingsComboPopup {{
        background: transparent;
        border: none;
    }}

    QListWidget#settingsComboPopupList {{
        background: transparent;
        border: none;
        outline: none;
        padding: 0;
        color: {_t.TEXT_SECTION};
    }}

    QListWidget#settingsComboPopupList::item {{
        min-height: {_t.CONTROL_HEIGHT_COMPACT}px;
        padding: 0 {_t.PAD_SM}px;
        border-radius: {_t.RADIUS_MD}px;
    }}

    QListWidget#settingsComboPopupList::item:hover {{
        background: {_t.BRAND_WASH_HOVER};
        color: {_t.BRAND_TEXT};
    }}

    QListWidget#settingsComboPopupList::item:selected {{
        background: {_t.BRAND_WASH};
        color: {_t.BRAND_TEXT};
    }}

    QListWidget#settingsComboPopupList::corner {{
        width: 0;
        height: 0;
        background: transparent;
        border: none;
    }}

    QListWidget#settingsComboPopupList QAbstractScrollArea::corner {{
        background: transparent;
        border: none;
    }}

    QListWidget#settingsComboPopupList QScrollBar:vertical {{
        width: {_t.GAP_SM}px;
        margin: {_t.RADIUS_SM}px 2px {_t.RADIUS_SM}px 0;
        background: transparent;
    }}

    QListWidget#settingsComboPopupList QScrollBar::handle:vertical {{
        min-height: {_t.PAD_LG}px;
        border-radius: {_t.RADIUS_SM}px;
        background: {_t.BRAND_TRACK};
    }}

    QListWidget#settingsComboPopupList QScrollBar::add-line:vertical,
    QListWidget#settingsComboPopupList QScrollBar::sub-line:vertical {{
        height: 0;
        border: none;
        background: transparent;
    }}

"""

# 通用列表控件：设置页与任务管理页共用同一 objectName，
# 因此样式必须放在这里——放在任一页面的样式表里，另一页就取不到。

LIST_QSS = (
    "            QListWidget#settingsTaskList {\n"
    f"                background: {_t.SURFACE_SUBTLE};\n"
    f"                border: 1px solid {_t.BORDER_SOFT};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                padding: {_t.RADIUS_SM}px;\n"
    "                outline: 0;\n"
    "            }\n"
    "            QListWidget#settingsTaskList::item {\n"
    f"                background: {_t.SURFACE_SUBTLE};\n"
    f"                border: 1px solid {_t.BORDER_SOFT};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    f"                padding: {_t.PAD_SM}px {_t.GAP_LG}px;\n"
    f"                color: {_t.TEXT_SECTION};\n"
    f"                margin-bottom: {_t.RADIUS_SM}px;\n"
    "            }\n"
    "            QListWidget#settingsTaskList::item:hover {\n"
    f"                background: {_t.BRAND_WASH_HOVER};\n"
    f"                border-color: {_t.BRAND_LINE_SOFT};\n"
    "            }\n"
    "            QListWidget#settingsTaskList::item:selected {\n"
    f"                background: {_t.BRAND_FILL};\n"
    f"                border: 1px solid {_t.BRAND_LINE};\n"
    f"                color: {_t.BRAND_TEXT};\n"
    "                outline: none;\n"
    "            }\n"
)


# ================================================ 尺寸尺度

ROW_BUTTON_HEIGHT = CONTROL_HEIGHT
MAIN_ACTION_BUTTON_WIDTH = BUTTON_WIDTH
MAIN_ICON_BUTTON_WIDTH = BUTTON_WIDTH_ICON
TOOL_BUTTON_WIDTH = BUTTON_WIDTH_NARROW
BACK_BUTTON_WIDTH = BUTTON_WIDTH_BACK
WIDE_BUTTON_MIN_WIDTH = BUTTON_MIN_WIDTH_WIDE
OUTLINE_COMBO_WIDTH = COMBO_WIDTH_NARROW


# ------------------------------------------------ 页面级样式前缀
# 二级页面（设置 / 任务管理）页头标题。主页的 titleLabel 与 brandLabel 是
# 主页独有，不进公共样式。
PAGE_TITLE_QSS = (
    "            QLabel#settingsPageTitle {\n"
    f"                color: {TEXT_HEADING};\n"
    f"                font-size: {FONT_TITLE}px;\n"
    f"                font-weight: {WEIGHT_BOLD};\n"
    "            }\n"
)

# 页面级样式表的公共前缀：消息框、滚动条、全部公共控件规则与页头标题。
# 各页面在此之后追加自己的例外规则。
PAGE_BASE_QSS = MESSAGE_BOX_QSS + SCROLLBAR_QSS + COMMON_CONTROLS_QSS + PAGE_TITLE_QSS


# 分页与分组标题：section_heading() 生成的控件样式，设置页与任务管理页共用。
SECTION_QSS = (
    "            QLabel#settingsSectionTitle {\n"
    f"                color: {_t.TEXT};\n"
    f"                font-size: {_t.FONT_XL}px;\n"
    f"                font-weight: {_t.WEIGHT_BOLD};\n"
    "            }\n"
    "            QLabel#settingsSectionSubtitle {\n"
    f"                color: {_t.TEXT_MUTED_ALT};\n"
    f"                font-size: {_t.FONT_SM}px;\n"
    "            }\n"
    "            QLabel#settingsSectionNote {\n"
    f"                color: {_t.TEXT_MUTED_ALT};\n"
    f"                font-size: {_t.FONT_XS}px;\n"
    "            }\n"
    "            QLabel#settingsGroupTitle {\n"
    f"                color: {_t.TEXT_SECTION};\n"
    f"                font-size: {_t.FONT_MD}px;\n"
    f"                font-weight: {_t.WEIGHT_SEMIBOLD};\n"
    "            }\n"
    # 表单标签：设置页所有「标签 + 控件」行共用的排版，四个分页不再各写一套。
    "            QLabel#settingsFormLabel {\n"
    f"                color: {_t.TEXT_LABEL};\n"
    f"                font-size: {_t.FONT_MD}px;\n"
    "            }\n"
)

# 设置页的行样式：任务执行与 OCR 模型两页共用同一种「卡片内的行」，
# 行高、内边距、圆角与分隔线因此完全一致。
SETTINGS_ROWS_QSS = (
    "            QFrame#settingsListRow {\n"
    f"                background: {_t.SURFACE_SUBTLE};\n"
    f"                border: 1px solid {_t.BORDER_SOFT};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    "            }\n"
    "            QFrame#settingsListRow:hover {\n"
    f"                background: {_t.BRAND_WASH_HOVER};\n"
    f"                border-color: {_t.BRAND_LINE_SOFT};\n"
    "            }\n"
    "            QFrame#settingsListRow[selected=\"true\"] {\n"
    f"                background: {_t.BRAND_FILL};\n"
    f"                border-color: {_t.BRAND_LINE};\n"
    "            }\n"
    "            QFrame#settingsTableHeader {\n"
    "                background: transparent;\n"
    "                border: 1px solid transparent;\n"
    "            }\n"
)

# 设置页排版：字号与字重集中在这里，页面自己的样式表不再各写一遍。
# 放在对话框样式表末尾，因此覆盖前面按颜色/几何定义的规则。
SETTINGS_TYPO_QSS = (
    "            QDialog QPushButton, QDialog QToolButton {\n"
    f"                font-size: {_t.SETTINGS_FONT_BODY}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_MEDIUM};\n"
    "            }\n"
    "            QDialog QLineEdit, QDialog QComboBox {\n"
    f"                font-size: {_t.SETTINGS_FONT_BODY}px;\n"
    "            }\n"
    "            QLabel#settingsSectionTitle {\n"
    f"                font-size: {_t.SETTINGS_FONT_TITLE}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_STRONG};\n"
    "            }\n"
    "            QLabel#settingsCardTitle, QLabel#settingsGroupTitle {\n"
    f"                font-size: {_t.SETTINGS_FONT_HEADING}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_STRONG};\n"
    "            }\n"
    "            QLabel#settingsFormLabel {\n"
    f"                font-size: {_t.SETTINGS_FONT_BODY}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_REGULAR};\n"
    "            }\n"
    "            QLabel#settingsRunLabel {\n"
    f"                font-size: {_t.SETTINGS_FONT_BODY}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_MEDIUM};\n"
    "            }\n"
    "            QLabel#settingsModelName {\n"
    f"                font-size: {_t.SETTINGS_FONT_HEADING}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_MEDIUM};\n"
    "            }\n"
    "            QLabel#settingsColumnTitle {\n"
    f"                font-size: {_t.SETTINGS_FONT_META}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_STRONG};\n"
    "            }\n"
    "            QLabel#settingsRetryId, QLabel#settingsModelSize {\n"
    f"                font-size: {_t.SETTINGS_FONT_META}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_REGULAR};\n"
    "            }\n"
    "            QLabel#settingsCompletionState {\n"
    f"                font-size: {_t.SETTINGS_FONT_META}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_MEDIUM};\n"
    "            }\n"
    "            QLabel#settingsSectionNote {\n"
    f"                font-size: {_t.SETTINGS_FONT_META}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_REGULAR};\n"
    "            }\n"
    "            QListWidget#settingsNav::item {\n"
    f"                font-size: {_t.SETTINGS_FONT_BODY}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_MEDIUM};\n"
    "            }\n"
    "            QListWidget#settingsNav::item:selected {\n"
    f"                font-weight: {_t.WEIGHT_UI_STRONG};\n"
    "            }\n"
    "            QRadioButton#settingsModelRadio {\n"
    f"                font-size: {_t.SETTINGS_FONT_BODY}px;\n"
    f"                font-weight: {_t.WEIGHT_UI_MEDIUM};\n"
    "            }\n"
)

