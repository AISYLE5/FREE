"""「任务执行」分页：逐任务设置执行次数，并显示上次完成时间。

执行次数属于配置（随「保存」写盘），完成记录是运行时状态（直接读写记录文件，
不受对话框「取消保存」影响）；两者合并在同一页，一行一个任务，
列顺序与表头一一对齐。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from free_app.core.models import TaskDefinition
from free_app.services.task_completions import (
    completion_moment,
    completions_path,
    load_completions,
    reset_completion,
    reset_completions,
)
from free_app.ui.common import (
    ElidedLabel,
    ExecutionCountComboBox,
    QMessageBox,
    bool_combo,
    confirm_dialog,
    danger_button,
    expanding,
    mount_scrollable_page,
    outline_button,
    refresh_style,
    scrollable_page,
    section_heading,
    settings_form,
)
from free_app.ui.theme import BUTTON_SECONDARY, CONTROL_HEIGHT

OUTPUT_CLEAR_BUTTON_MIN_WIDTH = 118

# 任务执行表格的列宽：表头与数据行都用固定宽度，逐列严格对齐。
COLUMN_ID_WIDTH = 100
COLUMN_STATE_WIDTH = 140
# 下拉框与按钮的宽度由 QSS 的 [executionCount] / [completionReset] 规则锁死，
# 这两个常量是它们的“目标宽度”（含内边距与边框）。
COLUMN_COUNT_WIDTH = 120
COLUMN_RESET_WIDTH = 92
ROW_COLUMN_SPACING = 10


class CompletionPanel(QWidget):
    """「任务执行」分页：表头 + 任务行（完成状态 + 执行次数）与重置按钮。"""

    def __init__(
        self,
        settings_path: Path,
        tasks: Callable[[], list[TaskDefinition]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings_path = settings_path
        self._tasks = tasks
        self.rows_layout: QVBoxLayout
        self.empty_label: QLabel
        # 执行次数下拉框：与完成状态同处一行，由设置对话框在保存/脏检查时读取。
        self.execution_combos: dict[str, ExecutionCountComboBox] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        container, page, scroll, content, content_layout = scrollable_page()
        # 副标题只放短文本：QLabel 不换行时其最小宽度等于整行文字宽度，
        # 会把内容区撑得比视口宽而挤出横向滚动条。长说明一律用
        # setWordWrap(True) 的标签（换行标签的最小宽度很小）。
        content_layout.addWidget(
            section_heading("任务执行", note=date.today().strftime("%Y-%m-%d"))
        )

        # 顶部：是否让「执行全部」只跑今日未完成的任务。
        # 用与其他布尔设置一致的「开/关」下拉框（见 _make_bool_combo），
        # 不用复选框——设置页的布尔项统一走同一种控件。
        option_card = QFrame()
        option_card.setObjectName("settingsOptionCard")
        option_layout = QVBoxLayout(option_card)
        option_layout.setContentsMargins(20, 20, 20, 20)
        option_layout.setSpacing(10)

        option_form = settings_form(24)
        self.respect_today_completion = bool_combo(self, "respect_today_completion")
        # 标签用显式 QLabel：表单默认把标签贴在行顶，与 40px 高的下拉框
        # 放在一起时看起来偏高，这里显式声明垂直居中。
        option_label = QLabel("只执行今日未完成的项目")
        option_label.setObjectName("settingsFormLabel")
        option_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        # 表单行高由同排 40px 高的下拉框决定；标签给足最小高度后，
        # 文字才会与下拉框垂直居中，而不是贴在行顶。
        option_label.setMinimumHeight(CONTROL_HEIGHT + 2)
        expanding(option_label, vertical="preferred")
        option_form.addRow(option_label, self.respect_today_completion)
        option_layout.addLayout(option_form)
        content_layout.addWidget(option_card)

        # 任务行：名称 / id / 上次完成时间 / 执行次数 / 重置，表头与行同序对齐。
        self.rows: dict[str, tuple[QLabel, QPushButton]] = {}
        completion_card = QFrame()
        completion_card.setObjectName("settingsOptionCard")
        completion_layout = QVBoxLayout(completion_card)
        completion_layout.setContentsMargins(20, 20, 20, 20)
        completion_layout.setSpacing(10)
        self.rows_layout = completion_layout
        self.empty_label = QLabel("任务目录中没有可执行任务。")
        self.empty_label.setObjectName("settingsSectionNote")
        self.empty_label.setVisible(not self._tasks())
        completion_layout.addWidget(self.empty_label)
        completion_layout.addWidget(self.build_header())
        for task in self._tasks():
            completion_layout.addWidget(self.build_row(task.id, task.name))
        content_layout.addWidget(completion_card)

        # 说明文字与「重置全部完成时间」同一行：说明在左、按钮在右。
        # 用自动换行的标签，长句在窄窗口里折行，不会把内容区撑出横向滚动条。
        footer_row = QHBoxLayout()
        footer_row.setSpacing(16)
        execution_note = QLabel(
            "若执行次数为 3，如果第一次失败后将会重试该任务，直到成功，"
            "总尝试次数为 3。执行次数为 0 则不执行该任务。"
        )
        execution_note.setObjectName("settingsSectionNote")
        execution_note.setWordWrap(True)
        execution_note.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        footer_row.addWidget(execution_note, 1)

        self.reset_all_completions_button = danger_button(
            "重置全部完成时间", minimum_width=OUTPUT_CLEAR_BUTTON_MIN_WIDTH
        )
        self.reset_all_completions_button.clicked.connect(self.reset_all)
        footer_row.addWidget(
            self.reset_all_completions_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        content_layout.addLayout(footer_row)
        content_layout.addStretch(1)
        mount_scrollable_page(page, scroll, content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(container)

    @staticmethod
    def _row_layout(row: QWidget) -> QHBoxLayout:
        """任务行与表头共用的列几何，保证两者逐列对齐。"""

        layout = QHBoxLayout(row)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(ROW_COLUMN_SPACING)
        return layout

    def build_header(self) -> QFrame:
        """列标题行：名称 / id / 上次完成时间 / 执行次数 / 重置。"""

        header = QFrame()
        header.setObjectName("settingsRowHeader")
        layout = self._row_layout(header)

        name_title = QLabel("名称")
        name_title.setObjectName("settingsColumnTitle")
        expanding(name_title, vertical="preferred")
        layout.addWidget(name_title, 1)

        id_title = QLabel("id")
        id_title.setObjectName("settingsColumnTitle")
        id_title.setFixedWidth(COLUMN_ID_WIDTH)
        layout.addWidget(id_title)

        state_title = QLabel("上次完成时间")
        state_title.setObjectName("settingsColumnTitle")
        state_title.setFixedWidth(COLUMN_STATE_WIDTH)
        layout.addWidget(state_title)

        count_title = QLabel("执行次数")
        count_title.setObjectName("settingsColumnTitle")
        count_title.setFixedWidth(COLUMN_COUNT_WIDTH)
        layout.addWidget(count_title)

        reset_title = QLabel("重置完成时间")
        reset_title.setObjectName("settingsColumnTitle")
        reset_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        reset_title.setFixedWidth(COLUMN_RESET_WIDTH)
        layout.addWidget(reset_title)
        return header

    def build_row(self, task_id: str, task_name: str) -> QFrame:
        row = QFrame()
        row.setObjectName("settingsRetryRow")
        row_layout = self._row_layout(row)

        # 名称与状态都可能很长：用省略号标签，固定列宽下不会被硬裁切，
        # 也不会把整行撑出横向滚动条。
        name_label = ElidedLabel(task_name)
        name_label.setObjectName("settingsRunLabel")
        expanding(name_label, vertical="preferred")
        row_layout.addWidget(name_label, 1)

        # id 可能很长：用省略号标签，固定列宽下也不会被硬裁切。
        id_label = ElidedLabel(task_id)
        id_label.setObjectName("settingsRetryId")
        id_label.setFixedWidth(COLUMN_ID_WIDTH)
        row_layout.addWidget(id_label)

        state_label = ElidedLabel("")
        state_label.setObjectName("settingsCompletionState")
        state_label.setFixedWidth(COLUMN_STATE_WIDTH)
        row_layout.addWidget(state_label)

        execution_combo = ExecutionCountComboBox()
        # QSS 的全局 QComboBox 内边距会盖过 setFixedWidth，宽度由属性规则锁定。
        execution_combo.setProperty("executionCount", True)
        execution_combo.setFixedWidth(COLUMN_COUNT_WIDTH)
        row_layout.addWidget(execution_combo)
        self.execution_combos[task_id] = execution_combo

        reset_button = outline_button("重置", object_name=BUTTON_SECONDARY)
        reset_button.setProperty("completionReset", True)
        reset_button.setFixedWidth(COLUMN_RESET_WIDTH)
        reset_button.clicked.connect(
            lambda _checked=False, tid=task_id: self.reset_one(tid)
        )
        row_layout.addWidget(reset_button)
        self.rows[task_id] = (state_label, reset_button)
        return row

    def refresh_rows(self) -> None:
        """按磁盘上的完成记录刷新每一行的状态文案与按钮可用性。"""

        completions = load_completions(completions_path(self._settings_path))
        today = date.today()
        for task_id, (state_label, reset_button) in self.rows.items():
            moment = completion_moment(completions, task_id)
            if moment is not None:
                # 只显示完成时刻本身（MM-DD HH:MM），不加「今日 / 未完成」之类的前缀；
                # 当天与更早的记录仅用配色区分。
                state_label.setText(moment.strftime("%m-%d %H:%M"))
                is_today = moment.date() == today
                state_label.setProperty("state", "done" if is_today else "stale")
                reset_button.setEnabled(True)
            else:
                state_label.setText("—")
                state_label.setProperty("state", "pending")
                reset_button.setEnabled(False)
            refresh_style(state_label)

    @Slot(str)
    def reset_one(self, task_id: str) -> None:
        """重置单个任务的完成时间（重置为未完成）。"""

        if not confirm_dialog(
            self,
            "重置完成时间",
            f"确定把任务 {task_id} 重置为今日未完成吗？",
        ):
            return
        try:
            reset_completion(completions_path(self._settings_path), task_id)
        except OSError as exc:
            QMessageBox.warning(self, "重置失败", str(exc))
            return
        self.refresh_rows()

    @Slot()
    def reset_all(self) -> None:
        """清空全部任务的完成记录。"""

        if not self.rows:
            return
        if not confirm_dialog(
            self,
            "重置全部",
            "确定清空所有任务的完成时间吗？清空后它们都会被视为今日未完成。",
        ):
            return
        try:
            reset_completions(completions_path(self._settings_path))
        except OSError as exc:
            QMessageBox.warning(self, "重置失败", str(exc))
            return
        self.refresh_rows()

    def rebuild_rows(self) -> None:
        """任务增删后重建「任务执行」页的行，并刷新状态。

        ``QLayout.removeWidget`` 与 ``QStackedWidget.removeWidget`` 不同：
        它**不会隐藏**控件，被移出的行会留在原几何位置继续绘制，
        直到 ``deleteLater`` 真正执行。因此这里显式 ``setParent(None)``
        立刻把它从父控件上摘下来。
        """

        for _state_label, _reset_button in self.rows.values():
            row = _state_label.parentWidget()
            if row is not None:
                self.rows_layout.removeWidget(row)
                row.setParent(None)
                row.deleteLater()
        self.rows.clear()
        self.execution_combos.clear()
        self.empty_label.setVisible(not self._tasks())
        for task in self._tasks():
            self.rows_layout.addWidget(self.build_row(task.id, task.name))
        self.refresh_rows()
