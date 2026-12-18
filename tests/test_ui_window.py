from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from free_app.core.models import (
    Action,
    BatchRunResult,
    RunResult,
    RunStatus,
    TaskDefinition,
)
from free_app.services.task_completions import (
    load_completions,
    mark_completed,
    reset_completions,
)
from free_app.ui.background_task import BackgroundTask
from free_app.ui.main_window import MainWindow
from free_app.ui.message_box import QMessageBox
from free_app.ui.run_log import RunLogWriter
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from tests.helpers import PROJECT_ROOT


def qt_application() -> QApplication:
    return QApplication.instance() or QApplication([])


class FakeScrollBar:
    def __init__(self) -> None:
        self._value = 0
        self._maximum = 1

    def value(self) -> int:
        return self._value

    def maximum(self) -> int:
        return self._maximum

    def setValue(self, value: int) -> None:
        self._value = value


class FakeLogView:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.scroll_bar = FakeScrollBar()

    def appendPlainText(self, line: str) -> None:
        self.lines.extend(line.split("\n"))

    def verticalScrollBar(self) -> FakeScrollBar:
        return self.scroll_bar


class RunLogWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()
        self.view = FakeLogView()
        self.writer = RunLogWriter(self.view)

    def test_lines_are_timestamped_and_flushed_in_one_batch(self) -> None:
        self.writer.append("第一条")
        self.writer.append("[12:00:00] 第二条")
        self.assertEqual(self.view.lines, [])
        self.writer.flush()
        self.assertEqual(len(self.view.lines), 2)
        self.assertTrue(self.view.lines[0].startswith("["))
        self.assertTrue(self.view.lines[0].endswith("第一条"))
        self.assertEqual(self.view.lines[1], "[12:00:00] 第二条")

    def test_flush_is_a_noop_without_pending_lines(self) -> None:
        self.writer.flush()
        self.assertEqual(self.view.lines, [])

    def test_log_file_receives_every_flushed_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "run.log"
            self.writer.open_file(path)
            self.assertEqual(self.writer.file_path, path)
            self.writer.append("一行")
            self.writer.flush()
            self.writer.close_file()
            self.assertEqual(path.read_text(encoding="utf-8").strip().split("] ", 1)[1], "一行")
            self.assertIsNone(self.writer.file_path)

    def test_closing_flushes_before_dropping_the_handle(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.log"
            self.writer.open_file(path)
            self.writer.append("缓冲内容")
            self.writer.close_file()
            self.assertIn("缓冲内容", path.read_text(encoding="utf-8"))

    def test_scrolling_follows_the_bottom_only_when_already_there(self) -> None:
        self.view.scroll_bar._maximum = 100
        # 用户上翻到顶部：不跟随。
        self.view.scroll_bar._value = 0
        self.writer.append("a")
        self.writer.flush()
        self.assertEqual(self.view.scroll_bar.value(), 0)
        # 已经在底部附近：跟随到底。
        self.view.scroll_bar._value = 95
        self.writer.append("b")
        self.writer.flush()
        self.assertEqual(self.view.scroll_bar.value(), 100)


class MainWindowTestCase(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        config = self.base / "config"
        config.mkdir()
        (config / "settings.json").write_text(
            json.dumps({"mumu_vm_index": 0}, ensure_ascii=False), encoding="utf-8"
        )
        shutil.copytree(PROJECT_ROOT / "config" / "tasks", config / "tasks")
        actions = PROJECT_ROOT / "config" / "actions"
        if actions.exists():
            shutil.copytree(actions, config / "actions")

    def make_window(self) -> MainWindow:
        # 构造窗口会真的去探测设备；测试里把这次后台探测关掉，
        # 既不用等待超时，也不会留下还在运行的线程。
        with patch.object(MainWindow, "_update_device_status"):
            window = MainWindow(self.base)

        def cleanup() -> None:
            task = window._device_task
            if task is not None and task.isRunning():
                task.wait(5000)
            window.deleteLater()
            application = QApplication.instance()
            if application is not None:
                application.processEvents()

        self.addCleanup(cleanup)
        return window


class WindowStartupTests(MainWindowTestCase):
    def test_window_has_a_fixed_size_and_no_maximize_button(self) -> None:
        window = self.make_window()
        self.assertEqual((window.width(), window.height()), (1240, 820))
        self.assertFalse(window.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
        self.assertEqual(window.windowTitle(), "FREE · MuMu 自动化控制台")

    def test_tasks_are_loaded_into_the_main_page(self) -> None:
        window = self.make_window()
        self.assertTrue(window.tasks)
        self.assertEqual(window.main_page.task_list.count(), len(window.tasks))
        self.assertEqual(window.main_page.task_meta_label.text(), f"{len(window.tasks)} 个任务")

    def test_broken_task_file_is_logged_instead_of_crashing(self) -> None:
        (self.base / "config" / "tasks" / "broken.json").write_text(
            "{ not json", encoding="utf-8"
        )
        window = self.make_window()
        self.assertTrue(any("broken.json" in line for line in window.run_log._pending))
        self.assertEqual(len(window.config_errors), 1)

    def test_subtitle_reports_instance_and_screen(self) -> None:
        window = self.make_window()
        self.assertEqual(
            window.main_page.subtitle_label.text(),
            "实例 0  ·  1080×1920  ·  480 dpi",
        )

    def test_completed_today_marker_follows_the_completion_record(self) -> None:
        # 该行为固定开启：有当日完成记录就标记，没有就退回「待执行」。
        first = self.make_window().tasks[0]
        mark_completed(
            self.base / "config" / "task_completions.json", first.id, datetime.now()
        )
        window = self.make_window()
        self.assertEqual(window.task_states[first.id], "completed_today")
        reset_completions(window.completions_path)
        window._apply_today_completion_states()
        self.assertEqual(window.task_states[first.id], "pending")


class OcrModelGuardTests(MainWindowTestCase):
    def _ocr_task(self) -> TaskDefinition:
        return TaskDefinition(
            id="ocr_task",
            name="OCR 任务",
            package="demo.package",
            actions=(Action("click", {"locate": "ocr", "texts": ["领取"]}),),
        )

    def test_ocr_task_without_models_is_blocked_with_a_hint(self) -> None:
        window = self.make_window()
        with patch.object(QMessageBox, "exec", return_value=0) as execute:
            ready = window._ocr_models_ready([self._ocr_task()])
        self.assertFalse(ready)
        self.assertEqual(execute.call_count, 1)

    def test_tasks_without_ocr_are_not_blocked(self) -> None:
        window = self.make_window()
        task = TaskDefinition(
            id="plain",
            name="普通任务",
            package="demo.package",
            actions=(Action("click", {"locate": "ui", "target": "text", "texts": ["我的"]}),),
        )
        with patch.object(QMessageBox, "exec", return_value=0) as execute:
            ready = window._ocr_models_ready([task])
        self.assertTrue(ready)
        self.assertEqual(execute.call_count, 0)

    def test_downloaded_models_allow_the_run(self) -> None:
        window = self.make_window()
        models = self.base / "models"
        for name in ("PP-OCRv6_small_det", "PP-OCRv6_small_rec"):
            directory = models / name
            directory.mkdir(parents=True)
            (directory / "inference.onnx").write_bytes(b"")
        (models / "PP-OCRv6_small_rec" / "dict.txt").write_text("", encoding="utf-8")
        with patch.object(QMessageBox, "exec", return_value=0) as execute:
            ready = window._ocr_models_ready([self._ocr_task()])
        self.assertTrue(ready)
        self.assertEqual(execute.call_count, 0)


class WindowLogTests(MainWindowTestCase):
    def test_append_log_timestamps_plain_messages_and_keeps_worker_ones(self) -> None:
        window = self.make_window()
        window._append_log("普通消息")
        window._append_log("[01:02:03] 带时间戳")
        pending = window.run_log._pending
        self.assertTrue(pending[-2].endswith("普通消息"))
        self.assertEqual(pending[-1], "[01:02:03] 带时间戳")


class WindowRunTests(MainWindowTestCase):
    def test_single_run_creates_a_worker_and_returns_to_idle(self) -> None:
        window = self.make_window()
        task = window.tasks[0]
        # 该任务含 OCR 定位动作；这里测的是 worker 的编排，
        # OCR 模型是否就绪由专门的守卫测试覆盖。
        with patch.object(window, "_make_adb", return_value=MagicMock()), patch.object(
            window.run_log, "open_file"
        ), patch("free_app.ui.main_window.TaskWorker") as worker_class, patch(
            "free_app.ui.main_window.QThread"
        ) as thread_class, patch(
            "free_app.ui.main_window.ocr_models_ready", return_value=True
        ):
            worker = worker_class.return_value
            self.assertTrue(window._prepare_run([task]))
            self.assertIs(window.worker, worker)
            worker.run.assert_not_called()
        self.assertIsNotNone(window.worker_thread)
        self.assertFalse(window.main_page.task_list.isEnabled())
        thread_class.return_value.start.assert_called_once()
        worker_class.assert_called_once()
        # 交给替身线程后，测试结束前断开引用，避免清理阶段仍认为线程在跑。
        window.worker_thread = None

    def test_stop_request_reaches_the_worker(self) -> None:
        window = self.make_window()
        worker = MagicMock()
        window.worker = worker
        window.worker_thread = MagicMock()
        window.run_mode = "single"
        window._stop_task()
        worker.stop.assert_called_once()

    def test_batch_results_update_task_states_and_mark_skipped(self) -> None:
        window = self.make_window()
        tasks = window.tasks[:2]
        window.active_tasks = list(tasks)
        window._batch_task_started(tasks[0].id, 1, 2)
        window._batch_task_finished(RunResult(tasks[0].id, RunStatus.SUCCESS, 1, 1))
        window._batch_finished(
            BatchRunResult(
                status=RunStatus.FAILED,
                results=(RunResult(tasks[0].id, RunStatus.SUCCESS, 1, 1),),
                total_tasks=2,
                completed_tasks=1,
                failed_task=tasks[1].id,
            )
        )
        self.assertEqual(window.task_states[tasks[0].id], "success")
        self.assertEqual(window.task_states[tasks[1].id], "skipped")

    def test_successful_runs_record_todays_completion(self) -> None:
        window = self.make_window()
        task = window.tasks[0]
        window._single_finished(RunResult(task.id, RunStatus.SUCCESS, 1, 1))
        completions = load_completions(window.completions_path)
        self.assertIn(task.id, completions)
        window._apply_today_completion_states()
        self.assertEqual(window.task_states[task.id], "success")

    def test_failures_and_internal_tasks_are_not_recorded(self) -> None:
        window = self.make_window()
        task = window.tasks[0]
        window._record_completion(RunResult(task.id, RunStatus.FAILED, 0, 1))
        window._record_completion(RunResult("_debug", RunStatus.SUCCESS, 1, 1))
        self.assertEqual(load_completions(window.completions_path), {})

    def test_completion_write_failures_are_logged_only(self) -> None:
        window = self.make_window()
        task = window.tasks[0]
        with patch(
            "free_app.ui.main_window.mark_completed", side_effect=OSError("readonly")
        ):
            window._record_completion(RunResult(task.id, RunStatus.SUCCESS, 1, 1))
        self.assertTrue(any("完成记录写入失败" in line for line in window.run_log._pending))

    def test_start_all_skips_tasks_completed_today(self) -> None:
        window = self.make_window()
        done = window.tasks[0]
        mark_completed(window.completions_path, done.id, datetime.now())
        with patch.object(window, "_save_task_order"), patch.object(
            window, "_prepare_run", return_value=True
        ) as prepare:
            window._start_all_tasks()
        selected = prepare.call_args.args[0]
        self.assertNotIn(done.id, [task.id for task in selected])

    def test_start_all_warns_when_every_task_is_done_today(self) -> None:
        window = self.make_window()
        for task in window.tasks:
            mark_completed(window.completions_path, task.id, datetime.now())
        with patch("free_app.ui.main_window.QMessageBox.warning") as warning, patch.object(
            window, "_save_task_order"
        ), patch.object(window, "_prepare_run") as prepare:
            window._start_all_tasks()
        warning.assert_called_once()
        self.assertIn("今日已完成", warning.call_args.args[2])
        prepare.assert_not_called()


class WindowPageTests(MainWindowTestCase):
    def test_settings_page_opens_and_returns(self) -> None:
        window = self.make_window()
        window._open_settings()
        self.assertIs(window.pages.currentWidget(), window.settings_page)
        self.assertIsNotNone(window._settings_widget)
        window._close_settings_page()
        self.assertIs(window.pages.currentWidget(), window.main_page)

    def test_settings_page_is_blocked_while_a_task_runs(self) -> None:
        window = self.make_window()
        window.worker_thread = MagicMock()
        window._open_settings()
        self.assertIs(window.pages.currentWidget(), window.main_page)
        self.assertEqual(window.statusBar().currentMessage(), "任务运行中，请先停止任务。")

    def test_task_manager_page_opens_and_returns(self) -> None:
        window = self.make_window()
        window._open_task_manager()
        self.assertIs(window.pages.currentWidget(), window.task_manager_page)
        self.assertIsNotNone(window._task_manager_widget)
        window._task_manager_back()
        self.assertIs(window.pages.currentWidget(), window.main_page)

    def test_task_order_changes_are_persisted(self) -> None:
        window = self.make_window()
        reversed_ids = [task.id for task in reversed(window.tasks)]
        with patch(
            "free_app.ui.main_window.update_settings",
            side_effect=lambda _path, updates: {**window.settings, **updates},
        ) as update:
            with patch.object(window, "_tasks_in_list", return_value=list(reversed(window.tasks))):
                window._save_task_order()
        self.assertEqual(update.call_args.args[1]["task_order"], reversed_ids)

    def test_close_event_asks_about_unsaved_settings_changes(self) -> None:
        # 任务管理的编辑由自动保存落盘，退出时只剩设置页还需要确认。
        window = self.make_window()
        window._open_task_manager()
        with patch.object(
            window, "_confirm_exit_with_unsaved_settings_changes", return_value=False
        ) as confirm:
            event = QCloseEvent()
            window.closeEvent(event)
        confirm.assert_called_once()
        self.assertFalse(event.isAccepted())

    def test_close_event_is_accepted_without_unsaved_changes(self) -> None:
        window = self.make_window()
        event = QCloseEvent()
        with patch.object(
            window, "_confirm_exit_with_unsaved_settings_changes", return_value=True
        ):
            window.closeEvent(event)
        self.assertTrue(event.isAccepted())


class DeviceStatusTests(MainWindowTestCase):
    def test_refresh_joins_pending_probe_and_recovers_on_failure(self) -> None:
        window = self.make_window()
        page = window.main_page
        with patch.object(BackgroundTask, "start") as start, patch(
            "free_app.ui.main_window.QTimer"
        ) as timer:
            window._update_device_status()
            probe = window._device_task
            assert probe is not None
            # 即使线程已退出，在 finished 到达前也应复用这次探测。
            window._refresh_device()
            start.assert_called_once()
            self.assertTrue(page.refresh_busy())
            self.assertFalse(page.refresh_button.isEnabled())
            probe.failed.emit("设备离线")
            probe.finished.emit()
            self.assertIsNone(window._device_task)
            self.assertEqual(window.statusBar().currentMessage(), "设备离线")
            timer.singleShot.assert_called_once()
            timer.singleShot.call_args.args[-1]()
            self.assertFalse(page.refresh_busy())
            self.assertTrue(page.refresh_button.isEnabled())

    def test_refresh_finishing_during_run_keeps_running_state(self) -> None:
        window = self.make_window()
        page = window.main_page
        with patch.object(BackgroundTask, "start"), patch(
            "free_app.ui.main_window.QTimer"
        ) as timer:
            window._refresh_device()
            probe = window._device_task
            assert probe is not None
            window.worker_thread = MagicMock()
            window.statusBar().showMessage("任务运行中")
            probe.succeeded.emit(("ready", "可用", "旧结果"))
            probe.finished.emit()
            timer.singleShot.call_args.args[-1]()
            self.assertEqual(window.statusBar().currentMessage(), "任务运行中")
            self.assertFalse(page.refresh_button.isEnabled())
            self.assertFalse(page.refresh_busy())

    def test_run_finishing_before_probe_requests_fresh_status(self) -> None:
        window = self.make_window()
        with patch.object(BackgroundTask, "start") as start:
            window._update_device_status()
            probe = window._device_task
            assert probe is not None
            window.worker_thread = MagicMock()
            window._thread_finished()
            start.assert_called_once()
            probe.failed.emit("过期状态")
            self.assertNotEqual(window.statusBar().currentMessage(), "过期状态")
            probe.finished.emit()
            self.assertEqual(start.call_count, 2)
            latest = window._device_task
            assert latest is not None
            latest.succeeded.emit(("ready", "可用", "新状态"))
            latest.finished.emit()
            self.assertEqual(window.statusBar().currentMessage(), "新状态")

    def test_close_waits_for_probe_and_worker_without_blocking_or_reprompting(self) -> None:
        window = self.make_window()
        probe = MagicMock()
        worker = MagicMock()
        window._device_task = probe
        window.worker_thread = MagicMock()
        window.worker = worker
        with patch.object(
            window, "_confirm_exit_with_unsaved_settings_changes", return_value=True
        ) as confirm, patch.object(window, "_update_device_status") as update, patch.object(
            window, "close"
        ) as close:
            event = QCloseEvent()
            window.closeEvent(event)
            self.assertFalse(event.isAccepted())
            worker.stop.assert_called_once()
            window._thread_finished()
            close.assert_not_called()
            update.assert_not_called()
            window.closeEvent(event)
            self.assertFalse(event.isAccepted())
            probe.wait.assert_not_called()
            window._on_device_task_finished()
            close.assert_called_once()
            window.closeEvent(event)
            self.assertTrue(event.isAccepted())
            confirm.assert_called_once()

    def test_probe_reports_ready_offline_and_missing_devices(self) -> None:
        window = self.make_window()
        adb = MagicMock()
        with patch.object(window, "_make_adb", return_value=adb), patch(
            "free_app.ui.main_window.mumu_adb_address_from_settings",
            return_value="127.0.0.1:16416",
        ):
            adb.list_devices.return_value = [MagicMock(serial="127.0.0.1:16416", state="device")]
            self.assertEqual(window._probe_device_status()[0], "ready")
            adb.list_devices.return_value = [MagicMock(serial="127.0.0.1:16416", state="offline")]
            self.assertEqual(window._probe_device_status()[0], "error")
            adb.list_devices.return_value = []
            self.assertEqual(window._probe_device_status()[1], "MuMu · 未找到设备")

    def test_probe_requires_a_dynamic_address(self) -> None:
        window = self.make_window()
        with patch.object(window, "_make_adb", return_value=MagicMock()), patch(
            "free_app.ui.main_window.mumu_adb_address_from_settings",
            return_value=None,
        ), self.assertRaisesRegex(Exception, "未返回动态 ADB 地址"):
            window._probe_device_status()

    def test_status_updates_the_badge_and_status_bar(self) -> None:
        window = self.make_window()
        window._set_device_status("ready", "MuMu · 可用", "设备可用")
        self.assertEqual(window.main_page.device_label.text(), "MuMu · 可用")
        self.assertEqual(window.statusBar().currentMessage(), "设备可用")

class RunOrchestrationTests(MainWindowTestCase):
    def test_screenshot_flag_follows_the_retention_limit(self) -> None:
        window = self.make_window()
        window.settings["max_screenshot_files"] = -1
        self.assertTrue(window._effective_screenshots_enabled())
        window.settings["max_screenshot_files"] = 0
        self.assertFalse(window._effective_screenshots_enabled())

    def test_execution_controls_switch_between_idle_and_running(self) -> None:
        window = self.make_window()
        window.run_mode = "batch"
        window._set_execution_controls("running")
        self.assertEqual(window.main_page.run_all_button.text(), "停止")
        self.assertFalse(window.main_page.start_button.isEnabled())
        window._set_execution_controls("stopping")
        self.assertEqual(window.main_page.run_all_button.text(), "正在停止…")
        window._set_execution_controls("idle")
        self.assertEqual(window.main_page.run_all_button.text(), "执行全部")
        self.assertEqual(window.main_page.start_button.text(), "执行")

    def test_batch_progress_and_started_update_the_list(self) -> None:
        window = self.make_window()
        task = window.tasks[0]
        window._batch_task_started(task.id, 1, 3)
        self.assertEqual(window.task_states[task.id], "running")
        window._batch_progress(task.id, 2, 5, "点击")
        self.assertEqual(window.task_states[task.id], "running")

    def test_thread_finished_returns_the_window_to_idle(self) -> None:
        window = self.make_window()
        thread = MagicMock()
        window.worker_thread = thread
        window.worker = MagicMock()
        window.run_mode = "single"
        with patch.object(window, "_update_device_status"):
            window._thread_finished()
        thread.deleteLater.assert_called_once()
        self.assertIsNone(window.worker_thread)
        self.assertIsNone(window.worker)
        self.assertIsNone(window.run_mode)
        self.assertTrue(window.main_page.task_list.isEnabled())

    def test_task_manager_feedback_is_forwarded_to_the_page(self) -> None:
        window = self.make_window()
        with patch.object(
            window.task_manager_page, "show_copy_feedback"
        ) as feedback:
            window._show_task_manager_feedback("已复制包名")
        feedback.assert_called_once_with("已复制包名")

    def test_pointer_toggle_is_reverted_when_backgrounding_fails(self) -> None:
        window = self.make_window()
        window._open_task_manager()
        page = window.task_manager_page
        page.task_manager_pointer_button.blockSignals(True)
        page.task_manager_pointer_button.setChecked(True)
        page.task_manager_pointer_button.blockSignals(False)
        window._revert_pointer_toggle(True)
        self.assertFalse(page.task_manager_pointer_button.isChecked())

    def test_task_manager_changes_reload_the_task_list(self) -> None:
        window = self.make_window()
        with patch.object(window, "_resync_tasks_and_ui", return_value=True) as resync:
            window._on_task_manager_changed()
        resync.assert_called_once()

    def test_task_manager_run_action_builds_a_debug_worker(self) -> None:
        window = self.make_window()
        window._open_task_manager()
        with patch.object(window, "_prepare_run", return_value=True) as prepare:
            window._run_single_action_from_manager([{"type": "back"}], "调试动作", "")
        tasks = prepare.call_args.args[0]
        self.assertEqual(len(tasks), 1)
        self.assertTrue(tasks[0].id.startswith("_"))
        self.assertEqual(window.run_mode, "debug")

    def test_run_action_is_refused_while_another_run_is_active(self) -> None:
        window = self.make_window()
        window.worker_thread = MagicMock()
        with patch("free_app.ui.main_window.QMessageBox.warning") as warning, patch.object(
            window, "_prepare_run"
        ) as prepare:
            window._run_single_action_from_manager([{"type": "back"}], "pkg", "名字")
        warning.assert_called_once()
        prepare.assert_not_called()

    def test_empty_or_invalid_actions_are_rejected(self) -> None:
        window = self.make_window()
        window._open_task_manager()
        with patch("free_app.ui.main_window.QMessageBox.warning") as warning, patch.object(
            window, "_prepare_run"
        ) as prepare:
            window._run_single_action_from_manager([], "pkg", "名字")
            window._run_single_action_from_manager([{"no_type": 1}], "pkg", "名字")
        self.assertEqual(warning.call_count, 2)
        prepare.assert_not_called()

class TaskStateIdentityTests(MainWindowTestCase):
    """主页持有窗口的 task_states 字典，换对象会让列表状态停止刷新。"""

    def test_page_shares_the_window_state_dict(self) -> None:
        window = self.make_window()
        self.assertIs(window.main_page.task_states, window.task_states)

    def test_reset_keeps_the_same_dict_object(self) -> None:
        window = self.make_window()
        shared = window.main_page.task_states
        window._reset_task_states()
        self.assertIs(window.task_states, shared)
        self.assertEqual(set(window.task_states), {task.id for task in window.tasks})
        self.assertEqual(set(window.task_states.values()), {"pending"})

    def test_run_updates_reach_the_page_state(self) -> None:
        window = self.make_window()
        page = window.main_page
        task = window.tasks[0]

        window._prepare_run_reset_probe = True  # 仅作标记，不参与逻辑
        window._reset_task_states()
        window._batch_task_started(task.id, 1, len(window.tasks))
        self.assertEqual(page.task_states[task.id], "running")

        window._batch_task_finished(RunResult(task.id, RunStatus.SUCCESS, 1, 1))
        self.assertEqual(page.task_states[task.id], "success")

    def test_task_list_shows_the_running_state(self) -> None:
        window = self.make_window()
        task = window.tasks[0]
        window._reset_task_states()
        window._batch_task_started(task.id, 1, len(window.tasks))
        window._update_task_item(task.id)
        items = [
            window.main_page.task_list.item(row)
            for row in range(window.main_page.task_list.count())
        ]
        texts = [item.text() for item in items]
        self.assertTrue(any("运行中" in text for text in texts), texts)
