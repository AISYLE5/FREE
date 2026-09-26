"""主页：任务列表（拖拽排序）、页头与设备状态、运行日志面板。"""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDropEvent,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import free_app.ui.theme as _t
import free_app.ui.theme_qss as _theme_qss
from free_app.core.models import TaskDefinition
from free_app.device.adb import AdbClient
from free_app.device.mumu import MuMuError
from free_app.ui.common import (
    MAIN_ACTION_BUTTON_WIDTH,
    PAGE_BASE_QSS,
    refresh_style,
    secondary_button,
)
from free_app.ui.layout import (
    PANEL_HEADER_HEIGHT,
    PANEL_LEFT_WIDTH,
    horizontal_divider,
    vertical_divider,
)


def build_app_icon() -> QIcon:
    """程序化绘制小尺寸多分辨率 FREE 图标，不依赖外部资源文件。"""

    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_t.BRAND))
        inset = max(1.0, size * 0.06)
        painter.drawRoundedRect(
            QRectF(inset, inset, size - inset * 2, size - inset * 2),
            size * 0.18,
            size * 0.18,
        )
        painter.setPen(QColor(_t.TEXT_ON_BRAND))
        painter.setFont(
            QFont(_t.FONT_FAMILY, max(8, int(size * 0.54)), QFont.Weight.Bold)
        )
        painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "F")
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def build_settings_icon() -> QIcon:
    """程序化绘制齿轮图标：描边轮廓 + 中心圆环，不依赖字体字形。

    参照线性图标的画法：整条轮廓用圆角粗描边，齿顶平直、齿根用圆角转折，
    中心另画一个圆环。描边路径取线宽中心线，所以半径要内缩半个线宽，
    否则边缘会被位图边界裁掉。
    """
    import math

    def point(
        cx: float, cy: float, radius: float, degrees: float
    ) -> tuple[float, float]:
        rad = math.radians(degrees)
        return cx + math.cos(rad) * radius, cy + math.sin(rad) * radius

    icon = QIcon()
    teeth = 8
    step = 360.0 / teeth
    for size in (16, 24, 32, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        center = size / 2.0
        # 线宽随尺寸缩放，小图标保持 1.6px 下限以免糊成实心块。
        stroke = max(1.6, size * 0.085)
        inset = stroke / 2.0 + size * 0.015
        r_tip = center - inset
        # 齿根只比齿顶浅一档：齿看起来厚实，不像花瓣。
        r_root = r_tip * 0.78
        r_ring = r_tip * 0.33

        # 齿顶宽、齿侧短、齿根窄，接近常见线性图标的方块齿。
        tip_half = step * 0.205
        side = step * 0.155
        root_gap = step - 2 * tip_half - 2 * side

        pen = QPen(QColor(_t.TEXT_LABEL))
        pen.setWidthF(stroke)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        path = QPainterPath()
        for i in range(teeth):
            angle = i * step
            a0 = angle - tip_half
            a1 = angle + tip_half
            a2 = a1 + side
            a3 = a2 + root_gap
            a4 = a3 + side
            for j, (radius, deg) in enumerate(
                (
                    (r_tip, a0),
                    (r_tip, a1),
                    (r_root, a2),
                    (r_root, a3),
                    (r_tip, a4),
                )
            ):
                x, y = point(center, center, radius, deg)
                if i == 0 and j == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
        path.closeSubpath()
        painter.drawPath(path)

        # 中心圆环：与外轮廓同一支画笔。
        painter.drawEllipse(
            QRectF(center - r_ring, center - r_ring, r_ring * 2, r_ring * 2)
        )
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class _TaskList(QListWidget):
    order_changed = Signal()

    def dropEvent(self, event: QDropEvent) -> None:
        super().dropEvent(event)
        self.order_changed.emit()


class MainPage(QWidget):
    """主页控件；数据由窗口通过 ``set_*`` 方法推入，操作请求以信号发出。"""

    task_order_changed = Signal()
    start_current_requested = Signal()
    start_all_requested = Signal()
    stop_requested = Signal()
    refresh_requested = Signal()
    settings_requested = Signal()
    task_manager_requested = Signal()

    _UI_TASK_NAMES = {
        "bilibili_exp": "哔哩哔哩 · 经验",
        "bilibili_pts": "哔哩哔哩 · 积分",
        "bilibili_share": "哔哩哔哩 · 分享",
        "xiaoheihe": "小黑盒",
        "hanserclub": "毛怪俱乐部",
    }
    _STATE_LABELS = {
        "pending": "待执行",
        "running": "运行中",
        "success": "已完成",
        "failed": "失败",
        "stopped": "已停止",
        "skipped": "未执行",
        "completed_today": "今日已完成",
    }
    # 任务状态不另设行色：QSS 里 `QListWidget#taskList::item` 的 color
    # 会覆盖 setForeground，逐状态上色实际从未生效。状态差异由第二行的
    # 状态文字承担，配色清单因此不必再为每个状态单独建一个颜色。

    def __init__(self, *, make_adb: Callable[[], AdbClient]) -> None:
        super().__init__()
        self.setObjectName("appRoot")
        self._make_adb = make_adb
        self.tasks: list[TaskDefinition] = []
        self.task_by_id: dict[str, TaskDefinition] = {}
        self.task_states: dict[str, str] = {}
        self._refresh_active = False
        self._refresh_started = 0.0
        self._build_ui()
        self._apply_style()

    # ------------------------------------------------------------------ 构建

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        # 与任务管理页同一套页头尺度：上边距、页头高度、到内容区的距离
        # 都取相同值，两页切换时内容区起点不移动。
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        header = QWidget()
        header.setFixedHeight(PANEL_HEADER_HEIGHT)
        header.setLayout(self._build_header())
        root_layout.addWidget(header)
        root_layout.addWidget(horizontal_divider())

        task_panel = QFrame()
        task_panel.setObjectName("surface")
        # 与任务管理页左板块同宽：两页共用一套三栏尺度，
        # 切换时板块边界不移动。
        task_panel.setFixedWidth(PANEL_LEFT_WIDTH)
        task_layout = QVBoxLayout(task_panel)
        task_layout.setContentsMargins(14, 14, 14, 14)
        task_layout.setSpacing(8)

        task_heading = QHBoxLayout()
        task_heading.setSpacing(8)
        task_title = QLabel("任务顺序")
        task_title.setObjectName("taskSectionTitle")
        task_title.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom
        )
        task_hint = QLabel("拖拽排序")
        task_hint.setObjectName("taskSortHint")
        task_hint.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom
        )
        self.task_meta_label = QLabel()
        self.task_meta_label.setObjectName("mutedLabel")
        task_heading.addWidget(task_title)
        task_heading.addWidget(task_hint)
        task_heading.addStretch(1)
        task_heading.addWidget(self.task_meta_label)
        task_layout.addLayout(task_heading)

        self.task_list = _TaskList()
        self.task_list.setObjectName("taskList")
        self.task_list.setSpacing(7)
        self.task_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.task_list.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.task_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.task_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.task_list.setDragEnabled(True)
        self.task_list.setAcceptDrops(True)
        self.task_list.order_changed.connect(self.task_order_changed.emit)
        task_layout.addWidget(self.task_list, 1)

        # 右侧是纯日志面板：只包含日志视图，不含状态徽标与进度区。
        log_panel = QFrame()
        log_panel.setObjectName("taskManagerRightPanel")
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.setSpacing(0)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        # 日志用等宽数字可读的最小档；字号取令牌，不再单独写磅值。
        log_font = QFont(_t.FONT_FAMILY)
        log_font.setPixelSize(_t.FONT_XS)
        self.log_view.setFont(log_font)
        log_layout.addWidget(self.log_view, 1)

        # 三板块与任务管理页同构：左板块 + 细分隔线 + 右板块，
        # 用显式分隔线而不是 QSplitter——两页的分隔因此是同一个像素宽度，
        # 切换时不会出现「线宽从 0 变成 2」的跳动。
        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(task_panel)
        body.addWidget(vertical_divider())
        body.addWidget(log_panel, 1)
        root_layout.addLayout(body, 1)

    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        # 与任务管理页页头同一套内边距：两页标题与按钮的基线因此一致，
        # 切换时页头内容不会上下移动。
        layout.setContentsMargins(28, 16, 28, 8)
        layout.setSpacing(12)
        brand = QLabel("FREE")
        brand.setObjectName("brandLabel")
        brand.setFixedWidth(76)
        # 品牌字按自身字号定高，不参与纵向拉伸——否则会被撑满页头高度，
        # 背景与选中区域跟着变大。
        brand.setFixedHeight(_t.FONT_TITLE + 12)
        brand.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        title_column = QVBoxLayout()
        title_column.setSpacing(1)
        title = QLabel("MuMu 自动化控制台")
        title.setObjectName("titleLabel")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("mutedLabel")
        title_column.addWidget(title)
        title_column.addWidget(self.subtitle_label)
        title_widget = QWidget()
        # 20px 的「MuMu 自动化控制台」实测约 201px，留出边距后需要 230px；
        # 210px 会把标题挤成省略号。
        title_widget.setFixedWidth(230)
        title_widget.setLayout(title_column)

        self.device_label = QLabel("设备：检查中…")
        self.device_label.setObjectName("deviceBadge")
        self.device_label.setProperty("state", "checking")
        self.device_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # 高度固定与按钮行对齐；宽度随状态文字自适应，
        # 否则长地址（如 127.0.0.1:16416）会被截成省略号。
        self.device_label.setFixedHeight(40)

        layout.addWidget(brand)
        layout.addWidget(title_widget)
        layout.addWidget(self.device_label)
        layout.addStretch(1)
        action_bar = QFrame()
        action_bar.setObjectName("mainActionBar")
        action_bar.setLayout(self._build_action_bar())
        # 只固定高度；宽度交给按钮内容决定。此前写死 640px，
        # 窄窗口下整条被挤出右边界，最右的设置图标只剩一半。
        action_bar.setFixedHeight(50)
        layout.addWidget(action_bar)
        return layout

    def _build_action_bar(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        # 与任务管理页页头同一套按钮模板：只定宽、高度由样式表决定，
        # 四个按钮同宽，执行状态切换只改文字不改几何，整排不会跳动。
        self.task_manager_button = secondary_button(
            "任务管理", width=MAIN_ACTION_BUTTON_WIDTH
        )
        self.task_manager_button.clicked.connect(self.task_manager_requested.emit)

        self.run_all_button = secondary_button(
            "执行全部", width=MAIN_ACTION_BUTTON_WIDTH
        )
        self.run_all_button.setProperty("runState", "idle")
        self.run_all_button.clicked.connect(self.start_all_requested.emit)

        self.start_button = secondary_button("执行", width=MAIN_ACTION_BUTTON_WIDTH)
        self.start_button.setProperty("runState", "idle")
        self.start_button.clicked.connect(self.start_current_requested.emit)

        self.refresh_button = secondary_button("刷新", width=MAIN_ACTION_BUTTON_WIDTH)
        self.refresh_button.clicked.connect(self.refresh_requested.emit)

        self.settings_button = QToolButton()
        self.settings_button.setObjectName("settingsButton")
        self.settings_button.setText("")
        # 用自绘图标而非 ⚙ 字符：符号字体在部分环境下缺字，
        # 会渲染成方框。宽度固定，高度交给样式表。
        self.settings_button.setIcon(build_settings_icon())
        # 与同排文字按钮等高（42px）的正方形按钮：宽高一起锁死，
        # 否则 QToolButton 会按样式表的 min-width 撑成竖长条。
        self.settings_button.setFixedSize(40, 40)
        # QToolButton 默认按样式表的 16px 取图标，齿轮会显得很小。
        self.settings_button.setIconSize(QSize(24, 24))
        self.settings_button.clicked.connect(self.settings_requested.emit)

        layout.addWidget(self.task_manager_button)
        layout.addWidget(self.run_all_button)
        layout.addWidget(self.start_button)
        layout.addWidget(self.refresh_button)
        layout.addWidget(self.settings_button)
        return layout

    def _apply_style(self) -> None:
        # 主页专有规则；取值全部来自 ui_tokens。
        # `[runState]` 的按钮状态配色已收敛到 ui_common 的公共按钮规则，
        # 此处不再重复定义。
        self.setStyleSheet(
            f"""
            QMainWindow, QWidget#appRoot {{
                background: {_t.SURFACE_PAGE};
                color: {_t.TEXT};
            }}
            QFrame#surface {{
                background: {_t.SURFACE_CARD};
                border: 1px solid {_t.BORDER_SOFT};
                border-radius: 0;
            }}
            QFrame#taskManagerRightPanel {{
                background: {_t.SURFACE_CARD};
            }}
            QFrame#mainActionBar {{
                background: transparent;
                border: none;
                border-radius: {_t.RADIUS_MD}px;
            }}
            QLabel#brandLabel {{
                color: {_t.BRAND};
                font-size: {_t.FONT_TITLE}px;
                font-weight: {_t.WEIGHT_BOLD};
                padding-right: 5px;
            }}
            QLabel#titleLabel {{
                color: {_t.TEXT};
                font-size: {_t.FONT_XL}px;
                font-weight: {_t.WEIGHT_BOLD};
            }}
            QLabel#taskSectionTitle {{
                color: {_t.TEXT};
                font-size: {_t.FONT_LG}px;
                font-weight: {_t.WEIGHT_BOLD};
            }}
            QLabel#taskSortHint {{
                color: {_t.TEXT_MUTED};
                font-size: {_t.FONT_SM}px;
            }}
            QLabel#mutedLabel {{
                color: {_t.TEXT_MUTED};
                font-size: {_t.FONT_XS}px;
            }}
            QLabel#deviceBadge {{
                padding: {_t.PAD_XS}px {_t.PAD_SM}px;
                border-radius: {_t.RADIUS_MD}px;
                font-weight: {_t.WEIGHT_BOLD};
            }}
            QLabel#deviceBadge[state="ready"] {{
                background: {_t.BRAND_TINT};
                color: {_t.BRAND_DEEP};
                border: 1px solid {_t.BRAND_LINE};
            }}
            QLabel#deviceBadge[state="checking"] {{
                background: {_t.WARN_FILL};
                color: {_t.WARN_TEXT};
                border: 1px solid {_t.WARN_LINE};
            }}
            QLabel#deviceBadge[state="error"] {{
                background: {_t.DANGER_FILL};
                color: {_t.DANGER_TEXT};
                border: 1px solid {_t.DANGER_LINE};
            }}
            QToolButton#settingsButton {{
                min-width: 40px;
                max-width: 40px;
                min-height: 40px;
                max-height: 40px;
                padding: 0;
                color: {_t.TEXT_LABEL};
                background: {_t.SURFACE_CARD};
                border: 1px solid {_t.BORDER};
                border-radius: {_t.RADIUS_MD}px;
            }}
            QToolButton#settingsButton:hover {{
                color: {_t.BRAND_DEEP};
                background: {_t.BRAND_TINT_SOFT};
                border-color: {_t.BRAND_LINE};
            }}
            QToolButton#settingsButton:pressed {{
                background: {_t.BRAND_TINT_STRONG};
                border-color: {_t.BRAND_LINE};
            }}
            QListWidget#taskList {{
                background: transparent;
                border: 0;
                outline: 0;
                padding: 2px 1px;
            }}
            QListWidget#taskList::item {{
                background: {_t.SURFACE_PAGE};
                border: 1px solid {_t.BORDER_SOFT};
                border-radius: {_t.RADIUS_MD}px;
                padding: 11px {_t.PAD_SM}px;
                color: {_t.TEXT};
            }}
            QListWidget#taskList::item:hover {{
                background: {_t.BRAND_TINT_SOFT};
                border-color: {_t.BRAND_LINE};
            }}
            QListWidget#taskList::item:selected {{
                background: {_t.BRAND_TINT};
                border: 1px solid {_t.BRAND};
                color: {_t.BRAND_DEEP};
                outline: none;
            }}
            QPlainTextEdit#logView {{
                background: {_t.SURFACE_PAGE};
                color: {_t.TEXT};
                border: 1px solid {_t.BORDER_SOFT};
                border-radius: 0;
                padding: 9px;
                selection-background-color: {_t.BRAND_TINT};
                selection-color: {_t.TEXT};
            }}
            QStatusBar {{
                background: {_t.SURFACE_SECTION};
                color: {_t.TEXT_MUTED};
                border-top: 1px solid {_t.BORDER_SOFT};
            }}
            """
            + _theme_qss.PANEL_DIVIDER_QSS
            + PAGE_BASE_QSS
        )

    # ------------------------------------------------------------ 数据显示

    def populate_tasks(self, *, select_first: bool) -> None:
        """按当前 ``tasks`` 重建任务列表。"""

        blocked = self.task_list.blockSignals(True)
        try:
            self.task_list.clear()
            self.task_meta_label.setText(f"{len(self.tasks)} 个任务")
            for task in self.tasks:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, task.id)
                item.setSizeHint(QSize(0, 70))
                self.task_list.addItem(item)
                self.update_task_item(task.id)
            if select_first and self.tasks:
                self.task_list.setCurrentRow(0)
        finally:
            self.task_list.blockSignals(blocked)

    def tasks_in_list(self) -> list[TaskDefinition]:
        """返回列表当前顺序对应的任务。"""

        ordered: list[TaskDefinition] = []
        for row in range(self.task_list.count()):
            task = self._task_from_item(self.task_list.item(row))
            if task is not None:
                ordered.append(task)
        return ordered

    def selected_task(self) -> TaskDefinition | None:
        return self._task_from_item(self.task_list.currentItem())

    def _task_from_item(self, item: QListWidgetItem | None) -> TaskDefinition | None:
        if item is None:
            return None
        return self.task_by_id.get(str(item.data(Qt.ItemDataRole.UserRole)))

    def display_task_name(self, task: TaskDefinition) -> str:
        return self._UI_TASK_NAMES.get(task.id, task.name)

    def update_task_item(self, task_id: str) -> None:
        for row in range(self.task_list.count()):
            item = self.task_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) != task_id:
                continue
            task = self.task_by_id[task_id]
            state = self.task_states.get(task_id, "pending")
            item.setText(
                f"{row + 1:02d}  {self.display_task_name(task)}\n"
                f"{self._STATE_LABELS.get(state, state)}  ·  {len(task.actions)} 个动作"
            )
            return

    def update_all_task_items(self) -> None:
        for task in self.tasks_in_list():
            self.update_task_item(task.id)

    def select_task_in_list(self, task_id: str) -> None:
        for row in range(self.task_list.count()):
            item = self.task_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == task_id:
                self.task_list.setCurrentRow(row)
                self.task_list.scrollToItem(item)
                return

    # ------------------------------------------------------------ 运行反馈

    def set_subtitle(self, text: str) -> None:
        self.subtitle_label.setText(text)

    def set_execution_controls(self, state: str, run_mode: str | None) -> None:
        if state in ("running", "stopping"):
            (
                active_text,
                active_enabled,
                inactive_text,
                inactive_enabled,
                active_state,
                inactive_state,
            ) = {
                "running": ("停止", True, "执行", False, "stop", "busy"),
                "stopping": ("正在停止…", False, "执行", False, "stopping", "busy"),
            }[state]
            active = self.run_all_button if run_mode == "batch" else self.start_button
            inactive = self.start_button if run_mode == "batch" else self.run_all_button
            active.setText(active_text)
            active.setEnabled(active_enabled)
            inactive.setText(inactive_text)
            inactive.setEnabled(inactive_enabled)
        else:
            self.run_all_button.setText("执行全部")
            self.run_all_button.setEnabled(True)
            self.start_button.setText("执行")
            self.start_button.setEnabled(True)
            active_state = "idle"
            inactive_state = "idle"

        self.run_all_button.setProperty(
            "runState",
            active_state if run_mode == "batch" and state != "idle" else inactive_state,
        )
        self.start_button.setProperty(
            "runState",
            active_state
            if run_mode == "single" and state != "idle"
            else inactive_state,
        )
        for button in (self.run_all_button, self.start_button):
            refresh_style(button)

    def set_task_enabled(self, enabled: bool) -> None:
        self.task_list.setEnabled(enabled)

    def clear_log(self) -> None:
        self.log_view.clear()

    # ------------------------------------------------------------ 设备状态

    def set_device_status(self, state: str, text: str, *, refresh: bool = True) -> None:
        self.device_label.setText(text)
        self.device_label.setProperty("state", state)
        if refresh:
            refresh_style(self.device_label)

    def mark_device_checking(self) -> None:
        self.set_device_status("checking", "设备：检查中…")

    def probe_device_status(self, settings: dict) -> tuple[str, str, str]:
        """在 GUI 线程之外执行：连接 MuMu 并探测设备状态。

        返回 ``(state, label_text, status_message)``；探测出现致命错误时
        抛出异常，由调用方呈现失败状态。
        """

        adb = self._make_adb()
        forwarded_address: str | None = None
        try:
            from free_app.ui import main_window as _mw

            forwarded_address = _mw.mumu_adb_address_from_settings(settings)
        except (MuMuError, OSError, ValueError, TypeError):
            forwarded_address = None
        if forwarded_address:
            # 连接失败不致命：随后的设备列表探测会呈现真实状态。
            with contextlib.suppress(Exception):
                adb.connect(forwarded_address)
        if not forwarded_address:
            raise MuMuError("MuMu 未返回动态 ADB 地址")
        devices = adb.list_devices()
        selected = next(
            (device for device in devices if device.serial == forwarded_address),
            None,
        )
        if selected and selected.state == "device":
            return "ready", f"MuMu · {selected.serial} · 可用", "MuMu ADB 设备可用"
        if selected:
            return (
                "error",
                f"MuMu · {selected.serial} · {selected.state}",
                "MuMu 设备当前不可用",
            )
        return "error", "MuMu · 未找到设备", "未找到可用 MuMu ADB 设备"

    # ------------------------------------------------------------ 刷新按钮

    def begin_refresh(self) -> None:
        self._refresh_active = True
        self.refresh_button.setEnabled(False)
        self.refresh_button.setText("刷新中…")

    def refresh_busy(self) -> bool:
        return self._refresh_active

    def mark_refresh_started(self, timestamp: float) -> None:
        self._refresh_started = timestamp

    def refresh_started_at(self) -> float:
        return self._refresh_started

    def restore_refresh_button(self) -> None:
        self._refresh_active = False
        self.refresh_button.setText("刷新")
        self.refresh_button.setEnabled(True)

    def set_refresh_enabled(self, enabled: bool) -> None:
        self.refresh_button.setEnabled(enabled)


UI_TASK_NAMES = MainPage._UI_TASK_NAMES


def task_display_name(task: TaskDefinition) -> str:
    """任务显示名（不依赖页面实例，供窗口日志复用）。"""

    return UI_TASK_NAMES.get(task.id, task.name)