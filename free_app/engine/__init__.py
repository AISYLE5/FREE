from __future__ import annotations

import json
import time
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Any
from xml.etree.ElementTree import ParseError

from free_app.core.action_schema import (
    ATOMIC_TYPE_SET,
    COMPOUND_TYPE,
    RETRYABLE_TYPES,
    describe_action,
    effective_parameters,
)
from free_app.core.constants import SCREEN_DENSITY, SCREEN_HEIGHT, SCREEN_WIDTH
from free_app.core.helpers import (
    LogCallback,
    OcrBoxCallback,
    OcrCallback,
    ProgressCallback,
    clamp_coord,
)
from free_app.core.models import Action, RunResult, RunStatus, TaskDefinition
from free_app.device.adb import AdbClient, AdbError
from free_app.device.ocr.engine import OcrInitializationError
from free_app.device.ui_tree import UiSnapshot, text_matches


class StopRequested(RuntimeError):
    pass


class ActionError(RuntimeError):
    pass


class AutomationEngine:
    """按任务定义驱动 ADB/OCR 执行动作。

    信任边界：所有动作参数在进入引擎前都已经被 ``action_schema.validate_action_params``
    校验（任务加载、试运行、编辑器保存均走这条路径），执行期由 :meth:`_execute`
    统一套用 ``effective_parameters`` 填充默认值；处理器直接读取参数，不再做
    类型宽容或第二套默认值。
    """

    def __init__(
        self,
        adb: AdbClient,
        screenshot_directory: Path,
        log_callback: LogCallback | None = None,
        sleep_function: Callable[[float], None] | None = None,
        ocr_client: OcrCallback | None = None,
        ocr_boxes_client: OcrBoxCallback | None = None,
        screenshots_enabled: bool = True,
        progress_callback: ProgressCallback | None = None,
        log_foreground_package: bool = False,
    ):
        self.adb = adb
        self.screenshot_directory = Path(screenshot_directory)
        self.log_callback = log_callback or (lambda _message: None)
        self.sleep_function = sleep_function
        self.ocr_client = ocr_client
        self.ocr_boxes_client = ocr_boxes_client
        self.screenshots_enabled = bool(screenshots_enabled)
        self.progress_callback = progress_callback
        # 记录前台包名每步要额外跑 2-4 次 dumpsys 子进程，默认关闭。
        self.log_foreground_package = bool(log_foreground_package)
        self._run_stamp = ""
        self._stop_event = Event()
        self._current_task: TaskDefinition | None = None
        self._key_screenshots: list[Path] = []
        self._context: dict[str, Any] = {}

    def request_stop(self) -> None:
        self._stop_event.set()
        self._log("已请求停止，当前 ADB 动作完成后将停止。")

    def run(self, task: TaskDefinition) -> RunResult:
        self._current_task = task
        self._key_screenshots = []
        self._context.clear()
        self._run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        total = len(task.actions)
        completed = 0
        current_action = "准备连接设备"
        run_started = time.monotonic()
        try:
            self._log_separator("任务开始")
            self._log_header(f"task={task.id}")
            self._check_stop()
            device = self.adb.select_device(self.adb.serial)
            self._check_stop()
            self._log(f"已连接 MuMu: {device.serial}")
            self._log_screen_info()
            self._log(
                f"任务开始: id={task.id}, name={task.name}, package={task.package}, "
                f"actions={total}"
            )
            for index, action in enumerate(task.actions, start=1):
                self._check_stop()
                current_action = describe_action(action.type, action.parameters)
                started = time.monotonic()
                if self.progress_callback:
                    self.progress_callback(index, total, current_action)
                self._log_header(
                    f"task={task.id}", f"step={index}/{total}", f"action={action.type}"
                )
                self._log(f"[{index}/{total}] 开始: {current_action}")
                display_params = effective_parameters(action.type, action.parameters)
                if action.type in {"stop", "launch"} and task.package:
                    display_params.setdefault("package", task.package)
                self._log(f"动作参数: {self._format_parameters(display_params)}")
                if self.log_foreground_package:
                    self._log_current_package("动作前台")
                self._run_with_retries(action)
                completed = index
                elapsed = time.monotonic() - started
                self._log(
                    f"[{index}/{total}] 完成: {current_action}，耗时 {elapsed:.2f}s"
                )
                if self.log_foreground_package:
                    self._log_current_package("动作完成前台")
            self._check_stop()
            self._log(f"任务完成: {task.name}")
            total_elapsed = time.monotonic() - run_started
            self._log(
                f"任务统计: id={task.id}, status=success, completed={completed}/{total}, "
                f"elapsed={total_elapsed:.2f}s"
            )
            self._log_separator("任务完成")
            return RunResult(
                task.id,
                RunStatus.SUCCESS,
                completed,
                total,
                key_screenshots=tuple(self._key_screenshots),
            )
        except StopRequested:
            total_elapsed = time.monotonic() - run_started
            self._log(
                f"任务已停止: completed={completed}/{total}, current={current_action}, "
                f"elapsed={total_elapsed:.2f}s"
            )
            self._log_separator("任务已停止")
            return RunResult(
                task.id,
                RunStatus.STOPPED,
                completed,
                total,
                failed_step=current_action,
                key_screenshots=tuple(self._key_screenshots),
            )
        except Exception as exc:
            screenshot = self._save_failure_screenshot(task.id, completed + 1)
            message = str(exc)
            total_elapsed = time.monotonic() - run_started
            self._log(
                f"任务失败: task={task.id}, completed={completed}/{total}, "
                f"step={current_action}, elapsed={total_elapsed:.2f}s, "
                f"exception={type(exc).__name__}, error={message}"
            )
            trace = (
                traceback.format_exc().strip().replace("\r", "").replace("\n", "\\n")
            )
            self._log(f"异常追踪: {trace}")
            if screenshot:
                self._log(f"失败截图: {screenshot}")
            self._log_separator("任务失败")
            return RunResult(
                task.id,
                RunStatus.FAILED,
                completed,
                total,
                failed_step=current_action,
                screenshot=screenshot,
                error=message,
                key_screenshots=tuple(self._key_screenshots),
            )
        finally:
            self._current_task = None

    def _run_with_retries(self, action: Action) -> None:
        # 截图自行处理失败和重试，外层只分派一次。
        retries = 0
        if action.type in RETRYABLE_TYPES and action.type != "capture_screenshot":
            retries = int(effective_parameters(action.type, action.parameters)["retries"])
        last_error: Exception | None = None
        total_attempts = retries + 1
        for attempt in range(total_attempts):
            self._check_stop()
            attempt_number = attempt + 1
            started = time.monotonic()
            self._log(f"动作尝试 {attempt_number}/{total_attempts}: {action.type}")
            try:
                self._execute(action)
                self._check_stop()
                self._log(
                    f"动作尝试成功: attempt={attempt_number}/{total_attempts}, "
                    f"elapsed={time.monotonic() - started:.2f}s"
                )
                return
            except StopRequested:
                raise
            except Exception as exc:
                self._check_stop()
                last_error = exc
                elapsed = time.monotonic() - started
                self._log(
                    f"动作尝试失败: attempt={attempt_number}/{total_attempts}, "
                    f"elapsed={elapsed:.2f}s, exception={type(exc).__name__}, error={exc}"
                )
                if attempt < retries:
                    self._log(f"动作失败，将重试 ({attempt_number}/{retries}): {exc}")
                    self._repair_connection(exc)
                else:
                    self._log(f"动作最终失败: {exc}")
        if last_error is None:
            raise ActionError("动作失败")
        raise ActionError(str(last_error)) from last_error

    def _repair_connection(self, exc: Exception) -> None:
        """重试前的通道修复：ADB 掉线就先重连，再等 1 秒让设备缓过来。

        动作级重试与 launch 的启动尝试共用这一套，否则两处各自维护一份
        「重连 + 等待」，迟早会有一处漏掉重连。
        """

        if isinstance(exc, AdbError):
            self._reconnect_adb()
        self._sleep(1.0)

    def _reconnect_adb(self) -> None:
        """重连 ADB 通道；不阻塞，供需要自行安排重试节奏的调用方使用。"""

        self._check_stop()
        try:
            if self.adb.reconnect():
                self._log("ADB 设备已重新连接")
            else:
                self._log("ADB 设备重连失败，继续按原计划重试")
        except Exception as reconnect_exc:
            self._log(f"ADB 设备重连异常: {reconnect_exc}")

    def _execute(self, action: Action) -> None:
        handler = _ACTION_HANDLERS.get(action.type)
        if handler is None:
            raise ActionError(f"不支持的动作类型: {action.type}")
        # 参数默认值的唯一来源是 action_schema 的 ParamSpec；引擎在此统一
        # 填充，处理器只读取已解析的参数，不再各自维护第二套默认值。
        handler(self, effective_parameters(action.type, action.parameters))

    def _execute_stop(self, params: dict[str, Any]) -> None:
        # 只发一条 force-stop；失败由外层的「重试次数」重连重发。
        package = self._task_package()
        wait_seconds = float(params["wait_seconds"])
        self._log(f"ADB force-stop: package={package}, 等待 {wait_seconds:.1f}s")
        self.adb.force_stop(package)
        # 杀进程是异步的：不等一下就抓 UI 树，会读到上一个 App 的残留界面。
        self._sleep(wait_seconds)

    def _execute_launch(self, params: dict[str, Any]) -> None:
        # 只发一条 monkey 启动；命令失败由外层的「重试次数」重连重发。
        # 发成功但前台还没就绪不算失败——App 冷启动本来就要时间，后续动作
        # 要么有自己的等待，要么在点击里按超时轮询，不需要在这里反复拉起。
        package = self._task_package()
        wait_seconds = float(params["wait_seconds"])
        self._log(f"ADB launch: package={package}, 等待 {wait_seconds:.1f}s")
        self.adb.launch(package)
        self._sleep(wait_seconds)
        try:
            current = self.adb.current_package() or ""
        except Exception as exc:
            # 前台探测失败视为启动完成（部分 ADB 环境不支持探测）。
            self._log(f"启动后前台读取失败: {exc}")
            return
        if current != package:
            self._log(
                f"警告: 启动后前台为 {current or '未知'}，继续后续动作"
            )

    def _execute_wait(self, params: dict[str, Any]) -> None:
        seconds = float(params["seconds"])
        self._log(f"等待页面稳定: {seconds:.1f}s")
        self._sleep(seconds)

    def _execute_back(self, params: dict[str, Any]) -> None:
        self._check_stop()
        self.adb.press_back()
        self._log("ADB press-back")

    def _execute_swipe(self, params: dict[str, Any]) -> None:
        x1, y1 = int(params["x1"]), int(params["y1"])
        x2, y2 = int(params["x2"]), int(params["y2"])
        duration_ms = int(params["duration_ms"])
        if duration_ms < 0:
            raise ActionError("swipe duration_ms must be non-negative")
        self._log(f"ADB swipe: ({x1},{y1}) -> ({x2},{y2}), duration={duration_ms}ms")
        self._check_stop()
        self.adb.swipe(x1, y1, x2, y2, duration_ms)

    def _execute_swipe_until(self, params: dict[str, Any]) -> None:
        # 与 branch 一样：结果变量只是检测的内部落点，用户不需要起名。
        probe = dict(params)
        probe["result_var"] = _SWIPE_UNTIL_RESULT_VAR
        max_iterations = max(1, int(params["max_iterations"]))
        if self._swipe_until_detected(probe):
            self._log("滑动直到: 初始已满足，无需滑动")
            return
        for index in range(1, max_iterations + 1):
            self._check_stop()
            self._log(f"滑动直到 第 {index}/{max_iterations} 次")
            self._execute_swipe(params)
            if self._swipe_until_detected(probe):
                self._log("滑动直到: 已检测到目标，结束")
                return
        raise ActionError(
            f"滑动直到超过最大次数 {max_iterations}: 仍未检测到目标文本"
        )

    def _swipe_until_detected(self, probe: dict[str, Any]) -> bool:
        # swipe_until 与 detect 的定位/轮询参数同名，已解析的参数可直接传给 _detect。
        self._detect(probe)
        return bool(self._context.get(f"{_SWIPE_UNTIL_RESULT_VAR}_found"))

    def _execute_capture_screenshot(self, params: dict[str, Any]) -> None:
        label = "screenshot"
        if not self.screenshots_enabled:
            self._log(f"截图动作跳过: {label}（截图已禁用）")
            return
        task_id = self._current_task.id if self._current_task is not None else "unknown"
        # 重试在处理器内部完成，而不是交给外层的动作级重试：截图吞掉失败、
        # 从不抛错，外层重试根本没有机会触发。耗尽后也只记日志——截图是
        # 留证据用的，不该因为没截到就让整个任务失败。
        retries = max(0, int(params.get("retries", 0)))
        total_attempts = retries + 1
        for attempt in range(1, total_attempts + 1):
            self._check_stop()
            if self._capture_key_screenshot(task_id, label):
                return
            if attempt < total_attempts:
                self._log(f"截图失败，将重试 ({attempt}/{retries})")
                # 截屏失败多半是通道抖了一下；重连后立刻重发，不必额外等待。
                self._reconnect_adb()
        self._log(f"截图最终失败，继续后续动作（已尝试 {total_attempts} 次）")

    def _detect(self, params: dict[str, Any]) -> None:
        """检测 OCR/UI 状态，把命中的文本、数量与坐标写入运行上下文。"""

        locate = str(params["locate"])
        target = str(params.get("target", "text"))
        result_var = self._required_string(params, "result_var")
        coord_key = f"{result_var}_coord"
        count_key = f"{result_var}_count"
        timeout = max(0.0, float(params["timeout_seconds"]))
        interval = max(0.1, float(params["interval_seconds"]))
        match_mode = str(params.get("match_mode", "exact"))
        targets: list[str] = list(params.get("texts", []))
        if locate == "ui" and target == "resource_id":
            resource_id = self._required_string(params, "resource_id")
        else:
            resource_id = ""

        def probe() -> bool:
            matched, coord, count = self._locate_target(
                locate, target, resource_id, targets, match_mode
            )
            if matched is None:
                return False
            self._write_detect_result(result_var, matched, True, coord, count)
            self._log(
                f"detect 命中: locate={locate}, target={target}, "
                f"result={matched}, result_var={result_var}, "
                f"coord={coord_key}, count={count_key}"
            )
            return True

        if self._poll_until(timeout, interval, probe, "detect"):
            return

        # 超时一律按"没有这个状态"处理：分支只是众多界面状态之一，
        # 没命中往往是正常情况，不该让整个任务失败。
        self._write_detect_result(result_var, "", False, None, 0)
        self._log(
            f"detect 超时，写入 none: result_var={result_var}, count={count_key}"
        )

    def _locate_target(
        self,
        locate: str,
        target: str,
        resource_id: str,
        targets: list[str],
        match_mode: str,
    ) -> tuple[str | None, tuple[int, int] | None, int]:
        """单次定位尝试：返回 (首个命中的目标, 坐标, 匹配数)。"""

        if locate == "ocr":
            recognized_boxes = self._ocr_boxes()
            recognized = [text for text, _points in recognized_boxes]
            self._log(f"detect OCR 候选: {recognized}")
            matched, count = self._match_texts_in_order(recognized, targets, match_mode)
            if matched is None:
                return None, None, count
            return (
                matched,
                self._ocr_box_center(recognized_boxes, matched, match_mode),
                count,
            )
        snapshot = self._snapshot()
        if target == "resource_id":
            node = snapshot.find_resource_id(resource_id)
            count = snapshot.count_resource_matches(resource_id)
            if node:
                return (
                    resource_id,
                    node.bounds.center if node.bounds else None,
                    count,
                )
            return None, None, count
        for value in targets:
            node = snapshot.find_text(value, match_mode=match_mode)
            if node:
                return (
                    value,
                    node.bounds.center if node.bounds else None,
                    snapshot.count_text_matches(targets, match_mode=match_mode),
                )
        return None, None, snapshot.count_text_matches(targets, match_mode=match_mode)

    def _branch(self, params: dict[str, Any]) -> None:
        """一次检测后按命中的文本分派到对应分支。

        这是「检测 + 多个 if」的合并形态：同一批文本只扫描一次，
        命中哪条就跑哪个分支，不必为每种状态各写一个检测。

        语义只有一条：**未命中即静默跳过**。分支是界面的众多状态之一，
        没有命中是正常情况，不该让整个任务失败；也因此不提供「否则」分支
        ——要表达「没领取就点一下」，把该状态本身列进 texts 即可。
        """

        # 结果变量是 branch 的内部实现细节：用户只关心「命中哪条文本」，
        # 不该为了写一个分支去起一个变量名。
        probe = dict(params)
        probe["result_var"] = _BRANCH_RESULT_VAR
        self._detect(probe)
        matched = self._context.get(_BRANCH_RESULT_VAR)
        # 命中与否只看检测写入的 found 标志，而不是比较文本：超时路径会写入
        # 空字符串，若用字符串比较，一条 equals 为空的 case 就会被当成
        # 「否则」分支意外命中（校验层虽已禁止，这里也不该留下这种可能）。
        if not self._context.get(f"{_BRANCH_RESULT_VAR}_found"):
            self._log("branch 未命中任何文本，跳过")
            return
        cases = params.get("cases") or []
        for case in cases:
            if not isinstance(case, dict):
                continue
            if self._comparable(case.get("equals")) != self._comparable(matched):
                continue
            branch = case.get("then")
            if not branch:
                self._log(f"branch 命中 {matched!r}，该分支未配置动作，跳过")
                return
            self._log(f"branch 命中 {matched!r}，执行对应分支")
            self._run_nested_steps(branch, f"branch[{matched}]")
            return
        self._log(f"branch 未命中任何分支: result={matched!r}")

    def _tap(self, label: str, point: tuple[int, int]) -> None:
        # UI 抓取和 OCR 推理期间都可能收到停止请求。
        self._check_stop()
        self._log(f"{label} {point}")
        self.adb.tap(*point)

    def _click(self, params: dict[str, Any]) -> None:
        locate = str(params["locate"])
        if locate == "coordinate":
            # coordinate 点击无轮询语义，规格里也不含 timeout/interval 参数。
            self._tap("ADB tap:", self._clamp(int(params["x"]), int(params["y"])))
            return
        target = str(params.get("target", "text"))
        timeout = max(0.0, float(params["timeout_seconds"]))
        interval = max(0.1, float(params["interval_seconds"]))
        match_mode = str(params.get("match_mode", "exact"))
        skip_values: list[str] = list(params.get("skip_if_texts") or [])
        if locate != "ocr" and target == "resource_id":
            values = [self._required_string(params, "resource_id")]
        else:
            values = list(params.get("texts", []))

        def probe() -> bool:
            if locate == "ocr":
                boxes = self._ocr_boxes()
                recognized = [text for text, _points in boxes]
                if self._skip_requested(recognized, skip_values, match_mode):
                    return True
                for value in values:
                    point = self._ocr_box_center(boxes, value, match_mode)
                    if point is not None:
                        self._tap(f"OCR 点击文本: {value}", point)
                        return True
                return False
            snapshot = self._snapshot()
            if skip_values and snapshot.find_any(skip_values, match_mode=match_mode):
                self._log(f"UI 点击前检测到跳过状态: {skip_values}")
                return True
            for label in values:
                node = (
                    snapshot.find_resource_id(label)
                    if target == "resource_id"
                    else snapshot.find_text(label, match_mode=match_mode)
                )
                if node is None:
                    continue
                if not node.enabled:
                    raise ActionError(f"目标控件已禁用: {label}")
                if not node.bounds:
                    raise ActionError(f"目标控件没有可点击区域: {label}")
                self._tap(f"UI 点击: {label}", node.bounds.center)
                return True
            return False

        if not self._poll_until(timeout, interval, probe, "click"):
            source = "OCR" if locate == "ocr" else "UI"
            raise ActionError(f"{source} 未找到可点击目标: {params}")

    def _skip_requested(
        self, recognized: list[str], skip_values: list[str], match_mode: str
    ) -> bool:
        """OCR 文本中是否出现任一跳过标记；命中时记录日志。"""

        if not skip_values:
            return False
        if any(
            text_matches(text, skip_text, match_mode)
            for skip_text in skip_values
            for text in recognized
        ):
            self._log(f"点击前检测到跳过状态: {skip_values}")
            return True
        return False

    def _poll_until(
        self,
        timeout: float,
        interval: float,
        probe: Callable[[], bool],
        label: str,
    ) -> bool:
        """按 ``interval`` 轮询 ``probe`` 直到命中或超时。

        即使超时设为 0 也立即检测一次。检测本身耗时计入预算，
        达到截止时间后不再额外休眠或发起下一次检测。
        """

        deadline = time.monotonic() + max(0.0, timeout)
        last_error = ""
        while True:
            self._check_stop()
            try:
                if probe():
                    return True
            except (StopRequested, OcrInitializationError):
                raise
            except Exception as exc:
                if str(exc) != last_error:
                    self._log(f"{label} 检测失败，继续重试: {exc}")
                    last_error = str(exc)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self._sleep(min(interval, remaining))
            if time.monotonic() >= deadline:
                return False

    def _run_nested_steps(self, steps: Any, label: str) -> None:
        if not isinstance(steps, list):
            raise ActionError(f"{label} 必须是动作列表")
        for index, step in enumerate(steps, start=1):
            self._check_stop()
            if not isinstance(step, dict):
                raise ActionError(f"{label}[{index}] 必须是动作对象")
            try:
                nested = Action.from_dict(step)
            except ValueError as exc:
                raise ActionError(f"{label}[{index}] 动作无效: {exc}") from exc
            if nested.type == COMPOUND_TYPE:
                raise ActionError(f"{label} 内不支持复合动作: {nested.type}")
            self._log(
                f"{label} 子步骤 {index}/{len(steps)}: "
                f"{describe_action(nested.type, nested.parameters)}"
            )
            self._run_with_retries(nested)

    @staticmethod
    def _comparable(value: Any) -> str:
        """归一化上下文或 ``equals`` 的取值，使 bool/int/float/str 能合理比较。

        ``True``/``False`` 转成 "true"/"false"，整数值保持普通形式，其余值
        转为去首尾空白的字符串，因此 ``equals: "true"`` 与 ``equals: true``
        行为一致，``equals: "3"`` 也能匹配上下文里的整数 3。
        """

        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            return str(value)
        return str(value).strip()

    @staticmethod
    def _clamp(x: int, y: int) -> tuple[int, int]:
        return clamp_coord(x, y, SCREEN_WIDTH, SCREEN_HEIGHT)

    @staticmethod
    def _match_texts_in_order(
        recognized: list[str], targets: list[str], match_mode: str
    ) -> tuple[str | None, int]:
        """返回 (首个命中任一识别文本的目标, 匹配数)。

        ``count`` 是命中任一目标的识别文本条数；每条识别文本至多计一次。
        """

        matched_index = len(targets)
        count = 0
        for text in recognized:
            hit = False
            for index, value in enumerate(targets):
                if text_matches(text, value, match_mode):
                    matched_index = min(matched_index, index)
                    hit = True
            if hit:
                count += 1
        matched = targets[matched_index] if matched_index < len(targets) else None
        return matched, count

    def _write_detect_result(
        self,
        result_var: str,
        matched: str | None,
        found: bool,
        coord: tuple[int, int] | None,
        count: int,
    ) -> None:
        """把一次 detect 的结果写入运行上下文。"""

        self._context[result_var] = matched
        self._context[f"{result_var}_found"] = found
        self._context[f"{result_var}_coord"] = coord
        self._context[f"{result_var}_count"] = count

    def _ocr_boxes(self) -> list[tuple[str, list[tuple[int, int]]]]:
        """OCR 识别文本及检测框；纯文本客户端返回空检测框。

        外部 OCR 库的输出不属于本项目校验范围，这里保留唯一的归一化边界。
        """

        if self.ocr_boxes_client is None and self.ocr_client is None:
            raise ActionError("未配置 OCR 客户端")
        image = self.adb.screenshot()
        self._check_stop()
        if self.ocr_boxes_client is None:
            assert self.ocr_client is not None
            return [(text, []) for text in self.ocr_client(image)]
        raw = self.ocr_boxes_client(image)
        boxes: list[tuple[str, list[tuple[int, int]]]] = []
        for item in raw:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            text, points = item
            text = str(text).strip()
            if not text:
                continue
            normalized: list[tuple[int, int]] = []
            if isinstance(points, (list, tuple)):
                for point in points:
                    if not isinstance(point, (list, tuple)) or len(point) < 2:
                        continue
                    try:
                        x = round(float(point[0]))
                        y = round(float(point[1]))
                    except (TypeError, ValueError):
                        continue
                    x, y = self._clamp(x, y)
                    normalized.append((x, y))
            boxes.append((text, normalized))
        return boxes

    def _ocr_box_center(
        self,
        boxes: list[tuple[str, list[tuple[int, int]]]],
        target: str,
        match_mode: str,
    ) -> tuple[int, int] | None:
        """返回文本与 target 匹配的检测框中心点。"""

        for text, points in boxes:
            if not text_matches(text, target, match_mode) or len(points) < 3:
                continue
            center_x = sum(point[0] for point in points) / len(points)
            center_y = sum(point[1] for point in points) / len(points)
            x, y = self._clamp(round(center_x), round(center_y))
            return (x, y)
        return None

    def _snapshot(self) -> UiSnapshot:
        started = time.monotonic()
        try:
            snapshot = UiSnapshot.from_xml(self.adb.dump_ui())
        except (AdbError, ParseError, ValueError) as exc:
            elapsed = time.monotonic() - started
            self._log(
                f"UI hierarchy 识别失败: exception={type(exc).__name__}: {exc}，"
                f"耗时 {elapsed:.2f}s"
            )
            raise ActionError(f"读取当前页面失败: {exc}") from exc
        elapsed = time.monotonic() - started
        recognized_nodes = tuple(
            node
            for node in snapshot.nodes
            if node.class_name
            or node.bounds
            or node.resource_id
            or node.text
            or node.content_description
        )
        visible = sum(1 for node in recognized_nodes if node.visible)
        clickable = sum(
            1 for node in recognized_nodes if node.visible and node.clickable
        )
        text_nodes = sum(
            1
            for node in recognized_nodes
            if node.visible and (node.text or node.content_description)
        )
        resource_nodes = sum(
            1 for node in recognized_nodes if node.visible and node.resource_id
        )
        self._log(
            "UI hierarchy 识别成功: "
            f"nodes={len(recognized_nodes)}, visible={visible}, clickable={clickable}, "
            f"text={text_nodes}, resource_id={resource_nodes}，耗时 {elapsed:.2f}s"
        )
        return snapshot

    @staticmethod
    def _required_string(params: dict[str, Any], key: str) -> str:
        value = params.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ActionError(f"动作缺少参数: {key}")
        return value.strip()

    def _task_package(self) -> str:
        """退出/启动的目标应用：唯一来源是任务顶层 package。"""

        if self._current_task is None:
            raise ActionError("动作需要任务包名，但当前没有正在运行的任务")
        return self._current_task.package

    def _check_stop(self) -> None:
        if self._stop_event.is_set():
            raise StopRequested()

    def _sleep(self, seconds: float) -> None:
        self._check_stop()
        if seconds <= 0:
            return
        if self.sleep_function is None:
            self._stop_event.wait(seconds)
        else:
            self.sleep_function(seconds)
        self._check_stop()

    def _log_screen_info(self) -> None:
        info = self.adb.screen_info()
        self._log(f"设备规格: {info.width}x{info.height}, density={info.density}dpi")
        if (info.width, info.height, info.density) != (
            SCREEN_WIDTH,
            SCREEN_HEIGHT,
            SCREEN_DENSITY,
        ):
            raise ActionError(
                "模拟器规格不符合固定要求: "
                f"当前={info.width}x{info.height}/{info.density}dpi, "
                f"要求={SCREEN_WIDTH}x{SCREEN_HEIGHT}/{SCREEN_DENSITY}dpi"
            )

    def _log_current_package(self, label: str) -> None:
        try:
            package = self.adb.current_package() or "未知"
        except Exception as exc:
            self._log(f"{label}: 读取失败: {exc}")
            return
        self._log(f"{label}: {package}")

    @staticmethod
    def _format_parameters(parameters: dict[str, Any]) -> str:
        return json.dumps(
            parameters, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

    def _ensure_screenshot_dir(self) -> None:
        self.screenshot_directory.mkdir(parents=True, exist_ok=True)

    def _write_screenshot(self, filename: str) -> Path:
        """截取当前屏幕并保存到截图目录。"""

        self._ensure_screenshot_dir()
        data = self.adb.screenshot()
        path = self.screenshot_directory / filename
        path.write_bytes(data)
        return path

    def _capture_key_screenshot(self, task_id: str, label: str) -> bool:
        """以 ``label`` 命名截取关键页面截图，并把成功与否返回给调用方。

        失败只记日志，不抛异常：这个函数同时服务于「截图」动作与任务失败的
        证据留存，两者都不该让截图问题升级成任务失败。
        """

        try:
            safe_label = (
                "".join(
                    character if character.isalnum() or character in "-_（）()" else "_"
                    for character in label
                ).strip("_")
                or "key"
            )
            path = self._write_screenshot(
                f"{task_id}_{safe_label}_{self._run_stamp}.png"
            )
            self._key_screenshots.append(path)
            self._log(f"关键页面截图: {path}")
            return True
        except Exception as exc:
            self._log(f"关键页面截图失败: {exc}")
            return False

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_callback(f"[{timestamp}] {message}")

    def _log_header(self, *parts: str) -> None:
        """输出一行的 task/step/action 日志头。"""

        self._log(" ".join(parts))

    def _log_separator(self, label: str) -> None:
        """输出带当前运行阶段标签的醒目分隔线。"""

        self._log(f"================ {label} ================")

    def _save_failure_screenshot(self, task_id: str, step: int) -> Path | None:
        if not self.screenshots_enabled:
            return None
        try:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            return self._write_screenshot(f"{task_id}_step_{step}_{stamp}.png")
        except Exception as exc:
            self._log(f"无法保存失败截图: {exc}")
            return None


# 原子动作类型到执行器的直接映射（方法引用，无反射）。ATOMIC_TYPES 声明
# 支持的类型集合；加载时强制校验两个集合完全一致，漏登记直接启动失败。
# branch / swipe_until 内部使用的上下文变量名；用户不需要（也不应该）为它起名字。
_BRANCH_RESULT_VAR = "_branch_match"
_SWIPE_UNTIL_RESULT_VAR = "_swipe_until_match"

_ACTION_HANDLERS: dict[str, Callable[[AutomationEngine, dict[str, Any]], None]] = {
    "stop": AutomationEngine._execute_stop,
    "launch": AutomationEngine._execute_launch,
    "wait": AutomationEngine._execute_wait,
    "back": AutomationEngine._execute_back,
    "swipe": AutomationEngine._execute_swipe,
    "swipe_until": AutomationEngine._execute_swipe_until,
    "click": AutomationEngine._click,
    "branch": AutomationEngine._branch,
    "capture_screenshot": AutomationEngine._execute_capture_screenshot,
}

_UNHANDLED_TYPES = sorted(ATOMIC_TYPE_SET - set(_ACTION_HANDLERS))
if _UNHANDLED_TYPES:
    raise RuntimeError(f"动作类型缺少处理器: {_UNHANDLED_TYPES}")
