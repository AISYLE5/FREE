from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from threading import Event
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

from free_app.config import (
    DEFAULT_MAX_LOG_FILES,
    DEFAULT_MAX_SCREENSHOT_FILES,
    TaskFileError,
    resolve_path,
)
from free_app.core.helpers import LogCallback, ProgressCallback
from free_app.core.models import BatchRunResult, RunResult, RunStatus, TaskDefinition
from free_app.device.adb import AdbClient
from free_app.device.mumu import (
    MuMuStopRequested,
    connect_to_running_mumu,
    prepare_device,
    shutdown_mumu,
    shutdown_mumu_app,
)
from free_app.device.ocr.engine import OnnxOcrClient, build_ocr_client
from free_app.engine import AutomationEngine
from free_app.runtime.app_lifecycle import cleanup_apps
from free_app.runtime.instance_lock import InstanceLock
from free_app.runtime.task_runner import run_task_executions, task_execution_count
from free_app.services.notifications import send_run_notification
from free_app.services.trash import prune_files


def _build_engine(
    adb: AdbClient,
    screenshot_directory: Path,
    settings: dict[str, Any],
    base_directory: Path,
    log_callback: LogCallback,
    progress_callback: ProgressCallback,
    screenshots_enabled: bool,
    ocr_client: OnnxOcrClient,
) -> AutomationEngine:
    """围绕已构建好的 OCR client 组装引擎。

    OCR client 由调用方传入，使昂贵的 ONNX 会话初始化在单任务
    worker 内、批量 worker 的整批任务中各只发生一次，
    而不是每个引擎一次。
    """

    return AutomationEngine(
        adb,
        screenshot_directory=screenshot_directory,
        log_callback=log_callback,
        progress_callback=progress_callback,
        ocr_client=ocr_client,
        ocr_boxes_client=ocr_client.recognize_with_boxes,
        screenshots_enabled=screenshots_enabled,
        log_foreground_package=bool(settings.get("log_foreground_package", False)),
    )


def reconnect_device(
    adb: AdbClient,
    log_callback: Callable[[str], None],
) -> bool:
    """重连所选的网络 ADB 设备。"""

    try:
        if adb.reconnect():
            log_callback("ADB 设备已重新连接")
            return True
    except Exception as exc:
        log_callback(f"ADB 设备重连异常: {exc}")
    return False


def ensure_device_ready(
    adb: AdbClient,
    settings: dict[str, Any],
    log_callback: Callable[[str], None],
    stop_event: Event | None = None,
) -> bool:
    """确认目标 ADB 设备在线；掉线时逐级尝试恢复，成功返回 ``True``。

    恢复顺序由轻到重：先探活，再 ``adb connect`` 重连，最后重新走一遍
    :func:`prepare_device`（按 ``auto_start_mumu`` 决定是否重启实例）。

    事故背景：``prepare_device`` 在批量流程里只跑一次。外部程序（另一个
    自动化工具结束模拟器、宿主进程被强杀）把设备打成 ``offline`` 后，
    剩余任务会全部卡在「准备连接设备」阶段，且因命中设备级故障特征而
    放弃重试，整批任务的剩余部分直接报废。任务之间补一次探测与恢复，
    可以让一次外部干扰只影响当前任务。

    ``stop_event`` 被置位时立即停止恢复：用户已请求停止，再启动实例是
    多余的副作用。该函数自身不抛停止异常——调用方在返回后检查
    ``stop_event`` 即可，避免把「用户停止」误报成设备故障。
    """

    def stopped() -> bool:
        return stop_event is not None and stop_event.is_set()

    try:
        adb.select_device(adb.serial)
        return True
    except Exception as exc:
        if stopped():
            return False
        log_callback(f"ADB 设备探测失败，尝试恢复: {exc}")

    if reconnect_device(adb, log_callback):
        return True
    if stopped():
        return False

    log_callback("ADB 重连无效，重新准备 MuMu 实例")
    try:
        prepare_device(adb, settings, log_callback, stop_event=stop_event)
        return True
    except MuMuStopRequested:
        return False
    except Exception as exc:
        log_callback(f"重新准备 MuMu 实例失败: {exc}")
        return False


def _fatal_device_error(message: str) -> bool:
    """判断错误信息是否属于不可能靠重试恢复的设备级故障。

    实例被外部关闭、设备掉线或 ADB 通道断开时，重试只会重复失败：
    日志事故中 10 次尝试全部在「准备连接设备」阶段空转。命中这些
    特征时提前结束重试，把真实原因留给调用方。
    """

    lowered = message.lower()
    return any(
        marker in lowered
        for marker in (
            "device offline",
            "device not found",
            "no devices",
            "当前状态为 offline",
            "未返回动态 adb 地址",
            "等待 mumu 动态 adb 地址超时",
            "等待 mumu adb 设备超时",
            "adb 设备未上线",
        )
    )


def _run_engine_attempt(
    engine: AutomationEngine,
    task: TaskDefinition,
    log: Callable[[str], None],
) -> RunResult:
    """单次执行尝试：引擎异常统一转为失败的 RunResult。"""

    try:
        return engine.run(task)
    except Exception as exc:
        log(f"任务异常: {exc}")
        return RunResult.failed(
            task.id,
            len(task.actions),
            failed_step="执行任务",
            error=str(exc),
        )


def _cleanup_apps_quietly(
    adb: AdbClient,
    settings: dict[str, Any],
    log: Callable[[str], None],
) -> None:
    """关闭模拟器里的第三方 App；失败只记录，不中断收尾流程。"""

    try:
        cleanup_apps(adb, settings, log)
    except Exception as exc:
        log(f"App 清理失败: {exc}")


def _prune_outputs(
    settings: dict[str, Any],
    base_directory: Path,
    log_callback: Callable[[str], None],
) -> None:
    # 信任边界：清洗层保证 int/str；int() 是消费点断言——契约外脏类型显式
    # 抛错（TypeError/ValueError），不静默透传（与 number_setting 同风格）。
    mode = settings.get("cleanup_mode", "recycle")
    prune_files(
        resolve_path(settings.get("log_directory"), base_directory),
        int(settings.get("max_log_files", DEFAULT_MAX_LOG_FILES)),
        mode,
        log_callback,
    )
    prune_files(
        resolve_path(settings.get("screenshot_directory"), base_directory),
        int(settings.get("max_screenshot_files", DEFAULT_MAX_SCREENSHOT_FILES)),
        mode,
        log_callback,
    )


def _shutdown_all(settings: dict[str, Any], log: LogCallback) -> None:
    """一并关闭 MuMu 实例及其配套 App。"""

    shutdown_mumu(settings, log)
    shutdown_mumu_app(settings, log)


class _WorkerBase(QObject):
    """TaskWorker / BatchTaskWorker 共享的字段与收尾流程。

    收尾（通知 / 清理）绝不允许吞掉 finished：任何异常都先记录，
    finished 一定发出，否则 GUI 会永久等待。
    """

    log_message = Signal(str)
    finished = Signal(object)

    def __init__(
        self,
        settings: dict[str, Any] | None = None,
        base_directory: Path | None = None,
        config_errors: tuple[TaskFileError, ...] = (),
    ):
        super().__init__()
        self.settings = settings or {}
        self.config_errors = tuple(config_errors)
        self.base_directory = base_directory or Path.cwd()
        self._stop_requested = Event()
        self._instance_lock: InstanceLock | None = None
        self._lock_acquired = False

    def _acquire_instance_lock(self) -> None:
        """获取 ``mumu_vm_index`` 的进程级独占锁。

        同一实例被另一个 FREE 进程占用时抛出 :class:`LockError`，
        让本进程在启动模拟器之前就退出，而不是两个进程互相踩踏：
        先结束的进程会关掉实例，后一个进程随即整批任务失败。
        """

        vmindex = str(self.settings.get("mumu_vm_index", 0))
        lock = InstanceLock(vmindex)
        lock.acquire(self.log_message.emit)
        self._instance_lock = lock
        self._lock_acquired = True

    def _release_instance_lock(self) -> None:
        if self._instance_lock is not None:
            self._instance_lock.release()
            self._instance_lock = None
        self._lock_acquired = False

    def _finish_with(
        self,
        outcome: RunResult | BatchRunResult,
        tasks: Sequence[TaskDefinition],
        *,
        notify: bool = True,
        label: str = "任务",
    ) -> None:
        """发送通知、清理输出文件并发出 finished。"""

        try:
            if notify:
                send_run_notification(
                    self.settings,
                    outcome,
                    tasks,
                    self.log_message.emit,
                    self.config_errors,
                )
            _prune_outputs(self.settings, self.base_directory, self.log_message.emit)
        except Exception as exc:
            self.log_message.emit(f"{label}收尾处理失败: {exc}")
        finally:
            self.finished.emit(outcome)


class TaskWorker(_WorkerBase):
    progress = Signal(int, int, str)

    def __init__(
        self,
        task: TaskDefinition,
        adb: AdbClient,
        screenshot_directory: Path,
        screenshots_enabled: bool = True,
        settings: dict[str, Any] | None = None,
        base_directory: Path | None = None,
        config_errors: tuple[TaskFileError, ...] = (),
        debug: bool = False,
    ):
        super().__init__(settings, base_directory, config_errors)
        self.task = task
        self.screenshots_enabled = screenshots_enabled
        self.debug = bool(debug)
        ocr_client = build_ocr_client(
            self.settings,
            self.base_directory,
            log_callback=self.log_message.emit,
        )
        self.engine = _build_engine(
            adb,
            screenshot_directory,
            self.settings,
            self.base_directory,
            self.log_message.emit,
            self.progress.emit,
            self.screenshots_enabled,
            ocr_client,
        )

    @Slot()
    def run(self) -> None:
        prepared = False
        result: RunResult | None = None
        try:
            if self.debug:
                self.log_message.emit("调试模式：直接连接已运行的 MuMu 实例")
                connect_to_running_mumu(
                    self.engine.adb,
                    self.settings,
                    self.log_message.emit,
                )
            else:
                self._acquire_instance_lock()
                prepare_device(
                    self.engine.adb,
                    self.settings,
                    self.log_message.emit,
                    stop_event=self._stop_requested,
                )
            prepared = True
            for config_error in self.config_errors:
                self.log_message.emit(
                    f"{config_error.path.name}已损坏，跳过该任务：{config_error.reason}"
                )
            self.log_message.emit(f"开始任务: {self.task.name} ({self.task.id})")
            result = self._run_attempt()
            error = f", error={result.error}" if result.error else ""
            self.log_message.emit(
                f"任务结束: status={result.status.value}, "
                f"completed={result.completed_steps}/{result.total_steps}{error}"
            )
        except MuMuStopRequested:
            self.log_message.emit("设备准备已停止，不再启动任务")
            result = RunResult.stopped(self.task.id, len(self.task.actions))
        except Exception as exc:
            self.log_message.emit(f"设备准备失败: {exc}")
            result = RunResult.failed(
                self.task.id,
                len(self.task.actions),
                error=str(exc),
            )
        finally:
            if self.debug:
                self.log_message.emit("调试模式：跳过 App 清理与 MuMu 关闭")
            elif not self._lock_acquired:
                # 没拿到实例锁说明另一个进程正在使用该实例，
                # 此时关闭实例/程序会直接踩踏对方，必须跳过。
                self.log_message.emit("未持有实例锁，跳过 App 清理与 MuMu 关闭")
            elif prepared:
                _cleanup_apps_quietly(
                    self.engine.adb, self.settings, self.log_message.emit
                )
                _shutdown_all(self.settings, self.log_message.emit)
            else:
                # 后续的连接超时或设备校验失败时，MuMu 可能已经启动，
                # 因此关闭流程仍需执行。
                _shutdown_all(self.settings, self.log_message.emit)
            self._release_instance_lock()
        if result is None:
            result = RunResult.failed(
                self.task.id,
                len(self.task.actions),
                error="设备准备失败",
            )
        self._finish_with(result, [self.task], notify=not self.debug)

    def _run_attempt(self) -> RunResult:
        return _run_engine_attempt(self.engine, self.task, self.log_message.emit)

    @Slot()
    def stop(self) -> None:
        self._stop_requested.set()
        self.engine.request_stop()


class BatchTaskWorker(_WorkerBase):
    """顺序执行配置的任务，并通过清理实现任务间隔离。"""

    task_started = Signal(str, int, int)
    progress = Signal(str, int, int, str)
    task_finished = Signal(object)

    def __init__(
        self,
        tasks: list[TaskDefinition] | tuple[TaskDefinition, ...],
        adb: AdbClient,
        screenshot_directory: Path,
        screenshots_enabled: bool = True,
        settings: dict[str, Any] | None = None,
        base_directory: Path | None = None,
        config_errors: tuple[TaskFileError, ...] = (),
    ):
        super().__init__(settings, base_directory, config_errors)
        self.tasks = tuple(tasks)
        self.adb = adb
        self.screenshot_directory = screenshot_directory
        self.screenshots_enabled = screenshots_enabled
        self._current_engine: AutomationEngine | None = None
        # OCR 会话初始化的代价是数秒级图优化；整批任务共享同一个 client，
        # 让 ONNX 推理会话只建立一次。
        self._ocr_client: OnnxOcrClient | None = None

    def _make_engine(self, task_id: str) -> AutomationEngine:
        if self._ocr_client is None:
            self._ocr_client = build_ocr_client(
                self.settings,
                self.base_directory,
                log_callback=self.log_message.emit,
            )

        def report_progress(index: int, total: int, description: str) -> None:
            self.progress.emit(task_id, index, total, description)

        return _build_engine(
            self.adb,
            self.screenshot_directory,
            self.settings,
            self.base_directory,
            self.log_message.emit,
            report_progress,
            self.screenshots_enabled,
            self._ocr_client,
        )

    @Slot()
    def run(self) -> None:
        results: list[RunResult] = []
        setup_error: str | None = None
        stop_during_setup = False
        try:
            self._acquire_instance_lock()
            prepare_device(
                self.adb,
                self.settings,
                self.log_message.emit,
                stop_event=self._stop_requested,
            )
            for config_error in self.config_errors:
                self.log_message.emit(
                    f"{config_error.path.name}已损坏，跳过该任务：{config_error.reason}"
                )
            for index, task in enumerate(self.tasks, start=1):
                if self._stop_requested.is_set():
                    break
                execution_count = task_execution_count(self.settings, task.id)
                if execution_count <= 0:
                    continue
                # 任务之间补一次设备体检：外部程序关闭/强杀模拟器后，
                # 后续任务在这里恢复设备，而不是整批卡在「准备连接设备」。
                # 体检放在 task_started 之前，保证它引发的停止不会留下
                # 只发 task_started 不发 task_finished 的破窗。
                ensure_device_ready(
                    self.adb,
                    self.settings,
                    self.log_message.emit,
                    stop_event=self._stop_requested,
                )
                if self._stop_requested.is_set():
                    break
                self.task_started.emit(task.id, index, len(self.tasks))
                self.log_message.emit(
                    f"开始任务 [{index}/{len(self.tasks)}]: {task.name}"
                )
                try:

                    def _attempt(task: TaskDefinition = task) -> RunResult:
                        return self._run_attempt(task)

                    result = run_task_executions(
                        task,
                        _attempt,
                        execution_count,
                        self.log_message.emit,
                        cleanup_callback=lambda: _cleanup_apps_quietly(
                            self.adb,
                            self.settings,
                            self.log_message.emit,
                        ),
                        reconnect_callback=lambda: reconnect_device(
                            self.adb,
                            self.log_message.emit,
                        ),
                        stop_event=self._stop_requested,
                        fatal_error_predicate=_fatal_device_error,
                    )
                except Exception as exc:
                    self.log_message.emit(f"任务执行异常: {exc}")
                    result = RunResult.failed(
                        task.id,
                        len(task.actions),
                        failed_step="执行任务",
                        error=str(exc),
                    )
                _cleanup_apps_quietly(
                    self.adb, self.settings, self.log_message.emit
                )

                results.append(result)
                self.task_finished.emit(result)
                if result.status == RunStatus.STOPPED or self._stop_requested.is_set():
                    break
        except MuMuStopRequested:
            stop_during_setup = True
            self.log_message.emit("设备准备已停止，不再启动任务")
        except Exception as exc:
            setup_error = str(exc)
            self.log_message.emit(f"批量任务准备失败: {exc}")
        finally:
            if not self._lock_acquired:
                # 未持有实例锁：另一个进程正在使用该实例，
                # 关闭它会把对方正在跑的任务一起搞垮。
                self.log_message.emit("未持有实例锁，跳过 MuMu 关闭")
            else:
                _shutdown_all(self.settings, self.log_message.emit)
            self._release_instance_lock()

        # 准备阶段失败/停止且一个任务都没跑：为第一个任务补发结果，
        # 保证 task_started/task_finished/finished 的次序与正常流程一致。
        if not results and self.tasks and (stop_during_setup or setup_error):
            task = self.tasks[0]
            status = RunStatus.STOPPED if stop_during_setup else RunStatus.FAILED
            self._emit_prepare_failure(task, status, setup_error, results)

        stopped = (
            self._stop_requested.is_set()
            or stop_during_setup
            or any(result.status == RunStatus.STOPPED for result in results)
        )
        failed_task = next(
            (result.task_id for result in results if result.status == RunStatus.FAILED),
            None,
        )
        status = (
            RunStatus.STOPPED
            if stopped
            else RunStatus.FAILED
            if failed_task or self.config_errors
            else RunStatus.SUCCESS
        )
        summary = BatchRunResult(
            status=status,
            results=tuple(results),
            total_tasks=len(self.tasks),
            completed_tasks=len(results),
            failed_task=failed_task,
            error=setup_error,
        )
        self._finish_with(summary, self.tasks, label="批量任务")

    def _emit_prepare_failure(
        self,
        task: TaskDefinition,
        status: RunStatus,
        error: str | None,
        results: list[RunResult],
    ) -> None:
        """为 ``task`` 构造并发出准备阶段失败/停止的结果。

        结果会追加到 ``results``，且 ``task_started`` 先于
        ``task_finished`` 发出，与原先内联流程的次序一致。
        """

        if status == RunStatus.STOPPED:
            result = RunResult.stopped(task.id, len(task.actions))
        else:
            result = RunResult.failed(task.id, len(task.actions), error=error)
        results.append(result)
        self.task_started.emit(task.id, 1, len(self.tasks))
        self.task_finished.emit(result)

    def _run_attempt(self, task: TaskDefinition) -> RunResult:
        try:
            engine = self._make_engine(task.id)
            self._current_engine = engine
        except Exception as exc:
            self.log_message.emit(f"任务异常: {exc}")
            return RunResult.failed(
                task.id,
                len(task.actions),
                failed_step="执行任务",
                error=str(exc),
            )
        try:
            # 引擎构建期间发出的停止请求可能还没有可通知的引擎。
            if self._stop_requested.is_set():
                return RunResult.stopped(task.id, len(task.actions))
            return _run_engine_attempt(engine, task, self.log_message.emit)
        finally:
            self._current_engine = None

    @Slot()
    def stop(self) -> None:
        self._stop_requested.set()
        engine = self._current_engine
        if engine is not None:
            engine.request_stop()
