from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import MagicMock, patch

from free_app.core.models import BatchRunResult, RunResult, RunStatus
from free_app.device.adb import AdbError
from free_app.device.mumu import MuMuStopRequested
from free_app.runtime import worker as worker_module
from free_app.runtime.worker import (
    BatchTaskWorker,
    TaskWorker,
    _fatal_device_error,
    _prune_outputs,
    ensure_device_ready,
    reconnect_device,
)

from tests.helpers import FakeAdb, make_task, sanitized_settings


def success(task_id: str = "demo") -> RunResult:
    return RunResult(task_id, RunStatus.SUCCESS, 1, 1)


def failure(task_id: str = "demo", error: str = "boom") -> RunResult:
    return RunResult(task_id, RunStatus.FAILED, 0, 1, error=error)


class FatalErrorTests(unittest.TestCase):
    def test_device_level_messages_are_fatal(self) -> None:
        for message in (
            "设备 127.0.0.1:16416 当前状态为 offline",
            "ADB 命令失败: adb.exe: device offline",
            "MuMu ADB 设备未上线: 127.0.0.1:16416",
            "MuMu 实例 1 未返回动态 ADB 地址",
            "等待 MuMu 动态 ADB 地址超时，最后状态: 未分配",
            "等待 MuMu ADB 设备超时: 127.0.0.1:16416",
            "error: device not found",
        ):
            with self.subTest(message=message):
                self.assertTrue(_fatal_device_error(message))

    def test_action_level_failures_are_retryable(self) -> None:
        for message in (
            "UI 未找到可点击目标: {'texts': ['签到']}",
            "OCR 未找到可点击目标",
            "目标控件已禁用: 签到",
            "compound 展开失败",
        ):
            with self.subTest(message=message):
                self.assertFalse(_fatal_device_error(message))


class DeviceRecoveryTests(unittest.TestCase):
    def test_online_device_is_left_alone(self) -> None:
        adb = MagicMock()
        logs: list[str] = []
        self.assertTrue(ensure_device_ready(adb, sanitized_settings(), logs.append))
        adb.reconnect.assert_not_called()
        self.assertEqual(logs, [])

    def test_reconnect_recovers_an_offline_device(self) -> None:
        adb = MagicMock()
        adb.select_device.side_effect = [AdbError("offline"), None]
        adb.reconnect.return_value = True
        logs: list[str] = []
        self.assertTrue(ensure_device_ready(adb, sanitized_settings(), logs.append))
        self.assertTrue(any("ADB 设备已重新连接" in line for line in logs))

    def test_instance_is_reprepared_when_reconnect_fails(self) -> None:
        adb = MagicMock()
        adb.select_device.side_effect = AdbError("offline")
        adb.reconnect.return_value = False
        with patch.object(worker_module, "prepare_device") as prepare:
            self.assertTrue(ensure_device_ready(adb, sanitized_settings(), lambda _m: None))
        prepare.assert_called_once()

    def test_recovery_failure_is_reported(self) -> None:
        adb = MagicMock()
        adb.select_device.side_effect = AdbError("offline")
        adb.reconnect.return_value = False
        with patch.object(worker_module, "prepare_device", side_effect=AdbError("no mumu")):
            self.assertFalse(ensure_device_ready(adb, sanitized_settings(), lambda _m: None))

    def test_stop_request_skips_recovery(self) -> None:
        adb = MagicMock()
        adb.select_device.side_effect = AdbError("offline")
        stop_event = Event()
        stop_event.set()
        self.assertFalse(
            ensure_device_ready(adb, sanitized_settings(), lambda _m: None, stop_event)
        )
        adb.reconnect.assert_not_called()

    def test_reconnect_helper_logs_failures(self) -> None:
        adb = MagicMock()
        adb.reconnect.side_effect = AdbError("boom")
        logs: list[str] = []
        self.assertFalse(reconnect_device(adb, logs.append))
        self.assertTrue(any("ADB 设备重连异常" in line for line in logs))


class PruneOutputTests(unittest.TestCase):
    def test_logs_and_screenshots_are_pruned_by_their_own_limits(self) -> None:
        settings = sanitized_settings({"max_log_files": 2, "max_screenshot_files": 3})
        with patch.object(worker_module, "prune_files") as prune:
            _prune_outputs(settings, Path("base"), lambda _m: None)
        self.assertEqual([call.args[1] for call in prune.call_args_list], [2, 3])

    def test_dirty_limits_raise_instead_of_silently_coercing(self) -> None:
        with self.assertRaises(ValueError):
            _prune_outputs({"max_log_files": "x"}, Path("base"), lambda _m: None)


class WorkerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        # 收尾清理默认会真的睡 cleanup_delay_seconds（5s），这里归零。
        self.settings = sanitized_settings(
            {
                "close_mumu_after_run": False,
                "close_mumu_app_after_run": False,
                "cleanup_delay_seconds": 0,
            }
        )
        self.adb = FakeAdb()
        self.logs: list[str] = []

    def make_single(self, task=None, **kwargs) -> TaskWorker:
        worker = TaskWorker(
            task or make_task(),
            self.adb,
            self.base / "shots",
            settings=self.settings,
            base_directory=self.base,
            **kwargs,
        )
        worker.log_message.connect(self.logs.append)
        return worker

    def make_batch(self, tasks, **kwargs) -> BatchTaskWorker:
        worker = BatchTaskWorker(
            list(tasks),
            self.adb,
            self.base / "shots",
            settings=self.settings,
            base_directory=self.base,
            **kwargs,
        )
        worker.log_message.connect(self.logs.append)
        return worker


class SingleWorkerTests(WorkerTestCase):
    def test_successful_run_notifies_and_releases_the_lock(self) -> None:
        worker = self.make_single()
        results: list[RunResult] = []
        worker.finished.connect(results.append)
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker.engine, "run", return_value=success()
        ), patch.object(worker_module, "send_run_notification") as notify:
            worker.run()
        self.assertEqual([result.status for result in results], [RunStatus.SUCCESS])
        notify.assert_called_once()
        self.assertFalse(worker._lock_acquired)

    def test_debug_mode_skips_cleanup_and_notification(self) -> None:
        worker = self.make_single(debug=True)
        with patch.object(worker_module, "connect_to_running_mumu"), patch.object(
            worker.engine, "run", return_value=success()
        ), patch.object(worker_module, "send_run_notification") as notify, patch.object(
            worker_module, "_shutdown_all"
        ) as shutdown:
            worker.run()
        notify.assert_not_called()
        shutdown.assert_not_called()

    def test_engine_exceptions_become_failed_results(self) -> None:
        worker = self.make_single()
        results: list[RunResult] = []
        worker.finished.connect(results.append)
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker.engine, "run", side_effect=RuntimeError("kaboom")
        ), patch.object(worker_module, "send_run_notification"):
            worker.run()
        self.assertEqual(results[0].status, RunStatus.FAILED)
        self.assertEqual(results[0].error, "kaboom")

    def test_prepare_failures_shut_down_and_still_finish(self) -> None:
        worker = self.make_single()
        results: list[RunResult] = []
        worker.finished.connect(results.append)
        with patch.object(
            worker_module, "prepare_device", side_effect=AdbError("no device")
        ), patch.object(worker_module, "_shutdown_all") as shutdown, patch.object(
            worker_module, "send_run_notification"
        ):
            worker.run()
        shutdown.assert_called_once()
        self.assertEqual(results[0].status, RunStatus.FAILED)

    def test_stop_during_prepare_reports_a_stopped_result(self) -> None:
        worker = self.make_single()
        results: list[RunResult] = []
        worker.finished.connect(results.append)
        with patch.object(
            worker_module, "prepare_device", side_effect=MuMuStopRequested("stop")
        ), patch.object(worker_module, "_shutdown_all"), patch.object(
            worker_module, "send_run_notification"
        ):
            worker.run()
        self.assertEqual(results[0].status, RunStatus.STOPPED)

    def test_missing_instance_lock_skips_shutdown(self) -> None:
        worker = self.make_single()
        with patch.object(
            worker, "_acquire_instance_lock", side_effect=RuntimeError("locked")
        ), patch.object(worker.engine, "run", return_value=success()), patch.object(
            worker_module, "_shutdown_all"
        ) as shutdown, patch.object(worker_module, "send_run_notification"):
            worker.run()
        shutdown.assert_not_called()
        self.assertTrue(any("未持有实例锁" in line for line in self.logs))

    def test_stop_requests_reach_the_engine(self) -> None:
        worker = self.make_single()
        with patch.object(worker.engine, "request_stop") as request_stop:
            worker.stop()
        self.assertTrue(worker._stop_requested.is_set())
        request_stop.assert_called_once()

    def test_notification_failures_never_swallow_finished(self) -> None:
        worker = self.make_single()
        results: list[RunResult] = []
        worker.finished.connect(results.append)
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker.engine, "run", return_value=success()
        ), patch.object(
            worker_module, "send_run_notification", side_effect=RuntimeError("smtp")
        ):
            worker.run()
        self.assertEqual(len(results), 1)
        self.assertTrue(any("收尾处理失败" in line for line in self.logs))


class BatchWorkerTests(WorkerTestCase):
    def test_tasks_run_in_order_and_stop_after_a_success(self) -> None:
        tasks = [make_task("a"), make_task("b")]
        worker = self.make_batch(tasks)
        results: list[RunResult] = []
        worker.task_finished.connect(results.append)
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker_module, "ensure_device_ready", return_value=True
        ), patch.object(
            worker_module, "build_ocr_client"
        ), patch.object(
            worker_module, "_run_engine_attempt", side_effect=lambda _e, task, _l: success(task.id)
        ), patch.object(worker_module, "send_run_notification"):
            worker.run()
        self.assertEqual([result.task_id for result in results], ["a", "b"])

    def test_execution_count_controls_retries(self) -> None:
        self.settings = sanitized_settings(
            {"task_execution_counts": {"a": 3}, "cleanup_delay_seconds": 0}
        )
        worker = self.make_batch([make_task("a")])
        attempts = [failure("a"), failure("a"), success("a")]
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker_module, "ensure_device_ready", return_value=True
        ), patch.object(worker_module, "build_ocr_client"), patch.object(
            worker_module, "_run_engine_attempt", side_effect=lambda _e, _t, _l: attempts.pop(0)
        ), patch.object(worker_module, "send_run_notification"):
            worker.run()
        self.assertEqual(attempts, [])

    def test_zero_count_tasks_are_skipped(self) -> None:
        self.settings = sanitized_settings(
            {"task_execution_counts": {"a": 0}, "cleanup_delay_seconds": 0}
        )
        worker = self.make_batch([make_task("a"), make_task("b")])
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker_module, "ensure_device_ready", return_value=True
        ), patch.object(worker_module, "build_ocr_client"), patch.object(
            worker_module, "_run_engine_attempt", side_effect=lambda _e, task, _l: success(task.id)
        ), patch.object(worker_module, "send_run_notification"):
            worker.run()
        self.assertTrue(any("开始任务 [2/2]: 任务 b" in line for line in self.logs))

    def test_stop_request_breaks_out_of_the_loop(self) -> None:
        worker = self.make_batch([make_task("a"), make_task("b")])
        worker._stop_requested.set()
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker_module, "send_run_notification"
        ), patch.object(worker_module, "_shutdown_all"):
            worker.run()
        self.assertFalse(any("开始任务 [2/2]" in line for line in self.logs))

    def test_prepare_failure_emits_a_stopped_result(self) -> None:
        worker = self.make_batch([make_task("a")])
        results: list[RunResult] = []
        worker.task_finished.connect(results.append)
        with patch.object(
            worker_module, "prepare_device", side_effect=MuMuStopRequested("stop")
        ), patch.object(worker_module, "send_run_notification"), patch.object(
            worker_module, "_shutdown_all"
        ):
            worker.run()
        self.assertEqual(results[0].status, RunStatus.STOPPED)

    def test_prepare_error_emits_a_failed_result(self) -> None:
        worker = self.make_batch([make_task("a")])
        results: list[RunResult] = []
        worker.task_finished.connect(results.append)
        with patch.object(
            worker_module, "prepare_device", side_effect=AdbError("no device")
        ), patch.object(worker_module, "send_run_notification"), patch.object(
            worker_module, "_shutdown_all"
        ):
            worker.run()
        self.assertEqual(results[0].status, RunStatus.FAILED)
        self.assertEqual(results[0].error, "no device")

    def test_config_errors_fail_the_summary(self) -> None:
        from free_app.config import TaskFileError

        worker = self.make_batch(
            [make_task("a")], config_errors=(TaskFileError(Path("x.json"), "坏"),)
        )
        summaries: list[BatchRunResult] = []
        worker.finished.connect(summaries.append)
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker_module, "ensure_device_ready", return_value=True
        ), patch.object(worker_module, "build_ocr_client"), patch.object(
            worker_module, "_run_engine_attempt", return_value=success("a")
        ), patch.object(worker_module, "send_run_notification"):
            worker.run()
        self.assertEqual(summaries[0].status, RunStatus.FAILED)
        self.assertTrue(any("已损坏" in line for line in self.logs))

    def test_engine_creation_failures_do_not_skip_later_tasks(self) -> None:
        worker = self.make_batch([make_task("a"), make_task("b")])
        calls = {"count": 0}

        def make_engine(_task_id: str):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("no ocr")
            return MagicMock()

        with patch.object(worker_module, "prepare_device"), patch.object(
            worker_module, "ensure_device_ready", return_value=True
        ), patch.object(worker, "_make_engine", side_effect=make_engine), patch.object(
            worker_module, "_run_engine_attempt", return_value=success("b")
        ), patch.object(worker_module, "send_run_notification"):
            worker.run()
        self.assertEqual(calls["count"], 2)

    def test_device_is_checked_between_tasks(self) -> None:
        worker = self.make_batch([make_task("a"), make_task("b")])
        with patch.object(worker_module, "prepare_device"), patch.object(
            worker_module, "ensure_device_ready", return_value=True
        ) as check, patch.object(worker_module, "build_ocr_client"), patch.object(
            worker_module, "_run_engine_attempt", side_effect=lambda _e, task, _l: success(task.id)
        ), patch.object(worker_module, "send_run_notification"):
            worker.run()
        self.assertEqual(check.call_count, 2)

    def test_missing_lock_skips_shutdown(self) -> None:
        worker = self.make_batch([make_task("a")])
        with patch.object(
            worker, "_acquire_instance_lock", side_effect=RuntimeError("locked")
        ), patch.object(worker_module, "_shutdown_all") as shutdown, patch.object(
            worker_module, "send_run_notification"
        ):
            worker.run()
        shutdown.assert_not_called()
        self.assertTrue(any("未持有实例锁，跳过 MuMu 关闭" in line for line in self.logs))

    def test_stop_reaches_the_current_engine(self) -> None:
        worker = self.make_batch([make_task("a")])
        engine = MagicMock()
        worker._current_engine = engine
        worker.stop()
        engine.request_stop.assert_called_once()

    def test_stop_during_engine_creation_prevents_running_the_task(self) -> None:
        task = make_task()
        worker = self.make_batch([task])
        engine = MagicMock()

        def create_engine(_task_id: str):
            worker.stop()
            return engine

        with patch.object(worker, "_make_engine", side_effect=create_engine):
            result = worker._run_attempt(task)
        self.assertEqual(result.status, RunStatus.STOPPED)
        engine.run.assert_not_called()
        self.assertIsNone(worker._current_engine)
