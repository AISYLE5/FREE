from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from free_app.core.models import Action, RunResult, RunStatus
from free_app.device.adb import AdbError
from free_app.runtime import instance_lock as lock_module
from free_app.runtime.app_lifecycle import cleanup_apps
from free_app.runtime.instance_lock import InstanceLock, LockError
from free_app.runtime.task_runner import (
    batch_tasks_to_run,
    run_task_executions,
    task_execution_count,
)

from tests.helpers import make_task, sanitized_settings


def result(status: RunStatus, task_id: str = "demo", error: str | None = None) -> RunResult:
    return RunResult(task_id, status, 1, 1, error=error)


class ExecutionCountTests(unittest.TestCase):
    def test_missing_entries_default_to_one(self) -> None:
        settings = sanitized_settings({"task_execution_counts": {"a": 3}})
        self.assertEqual(task_execution_count(settings, "a"), 3)
        self.assertEqual(task_execution_count(settings, "b"), 1)

    def test_dirty_values_raise_instead_of_silently_coercing(self) -> None:
        with self.assertRaises(ValueError):
            task_execution_count({"task_execution_counts": {"a": "x"}}, "a")


class BatchSelectionTests(unittest.TestCase):
    def test_zero_count_and_excluded_tasks_are_skipped(self) -> None:
        settings = sanitized_settings(
            {"task_execution_counts": {"a": 2, "b": 0, "c": 1}}
        )
        tasks = [make_task("a"), make_task("b"), make_task("c")]
        self.assertEqual(
            [task.id for task in batch_tasks_to_run(tasks, settings)], ["a", "c"]
        )
        self.assertEqual(
            [task.id for task in batch_tasks_to_run(tasks, settings, ["c"])], ["a"]
        )


class RunExecutionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.logs: list[str] = []
        self.task = make_task()

    def run_with(self, attempts: list[RunResult], count: int, **kwargs) -> RunResult:
        remaining = list(attempts)

        def attempt() -> RunResult:
            return remaining.pop(0)

        return run_task_executions(
            self.task, attempt, count, self.logs.append, **kwargs
        )

    def test_success_stops_after_the_first_attempt(self) -> None:
        self.assertEqual(
            self.run_with([result(RunStatus.SUCCESS)], 3).status, RunStatus.SUCCESS
        )
        self.assertEqual(len([line for line in self.logs if "任务尝试" in line]), 2)

    def test_failures_are_retried_up_to_the_configured_count(self) -> None:
        attempts = [result(RunStatus.FAILED, error="boom")] * 2 + [
            result(RunStatus.SUCCESS)
        ]
        self.assertEqual(
            self.run_with(attempts, 3).status, RunStatus.SUCCESS
        )

    def test_exhausted_attempts_return_the_last_failure(self) -> None:
        attempts = [result(RunStatus.FAILED, error=f"e{index}") for index in range(3)]
        final = self.run_with(attempts, 3)
        self.assertEqual(final.status, RunStatus.FAILED)
        self.assertEqual(final.error, "e2")

    def test_single_execution_never_retries(self) -> None:
        self.assertEqual(
            self.run_with([result(RunStatus.FAILED, error="boom")], 1).status,
            RunStatus.FAILED,
        )

    def test_fatal_device_errors_skip_the_remaining_attempts(self) -> None:
        attempts = [result(RunStatus.FAILED, error="device offline")] * 3
        final = self.run_with(
            attempts, 3, fatal_error_predicate=lambda message: "offline" in message
        )
        self.assertEqual(final.status, RunStatus.FAILED)
        self.assertTrue(any("不再重试剩余 2 次" in line for line in self.logs))

    def test_stop_event_prevents_further_attempts(self) -> None:
        stop_event = Event()
        attempts = [result(RunStatus.FAILED, error="boom")]

        def attempt() -> RunResult:
            stop_event.set()
            return attempts.pop(0)

        final = run_task_executions(
            self.task, attempt, 3, self.logs.append, stop_event=stop_event
        )
        self.assertEqual(final.status, RunStatus.FAILED)
        self.assertFalse(any("将重新尝试" in line for line in self.logs))

    def test_cleanup_and_reconnect_run_before_the_retry(self) -> None:
        attempts = [result(RunStatus.FAILED, error="boom"), result(RunStatus.SUCCESS)]
        calls: list[str] = []

        def attempt() -> RunResult:
            return attempts.pop(0)

        run_task_executions(
            self.task,
            attempt,
            2,
            self.logs.append,
            cleanup_callback=lambda: calls.append("cleanup"),
            reconnect_callback=lambda: calls.append("reconnect"),
        )
        self.assertEqual(calls, ["cleanup", "reconnect"])

    def test_callback_failures_are_logged_and_do_not_stop_the_retry(self) -> None:
        attempts = [result(RunStatus.FAILED, error="boom"), result(RunStatus.SUCCESS)]

        def attempt() -> RunResult:
            return attempts.pop(0)

        def boom() -> None:
            raise RuntimeError("nope")

        final = run_task_executions(
            self.task,
            attempt,
            2,
            self.logs.append,
            cleanup_callback=boom,
            reconnect_callback=boom,
        )
        self.assertEqual(final.status, RunStatus.SUCCESS)
        self.assertTrue(any("App 清理失败" in line for line in self.logs))
        self.assertTrue(any("ADB 重连失败" in line for line in self.logs))


class CleanupTests(unittest.TestCase):
    class FakeAdb:
        """按给定列表返回第三方包名，并记录被关闭的包。"""

        def __init__(self, packages: list[str], error: Exception | None = None) -> None:
            self.packages = packages
            self.error = error
            self.stopped: list[str] = []

        def list_third_party_packages(self) -> list[str]:
            if self.error is not None:
                raise self.error
            return list(self.packages)

        def force_stop(self, package: str) -> None:
            self.stopped.append(package)

    def test_every_third_party_package_is_stopped(self) -> None:
        adb = self.FakeAdb(["com.demo.one", "com.demo.two"])
        logs: list[str] = []
        cleanup_apps(adb, sanitized_settings({"cleanup_delay_seconds": 0}), logs.append)
        self.assertEqual(adb.stopped, ["com.demo.one", "com.demo.two"])
        self.assertTrue(any("清理完成：2/2" in line for line in logs))

    def test_cleanup_can_be_disabled(self) -> None:
        adb = self.FakeAdb(["com.demo.one"])
        logs: list[str] = []
        cleanup_apps(
            adb,
            sanitized_settings({"cleanup_after_task": False}),
            logs.append,
        )
        self.assertEqual(adb.stopped, [])
        self.assertTrue(any("cleanup_after_task=False" in line for line in logs))

    def test_empty_device_is_reported_without_stopping_anything(self) -> None:
        adb = self.FakeAdb([])
        logs: list[str] = []
        cleanup_apps(adb, sanitized_settings({"cleanup_delay_seconds": 0}), logs.append)
        self.assertEqual(adb.stopped, [])
        self.assertTrue(any("没有第三方应用" in line for line in logs))

    def test_package_listing_failure_skips_the_cleanup(self) -> None:
        adb = self.FakeAdb([], error=AdbError("device offline"))
        logs: list[str] = []
        cleanup_apps(adb, sanitized_settings({"cleanup_delay_seconds": 0}), logs.append)
        self.assertEqual(adb.stopped, [])
        self.assertTrue(any("无法读取应用列表" in line for line in logs))

    def test_force_stop_failures_are_logged_and_skipped(self) -> None:
        class BrokenAdb(CleanupTests.FakeAdb):
            def force_stop(self, package: str) -> None:
                raise AdbError(f"cannot stop {package}")

        adb = BrokenAdb(["com.demo.one", "com.demo.two"])
        logs: list[str] = []
        cleanup_apps(adb, sanitized_settings({"cleanup_delay_seconds": 0}), logs.append)
        self.assertTrue(any("关闭 App 进程失败" in line for line in logs))
        self.assertTrue(any("清理完成：0/2" in line for line in logs))


class InstanceLockTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def make_lock(self, vmindex: str = "0") -> InstanceLock:
        return InstanceLock(vmindex, self.directory)

    def test_acquire_and_release_round_trip(self) -> None:
        lock = self.make_lock()
        logs: list[str] = []
        lock.acquire(logs.append)
        self.assertTrue(any("已锁定 MuMu 实例 0" in line for line in logs))
        lock.release()
        lock.release()

    def test_second_lock_on_the_same_index_is_rejected(self) -> None:
        first = self.make_lock()
        first.acquire()
        self.addCleanup(first.release)
        with self.assertRaisesRegex(LockError, "正被另一个 FREE 进程"):
            self.make_lock().acquire()

    def test_different_indices_do_not_conflict(self) -> None:
        first = self.make_lock("0")
        second = self.make_lock("1")
        first.acquire()
        second.acquire()
        first.release()
        second.release()

    def test_context_manager_releases(self) -> None:
        with self.make_lock() as lock:
            self.assertIsNotNone(lock._handle)
        self.assertIsNone(lock._handle)
        self.assertFalse(lock.path.exists())

    def test_owner_pid_is_recorded_and_reported(self) -> None:
        lock = self.make_lock()
        lock.acquire()
        self.addCleanup(lock.release)
        self.assertEqual(lock.owner_path.read_text(encoding="ascii"), str(os.getpid()))
        with self.assertRaisesRegex(LockError, str(os.getpid())):
            self.make_lock().acquire()

    def test_stale_lock_files_are_reclaimed(self) -> None:
        lock = self.make_lock()
        lock.path.write_text("stale", encoding="utf-8")
        lock.owner_path.write_text("not-a-pid", encoding="ascii")
        lock.acquire()
        lock.release()

    def test_lock_directory_is_created_on_demand(self) -> None:
        nested = self.directory / "a" / "b"
        lock = InstanceLock("0", nested)
        lock.acquire()
        self.assertTrue(nested.is_dir())
        lock.release()

    def test_default_lock_directory_lives_under_temp(self) -> None:
        with patch.dict(os.environ, {"TEMP": str(self.directory)}, clear=False):
            self.assertEqual(
                lock_module.default_lock_directory(), self.directory / "free-mumu-locks"
            )

    def test_lock_primitive_wraps_os_errors(self) -> None:
        lock = self.make_lock()
        with patch.object(lock_module, "lock_file", side_effect=OSError("busy")):
            with self.assertRaisesRegex(LockError, "被其他进程持有"):
                lock.acquire()
