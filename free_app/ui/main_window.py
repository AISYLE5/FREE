"""主页与主窗口：页面控件、窗口容器与 GUI 入口。

``MainPage``：主页（任务列表 / 页头 / 设备状态 / 运行日志）。
``MainWindow``：窗口容器（窗口底色与固定尺寸、``QStackedWidget`` 三页切换、
``QThread`` + worker 运行编排、运行日志落盘、退出收尾）。
``main()`` / ``default_base_directory()``：GUI 入口。

界面层另外三个模块：``ui_common.py``（样式表 / 中文消息框 / 控件工厂 / 共享控件）、
``ui_settings.py``（设置页 + 设置对话框）、``ui_task_manager.py``（任务管理页 +
任务编辑器 + 查看器 + 动作参数表单）。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QTextEdit,
    QWidget,
)

import free_app.ui.theme as _t
from free_app.config import (
    DEFAULT_MAX_SCREENSHOT_FILES,
    TaskFileError,
    ensure_settings_file,
    load_settings,
    load_task_directory,
    order_tasks,
    resolve_path,
    update_settings,
)
from free_app.core.action_schema import action_uses_ocr
from free_app.core.constants import SCREEN_DENSITY, SCREEN_HEIGHT, SCREEN_WIDTH
from free_app.core.models import BatchRunResult, RunResult, RunStatus, TaskDefinition
from free_app.device.adb import AdbClient
from free_app.device.mumu import (
    mumu_adb_address_from_settings,  # noqa: F401  再导出，供主页与测试使用
    resolve_adb_path,
)
from free_app.device.ocr.engine import ocr_models_ready
from free_app.runtime.task_runner import batch_tasks_to_run, task_execution_count
from free_app.runtime.worker import BatchTaskWorker, TaskWorker
from free_app.services.task_completions import (
    completed_task_ids,
    completions_path,
    load_completions,
    mark_completed,
)
from free_app.ui.background_task import BackgroundTask
from free_app.ui.common import (
    QMessageBox,
    confirm,
    refresh_style,
)
from free_app.ui.settings import SettingsPage, create_embedded_dialog
from free_app.ui.task_manager import TaskManagerPage

from .main_page import (
    MainPage,
    build_app_icon,
    task_display_name,
)
from .run_log import RunLogWriter

REFRESH_MIN_DISPLAY_SEC = 0.6


class MainWindow(QMainWindow):
    def __init__(self, base_directory: Path):

        super().__init__()

        # 点击非输入控件时清除焦点，撤掉输入框残留的高亮边框。
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        self.base_directory = base_directory

        self.settings_path = base_directory / "config" / "settings.json"

        # 任务「今日完成」记录：执行成功时写入，设置页可重置（见 task_completions）。
        self.completions_path = completions_path(self.settings_path)

        self.tasks_directory = base_directory / "config" / "tasks"

        ensure_settings_file(self.settings_path)

        self.settings = load_settings(self.settings_path)

        raw_tasks, config_errors = load_task_directory(self.tasks_directory)

        self.config_errors = list(config_errors)

        self.tasks = order_tasks(raw_tasks, self.settings.get("task_order"))

        self.task_by_id = {task.id: task for task in self.tasks}

        self.worker_thread: QThread | None = None

        self.worker: TaskWorker | BatchTaskWorker | None = None

        self.run_mode: str | None = None

        self.active_tasks: list[TaskDefinition] = []

        # 这个 dict 会被主页直接持有（page.task_states），因此只能改内容、
        # 不能重新赋值——换对象会让主页继续读旧字典，界面永远停在「待执行」。
        self.task_states: dict[str, str] = {}

        self._reset_task_states()

        self.task_results: dict[str, RunResult] = {}

        self.task_executions_done = 0

        self._closing = False

        self._device_task: BackgroundTask | None = None

        self._device_finalize_refresh = False
        self._device_recheck = False

        # 两个内嵌编辑器首次打开时才创建；类型由各自的 ui_* 页面模块负责。

        self._settings_widget: Any = None

        self._task_manager_widget: Any = None

        app_icon = build_app_icon()

        self.setWindowIcon(app_icon)

        application = QApplication.instance()

        if application is not None:
            application.setWindowIcon(app_icon)

        self.setWindowTitle("FREE · MuMu 自动化控制台")

        self.setFixedSize(1240, 820)

        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, False)

        self._build_ui()

        self.run_log = RunLogWriter(self.main_page.log_view, self)

        self._populate_tasks()

        self._report_config_errors(self.config_errors, popup=False)

        self._apply_today_completion_states()

        self._update_subtitle()

        self._update_device_status()

    def _build_ui(self) -> None:

        self._task_manager_page = TaskManagerPage(
            self.settings_path,
            self.base_directory,
            self._task_manager_back,
        )

        self._main_page = MainPage(
            # 传"取 ADB 客户端"的回调而非绑定方法：每次探测都重新解析，
            # 使实例级替换（测试/调试）在后台线程里同样生效。
            make_adb=lambda: self._make_adb(),
        )

        self._settings_page = SettingsPage(self._close_settings_page)

        self._wire_main_page_signals()

        self._wire_task_manager_signals()

        self.main_page = self._main_page

        self.settings_page = self._settings_page

        self.task_manager_page = self._task_manager_page

        self.pages = QStackedWidget()

        self.pages.setObjectName("appPages")

        self.pages.addWidget(self.main_page)

        self.pages.addWidget(self.settings_page)

        self.pages.addWidget(self.task_manager_page)

        self.setCentralWidget(self.pages)

        self.setStatusBar(QStatusBar())

        self.statusBar().hide()

        self.statusBar().showMessage("就绪")

        # 窗口自身的底色（页头上下留白、状态栏底部）不属于任何页面，

        # 必须留在窗口的样式表里；页面只负责 ``appRoot`` 内容区。

        self.setStyleSheet(
            f"QMainWindow {{ background: {_t.SURFACE_PAGE}; color: {_t.TEXT}; }}"
        )


    def _wire_main_page_signals(self) -> None:

        page = self._main_page

        page.task_order_changed.connect(self._save_task_order)

        page.start_current_requested.connect(self._start_current_task)

        page.start_all_requested.connect(self._start_all_tasks)

        page.stop_requested.connect(self._stop_task)

        page.refresh_requested.connect(self._refresh_all)

        page.settings_requested.connect(self._open_settings)

        page.task_manager_requested.connect(self._open_task_manager)

    def _wire_task_manager_signals(self) -> None:

        page = self._task_manager_page

        page.tasks_changed.connect(self._on_task_manager_changed)

        page.feedback_requested.connect(self._show_task_manager_feedback)

        page.run_action_requested.connect(self._run_single_action_from_manager)

        page.run_stop_requested.connect(self._stop_task)

        page.pointer_location_failed.connect(self._revert_pointer_toggle)

    # ------------------------------------------------------------ 任务列表

    def _reset_task_states(self) -> None:
        """把所有任务状态重置为「待执行」。

        必须原地清空并更新：主页持有的是同一个 dict 对象，
        重新赋值会让它继续读旧字典，列表状态就不再刷新。
        """

        self.task_states.clear()
        self.task_states.update({task.id: "pending" for task in self.tasks})

    def _populate_tasks(self) -> None:

        self._main_page.tasks = self.tasks

        self._main_page.task_by_id = self.task_by_id

        self._main_page.task_states = self.task_states

        self._main_page.populate_tasks(select_first=True)

    def _display_task_name(self, task: TaskDefinition) -> str:

        return task_display_name(task)

    def _tasks_in_list(self) -> list[TaskDefinition]:

        return self._main_page.tasks_in_list()

    def _update_task_item(self, task_id: str) -> None:

        self._main_page.update_task_item(task_id)

    def _update_all_task_items(self) -> None:

        self._main_page.update_all_task_items()

    def _select_task_in_list(self, task_id: str) -> None:

        self._main_page.select_task_in_list(task_id)

    def _selected_task(self) -> TaskDefinition | None:

        return self._main_page.selected_task()

    def _reload_tasks(self) -> bool:
        """重新扫描任务目录并重建任务状态。

        目录无法加载时返回 False。

        """

        try:
            raw_tasks, config_errors = load_task_directory(self.tasks_directory)

        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "任务加载失败", str(exc))

            return False

        self.config_errors = list(config_errors)

        self.tasks = order_tasks(raw_tasks, self.settings.get("task_order"))

        self.task_by_id = {task.id: task for task in self.tasks}

        self._reset_task_states()

        self.task_results = {}

        return True

    def _report_config_errors(
        self, errors: list[TaskFileError], *, popup: bool
    ) -> None:

        if not errors:
            return

        for error in errors:
            self._append_log(f"{error.path.name}已损坏，跳过该任务：{error.reason}")

        if popup:
            QMessageBox.warning(
                self,
                "任务配置错误",
                "\n".join(f"{error.path.name}已损坏，跳过该任务" for error in errors),
            )

        else:
            self.statusBar().showMessage(
                f"已跳过 {len(errors)} 个损坏的任务文件，详见日志"
            )

    def _resync_tasks_and_ui(self, popup: bool) -> bool:
        """重载任务、重建列表并报告配置错误。

        任务目录无法加载时返回 False；此时任务状态保持不变，

        由调用方自行处理失败。

        """

        if not self._reload_tasks():
            return False

        self._populate_tasks()

        self._report_config_errors(self.config_errors, popup=popup)

        self._apply_today_completion_states()

        return True

    def _completed_today(self) -> set[str]:
        records = load_completions(self.completions_path)
        return set(completed_task_ids(records, self.task_by_id))

    def _apply_today_completion_states(self) -> None:
        """把「今日已完成」标记同步到任务列表。

        双向同步：当天已完成的任务标记为「今日已完成」，而此前标过、
        现在（被重置或跨天）已不再算完成的任务退回「待执行」——否则在
        设置页重置完成时间后，主页会一直留着过期的标记。

        只降级 ``completed_today`` 这一种状态，不碰真实运行结果
        （success / failed / stopped 等）。

        """

        done_ids = self._completed_today()
        changed = False
        for task_id, state in self.task_states.items():
            if state == "pending" and task_id in done_ids:
                self.task_states[task_id] = "completed_today"
                changed = True
            elif state == "completed_today" and task_id not in done_ids:
                self.task_states[task_id] = "pending"
                changed = True

        if changed:
            self._update_all_task_items()

    @Slot()
    def _refresh_tasks(self) -> None:

        if self.worker_thread:
            return

        if not self._resync_tasks_and_ui(popup=True):
            return

        if not self.config_errors:
            self.statusBar().showMessage("任务列表已刷新")

    @Slot()
    def _refresh_all(self) -> None:

        self._refresh_tasks()

        self._refresh_device()

    @Slot()
    def _save_task_order(self) -> None:

        if self.worker_thread:
            return

        task_order = [task.id for task in self._tasks_in_list()]

        try:
            self.settings = update_settings(
                self.settings_path, {"task_order": task_order}
            )

            self._update_all_task_items()

            self.statusBar().showMessage("任务顺序已自动保存")

        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "保存失败", f"无法保存任务顺序：{exc}")

    # ------------------------------------------------------------ 设备状态

    def _make_adb(self) -> AdbClient:

        return AdbClient(
            executable=resolve_adb_path(self.settings),
            command_timeout=float(self.settings.get("command_timeout_seconds", 10)),
        )

    @Slot()
    def _refresh_device(self) -> None:

        if self._closing or self.worker_thread or self._main_page.refresh_busy():
            return

        self._main_page.begin_refresh()

        self._main_page.mark_refresh_started(time.monotonic())

        self._update_device_status(finalize_refresh=True)

    def _finalize_refresh_button(self) -> None:

        remaining = REFRESH_MIN_DISPLAY_SEC - (
            time.monotonic() - self._main_page.refresh_started_at()
        )

        delay_ms = max(0, int(remaining * 1000))

        QTimer.singleShot(delay_ms, self._restore_refresh_button)

    def _restore_refresh_button(self) -> None:

        self._main_page.restore_refresh_button()
        if self.worker_thread or self._closing:
            self._main_page.set_refresh_enabled(False)

    def _update_device_status(self, finalize_refresh: bool = False) -> None:

        if self._closing or self.worker_thread:
            return

        # 手动刷新复用在途探测。即使线程已退出，也要等 GUI 收到 finished
        # 再启动新探测，否则旧回调会清掉新线程的引用。
        if finalize_refresh:
            self._device_finalize_refresh = True
        if self._device_task is not None:
            return

        self._main_page.mark_device_checking()

        task = BackgroundTask(self._probe_device_status)

        task.succeeded.connect(self._apply_device_status)

        task.failed.connect(self._apply_device_status_failure)

        # 先清引用再 deleteLater：残留引用会让后续 isRunning() 访问已销毁的 C++ 对象。

        task.finished.connect(self._on_device_task_finished)

        task.finished.connect(task.deleteLater)

        self._device_task = task

        task.start()

    @Slot()
    def _on_device_task_finished(self) -> None:

        self._device_task = None
        if self._closing:
            if self.worker_thread is None:
                self.close()
            return

        if self._device_recheck:
            self._device_recheck = False
            if self.worker_thread is None:
                self._update_device_status()
                return

        if self._device_finalize_refresh:
            self._device_finalize_refresh = False
            self._finalize_refresh_button()

    def _probe_device_status(self) -> tuple[str, str, str]:
        """在 GUI 线程之外执行：连接 MuMu 并探测设备状态。"""

        return self._main_page.probe_device_status(self.settings)

    @Slot(object)
    def _apply_device_status(self, result: object) -> None:

        state, text, message = cast(tuple[str, str, str], result)

        self._set_device_status(state, text, message)

    @Slot(str)
    def _apply_device_status_failure(self, message: str) -> None:

        self._set_device_status("error", "MuMu · ADB 不可用", message)

    def _set_device_status(
        self, state: str, text: str, message: str | None = None
    ) -> None:

        if self._closing or self.worker_thread or self._device_recheck:
            return

        self._main_page.set_device_status(state, text, refresh=False)

        if message:
            self.statusBar().showMessage(message)

        refresh_style(self.main_page.device_label)

    # ------------------------------------------------------------------ 日志

    @Slot(str)
    def _append_log(self, message: str) -> None:

        self.run_log.append(message)

    # ------------------------------------------------------------ 任务执行

    def _prepare_run(
        self,
        tasks: list[TaskDefinition],
        *,
        log_receiver: Callable[[str], None] | None = None,
        progress_receiver: Callable[[int, int, str], None] | None = None,
        finished_receiver: Callable[[RunResult], None] | None = None,
    ) -> bool:

        if self._closing or self.worker_thread or not tasks:
            return False

        if not self._ocr_models_ready(tasks):
            return False

        try:
            adb = self._make_adb()

        except Exception as exc:
            QMessageBox.warning(self, "设备不可用", str(exc))

            self._update_device_status()

            return False

        debug_mode = self.run_mode == "debug"

        append_log = log_receiver or self._append_log

        log_directory = resolve_path(
            self.settings.get("log_directory"), self.base_directory
        )

        screenshot_directory = resolve_path(
            self.settings.get("screenshot_directory"), self.base_directory
        )

        max_log_files = self.settings.get("max_log_files", -1)

        log_path: Path | None = None

        if debug_mode:
            log_path = None

        elif max_log_files != 0:
            log_path = log_directory / f"run_{datetime.now():%Y%m%d_%H%M%S}.log"

            self.run_log.open_file(log_path)

        else:
            self.run_log.close_file()

        if not debug_mode:
            self._main_page.clear_log()

        self.active_tasks = tasks

        self.task_results = {}

        self.task_executions_done = 0

        self._reset_task_states()

        self._update_all_task_items()

        append_log(
            f"开始执行 {len(tasks)} 个任务：{' → '.join(self._display_task_name(task) for task in tasks)}"
        )

        if log_path is not None:
            append_log(f"日志文件: {log_path}")

        if debug_mode:
            append_log("调试模式：直接连接已运行实例，不启动 MuMu、不清理 App")

        else:
            append_log(
                "运行配置: "
                f"auto_start_mumu={self.settings.get('auto_start_mumu', True)}, "
                f"close_mumu_after_run={self.settings.get('close_mumu_after_run', False)}, "
                f"close_mumu_app_after_run="
                f"{self.settings.get('close_mumu_app_after_run', False)}, "
                f"task_execution_counts={self.settings.get('task_execution_counts', {})}, "
                f"cleanup_after_task={self.settings.get('cleanup_after_task', True)}"
            )

        self.worker_thread = QThread(self)

        if self.run_mode == "batch":
            batch_worker = BatchTaskWorker(
                tasks,
                adb=adb,
                screenshot_directory=screenshot_directory,
                screenshots_enabled=self._effective_screenshots_enabled(),
                settings=self.settings,
                base_directory=self.base_directory,
                config_errors=tuple(self.config_errors),
            )

            batch_worker.task_started.connect(self._batch_task_started)

            batch_worker.progress.connect(self._batch_progress)

            batch_worker.task_finished.connect(self._batch_task_finished)

            batch_worker.finished.connect(self._batch_finished)

            worker: TaskWorker | BatchTaskWorker = batch_worker

        else:
            worker = TaskWorker(
                tasks[0],
                adb=adb,
                screenshot_directory=screenshot_directory,
                screenshots_enabled=self._effective_screenshots_enabled(),
                settings=self.settings,
                base_directory=self.base_directory,
                config_errors=tuple(self.config_errors),
                debug=debug_mode,
            )

            worker.progress.connect(self._single_progress)

            worker.finished.connect(self._single_finished)

            if progress_receiver is not None:
                worker.progress.connect(progress_receiver)

            if finished_receiver is not None:
                worker.finished.connect(finished_receiver)

        self.worker = worker

        self.worker.log_message.connect(append_log)

        self.worker.moveToThread(self.worker_thread)

        self.worker_thread.started.connect(self.worker.run)

        self.worker.finished.connect(self.worker_thread.quit)

        self.worker_thread.finished.connect(self._thread_finished)

        self.worker_thread.finished.connect(self.worker.deleteLater)

        self.worker_thread.start()

        self._main_page.set_task_enabled(False)

        self._set_execution_controls("running")

        self._main_page.set_refresh_enabled(False)

        self._main_page.set_device_status("checking", "MuMu · 正在启动/连接")

        self.statusBar().showMessage("任务运行中")

        return True

    def _ocr_models_ready(self, tasks: list[TaskDefinition]) -> bool:
        """任务要用 OCR 而模型没下载时，先提示再拦下运行。

        只有真正跑到的动作才会用到 OCR 模型；这里提前一步，
        免得任务跑到一半才因模型缺失失败。
        """

        needs_ocr = any(
            action_uses_ocr(action.type, action.parameters)
            for task in tasks
            for action in task.actions
        )
        if not needs_ocr:
            return True

        if ocr_models_ready(self.settings, self.base_directory):
            return True

        names = "、".join(self._display_task_name(task) for task in tasks)
        QMessageBox.warning(
            self,
            "缺少 OCR 模型",
            f"任务 {names} 需要 OCR 识别，但所选 OCR 模型尚未下载。"
            "请先在「设置 → OCR 模型」中下载后再运行。",
        )

        return False

    @Slot()
    def _start_current_task(self) -> None:

        if self.worker_thread:
            self._stop_task()

            return

        task = self._selected_task()

        if task is None:
            QMessageBox.warning(self, "没有任务", "请先选择一个任务。")

            return

        self.run_mode = "single"

        self._prepare_run([task])

    @Slot()
    def _start_all_tasks(self) -> None:

        if self.worker_thread:
            self._stop_task()

            return

        self._save_task_order()

        all_tasks = self._tasks_in_list()

        if not all_tasks:
            QMessageBox.warning(self, "没有任务", "配置中没有可执行任务。")

            return

        # 「只执行今日未完成」固定生效：把当天已完成的任务排除在本次批量之外。
        # 单任务「执行」不做此过滤——那是用户显式的手动覆盖。
        done_today_ids = self._completed_today()

        tasks = batch_tasks_to_run(
            all_tasks, self.settings, exclude_task_ids=done_today_ids
        )

        skipped_tasks = [
            task
            for task in all_tasks
            if task_execution_count(self.settings, task.id) == 0
        ]

        done_today_tasks = [
            task
            for task in all_tasks
            if task.id in done_today_ids
            and task_execution_count(self.settings, task.id) > 0
        ]

        if not tasks:
            reasons = []

            if skipped_tasks:
                reasons.append(f"{len(skipped_tasks)} 个任务执行次数为 0")

            if done_today_tasks:
                reasons.append(f"{len(done_today_tasks)} 个任务今日已完成")

            QMessageBox.warning(
                self,
                "没有任务",
                f"没有可执行任务（{'、'.join(reasons) or '无可执行项'}）。",
            )

            return

        self.run_mode = "batch"

        if self._prepare_run(tasks):
            for task in skipped_tasks:
                self.task_states[task.id] = "skipped"

            # 今日已完成的任务在列表上单独标记，让"没跑"看起来是有原因的。
            for task in done_today_tasks:
                self.task_states[task.id] = "completed_today"

            if skipped_tasks or done_today_tasks:
                self._update_all_task_items()

            if skipped_tasks:
                self._append_log(
                    "跳过执行次数为 0 的任务："
                    + "、".join(self._display_task_name(task) for task in skipped_tasks)
                )

            if done_today_tasks:
                self._append_log(
                    "跳过今日已完成的任务："
                    + "、".join(
                        self._display_task_name(task) for task in done_today_tasks
                    )
                )

    @Slot()
    def _stop_task(self) -> None:

        if self.worker:
            self.worker.stop()

            self.statusBar().showMessage("正在停止当前任务…")

            self._set_execution_controls("stopping")

    @Slot(int, int, str)
    def _single_progress(self, index: int, total: int, description: str) -> None:
        """单任务逐动作进度：进度区已移除，这里保留信号槽（含进度接收方转发）。

        运行进度仍会写入运行日志（由 worker 自己输出），并在任务管理页的

        调试运行视图里显示；主页不再有进度控件可更新。

        """

        del index, total, description

    @Slot(str, int, int)
    def _batch_task_started(self, task_id: str, index: int, total: int) -> None:

        del index, total  # 进度区已移除，仅在任务列表上标记状态与选中项。

        self.task_states[task_id] = "running"

        self._update_task_item(task_id)

        self._select_task_in_list(task_id)

    @Slot(str, int, int, str)
    def _batch_progress(
        self, task_id: str, index: int, total: int, description: str
    ) -> None:

        del index, total, description  # 逐动作进度不再展示，保留选中项跟随。

        self._select_task_in_list(task_id)

    @Slot(object)
    def _batch_task_finished(self, result: RunResult) -> None:

        self.task_results[result.task_id] = result

        self.task_executions_done += 1

        self._record_completion(result)

        self.task_states[result.task_id] = result.status.value

        self._update_task_item(result.task_id)

    @Slot(object)
    def _single_finished(self, result: RunResult) -> None:

        self.task_results[result.task_id] = result

        self._record_completion(result)

        self.task_states[result.task_id] = result.status.value

        self._update_task_item(result.task_id)

        self._show_run_status(result.status, result.error, result.failed_step)

    def _record_completion(self, result: RunResult) -> None:
        """任务成功完成时写入「今日完成」时间戳。

        写盘失败只记日志：完成记录是可重建的状态文件，
        不能因为它写不进去而改变任务本身的执行结果。调试运行的
        临时任务（id 以 ``_`` 开头）不是真实任务，不记录。

        单任务「执行」同样记录：它是同一项任务当天跑成功了，
        与是否勾选「只执行今日未完成」无关。
        """

        if result.status != RunStatus.SUCCESS or result.task_id.startswith("_"):
            return

        try:
            mark_completed(self.completions_path, result.task_id)

        except OSError as exc:
            self._append_log(f"完成记录写入失败: {exc}")

            return

        self._append_log(
            f"已记录今日完成: {self._display_task_name_by_id(result.task_id)}"
        )

    def _display_task_name_by_id(self, task_id: str) -> str:

        task = self.task_by_id.get(task_id)

        return task_display_name(task) if task is not None else task_id

    @Slot(object)
    def _batch_finished(self, result: BatchRunResult) -> None:

        # 没有结果的任务（批量准备失败/中止时未轮到执行）统一标记为跳过，

        # 避免任务列表残留“待执行”。

        skipped = {
            task.id: "skipped"
            for task in self.active_tasks
            if task.id not in self.task_results
        }
        if skipped:
            self.task_states.update(skipped)
            self._update_all_task_items()

        detail = (
            f"失败任务：{result.failed_task}" if result.failed_task else result.error
        )

        self._show_run_status(result.status, detail, result.failed_task)

    def _show_run_status(
        self, status: RunStatus, error: str | None, failed_step: str | None
    ) -> None:
        """任务收尾：只写状态栏消息（主页已无状态/进度控件）。"""

        if status == RunStatus.SUCCESS:
            message = (
                "任务完成，调试模式未关闭 App"
                if self.run_mode == "debug"
                else "任务完成，App 进程已关闭"
            )

        elif status == RunStatus.STOPPED:
            message = (
                "任务已停止，调试模式未清理 App"
                if self.run_mode == "debug"
                else "任务已停止，未启动后续任务"
            )

        else:
            message = error or (
                f"任务失败：{failed_step}" if failed_step else "任务失败"
            )

        self.statusBar().showMessage(message)

    @Slot()
    def _thread_finished(self) -> None:

        self.run_log.close_file()

        if self.worker_thread:
            self.worker_thread.deleteLater()

        self.worker_thread = None

        self.worker = None

        self.run_mode = None

        if self._closing:
            if self._device_task is None:
                self.close()
            return

        self._main_page.set_task_enabled(True)

        self._set_execution_controls("idle")

        self._main_page.set_refresh_enabled(not self._main_page.refresh_busy())

        # 运行前发起的探测不能代表任务结束后的设备状态。
        if self._device_task is not None:
            self._device_recheck = True
        else:
            self._update_device_status()

    # ------------------------------------------------------- 页面间共享状态

    def _update_subtitle(self) -> None:

        vmindex = self.settings.get("mumu_vm_index", 0)

        text = f"实例 {vmindex}  ·  {SCREEN_WIDTH}×{SCREEN_HEIGHT}  ·  {SCREEN_DENSITY} dpi"

        self._main_page.set_subtitle(text)

    def _effective_screenshots_enabled(self) -> bool:

        # 清洗层保证 int；max_screenshot_files=0 时完全不保存截图。

        return self.settings.get(
            "max_screenshot_files", DEFAULT_MAX_SCREENSHOT_FILES
        ) != 0

    def _set_execution_controls(self, state: str) -> None:

        self._main_page.set_execution_controls(state, self.run_mode)

    # ------------------------------------------------------------ 设置页面

    @Slot()
    def _open_settings(self) -> None:

        if self.worker_thread:
            self.statusBar().showMessage("任务运行中，请先停止任务。")

            return

        if self._settings_widget is None:
            dialog = create_embedded_dialog(
                self.settings_path, self, self.base_directory
            )

            self._settings_widget = dialog

            self._settings_page.add_dialog(dialog)

            dialog.log_message.connect(self._append_log)

            dialog.ocr_test_finished.connect(
                lambda: self.pages.setCurrentWidget(self.main_page)
            )

            dialog.accepted.connect(self._on_settings_saved)
            dialog.settings_saved.connect(self._on_settings_autosaved)

            dialog.rejected.connect(self._on_settings_back)

        self._settings_widget.refresh_values()

        self.pages.setCurrentWidget(self.settings_page)

        self._settings_widget.show()

    def _close_settings_page(self) -> None:

        if self._settings_widget is not None:
            self._settings_widget.reject()

    def _on_settings_autosaved(self) -> None:
        self.settings = load_settings(self.settings_path)
        self._resync_tasks_and_ui(popup=False)
        self._update_subtitle()

    def _on_settings_saved(self) -> None:

        self.settings = load_settings(self.settings_path)

        self._resync_tasks_and_ui(popup=False)

        self._update_subtitle()

        self._append_log("设置已保存")

        self.statusBar().showMessage("设置已保存")

        self.pages.setCurrentWidget(self.main_page)

    def _on_settings_back(self) -> None:

        self.pages.setCurrentWidget(self.main_page)

    def eventFilter(self, watched: object, event: object) -> bool:
        """点击输入控件之外时清除焦点，撤掉输入框的选中高亮。"""

        if (
            isinstance(event, QEvent)
            and event.type() == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and not isinstance(
                watched, (QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QComboBox)
            )
        ):
            focus = QApplication.focusWidget()
            if focus is not None:
                focus.clearFocus()
        return super().eventFilter(watched, event)

    # -------------------------------------------------------- 任务管理页面

    @Slot()
    def _open_task_manager(self) -> None:

        if self.worker_thread:
            self.statusBar().showMessage("任务运行中，请先停止任务。")

            return

        self._task_manager_widget = self._task_manager_page.ensure_widget()

        self._task_manager_page.reload()

        self.pages.setCurrentWidget(self.task_manager_page)

        self._task_manager_page.preload()

    def _revert_pointer_toggle(self, enabled: bool) -> None:
        """后台切换坐标显示失败时回退按钮状态。"""

        self._task_manager_page.revert_pointer_toggle(enabled)

        self.statusBar().showMessage("指针坐标设置失败，请检查 ADB 连接。")

    def _close_task_manager_page(self) -> None:

        self.pages.setCurrentWidget(self.main_page)

    def _show_task_manager_feedback(self, message: str) -> None:

        self._task_manager_page.show_copy_feedback(message)

    def _task_manager_back(self) -> None:

        if self._task_manager_page.go_back():
            return

        self._close_task_manager_page()

    def _on_task_manager_changed(self) -> None:

        self.settings = load_settings(self.settings_path)

        if not self._resync_tasks_and_ui(popup=False):
            self.statusBar().showMessage("任务加载失败，未刷新任务列表。")

            return

        self._update_subtitle()

    @Slot(list, str, str)
    def _run_single_action_from_manager(
        self,
        actions: list[dict],
        package: str,
        task_name: str,
    ) -> None:
        """把任务管理页发来的动作作为一次性调试任务运行。"""

        if self.worker_thread:
            QMessageBox.warning(self, "任务运行中", "请先停止当前运行的任务。")

            return

        from free_app.core.models import Action

        try:
            parsed_actions = tuple(Action.from_dict(action) for action in actions)

        except Exception as exc:
            QMessageBox.warning(self, "动作解析失败", str(exc))

            return

        if not parsed_actions:
            QMessageBox.warning(self, "无法运行动作", "动作列表为空。")

            return

        temp_task = TaskDefinition(
            id="_single_action_test",
            name=task_name,
            package=package,
            actions=parsed_actions,
        )

        manager = self._task_manager_widget

        if manager is None:
            return

        manager.show_run_viewer(task_name)

        self.run_mode = "debug"

        if not self._prepare_run(
            [temp_task],
            log_receiver=manager.append_run_log,
            progress_receiver=manager.set_run_progress,
            finished_receiver=manager.finish_run,
        ):
            self.run_mode = None

            manager.abort_run("未能启动调试运行。")

            return

    # ------------------------------------------------------------------ 退出

    def _confirm_exit_with_unsaved_settings_changes(self) -> bool:

        settings_widget = self._settings_widget

        if settings_widget is None or not settings_widget.has_unsaved_changes():
            return True

        return confirm(self, "未保存的修改", "设置中有未保存的修改，确定退出吗？")

    def closeEvent(self, event: QCloseEvent) -> None:

        if not self._closing and not self._confirm_exit_with_unsaved_settings_changes():
            event.ignore()

            return

        if self.worker_thread is not None or self._device_task is not None:
            # 保持事件循环运行，由最后结束的线程接力关闭窗口。
            if not self._closing:
                self._closing = True
                self.pages.setEnabled(False)
                if self.worker_thread is not None:
                    self._stop_task()
                self.statusBar().showMessage("正在等待后台任务结束并关闭…")
            event.ignore()

            return

        if self._settings_widget is not None:
            self._settings_widget.shutdown_downloads()

        if self._task_manager_widget is not None:
            self._task_manager_widget.shutdown()

        self.run_log.close_file()

        event.accept()
