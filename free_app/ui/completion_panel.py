"""「今日完成」分页：逐任务显示完成状态并可重置。

完成记录是运行时状态（不是配置），因此这一页直接读写记录文件，
不受对话框「取消保存」影响。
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
from free_app.ui.theme import BUTTON_SECONDARY

OUTPUT_CLEAR_BUTTON_MIN_WIDTH = 118


class CompletionPanel(QWidget):
    """「今日完成」分页：任务行、状态文案与重置按钮。"""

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
        self._build_ui()

    def _build_ui(self) -> None:
        container, page, scroll, content, content_layout = scrollable_page()
        # 副标题只放短文本：QLabel 不换行时其最小宽度等于整行文字宽度，
        # 会把内容区撑得比视口宽而挤出横向滚动条。长说明一律用
        # setWordWrap(True) 的标签（换行标签的最小宽度很小）。
        content_layout.addWidget(
            section_heading(
                "今日完成",
                "任务成功执行后自动记录完成时间，跨天自动视为未完成。",
                note=date.today().strftime("%Y-%m-%d"),
            )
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
        option_form.addRow("只执行今日未完成的项目", self.respect_today_completion)
        option_layout.addLayout(option_form)

        hint = QLabel(
            "开启后，「执行全部」会跳过当天已完成的任务；"
            "单个任务的「执行」不受影响，始终强制运行。"
        )
        hint.setObjectName("settingsSectionNote")
        hint.setWordWrap(True)
        option_layout.addWidget(hint)
        content_layout.addWidget(option_card)

        # 任务行：每行显示名称 / id / 今日完成时间 + 重置按钮。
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
        for task in self._tasks():
            completion_layout.addWidget(self.build_row(task.id, task.name))
        content_layout.addWidget(completion_card)

        # 记录文件路径可能很长；用 ElidedLabel 避免这一行不可断行而撑宽内容区
        # （普通 QLabel 的最小宽度等于整行文字宽度，会挤出横向滚动条）。
        record_note = ElidedLabel(
            f"完成记录文件：{completions_path(self._settings_path)}"
        )
        record_note.setObjectName("settingsSectionNote")
        content_layout.addWidget(record_note)

        footer_row = QHBoxLayout()
        footer_row.setSpacing(8)
        self.reset_all_completions_button = danger_button(
            "重置全部完成时间", minimum_width=OUTPUT_CLEAR_BUTTON_MIN_WIDTH
        )
        self.reset_all_completions_button.clicked.connect(self.reset_all)
        footer_row.addStretch(1)
        footer_row.addWidget(self.reset_all_completions_button)
        content_layout.addLayout(footer_row)
        content_layout.addStretch(1)
        mount_scrollable_page(page, scroll, content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(container)

    def build_row(self, task_id: str, task_name: str) -> QFrame:
        row = QFrame()
        row.setObjectName("settingsRetryRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(16, 12, 16, 12)
        row_layout.setSpacing(10)

        name_label = QLabel(task_name)
        name_label.setObjectName("settingsRunLabel")
        expanding(name_label, vertical="preferred")
        row_layout.addWidget(name_label, 1)

        id_label = QLabel(task_id)
        id_label.setObjectName("settingsRetryId")
        row_layout.addWidget(id_label)

        state_label = QLabel()
        state_label.setObjectName("settingsCompletionState")
        state_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        row_layout.addWidget(state_label)

        reset_button = outline_button("重置", object_name=BUTTON_SECONDARY)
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
            if moment is not None and moment.date() == today:
                state_label.setText(f"今日已完成 · {moment.strftime('%H:%M:%S')}")
                state_label.setProperty("state", "done")
                reset_button.setEnabled(True)
            elif moment is not None:
                # 昨天的记录不算今日完成；保留展示以免用户误以为记录丢了。
                state_label.setText(f"未完成（上次 {moment.strftime('%m-%d %H:%M')}）")
                state_label.setProperty("state", "stale")
                reset_button.setEnabled(True)
            else:
                state_label.setText("今日未完成")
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
        """任务增删后重建「今日完成」页的行，并刷新状态。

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
        self.empty_label.setVisible(not self._tasks())
        for task in self._tasks():
            self.rows_layout.addWidget(self.build_row(task.id, task.name))
        self.refresh_rows()
