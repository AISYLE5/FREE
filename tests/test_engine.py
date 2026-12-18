from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from free_app import engine as engine_module
from free_app.core.action_schema import effective_parameters
from free_app.core.constants import SCREEN_DENSITY, SCREEN_HEIGHT, SCREEN_WIDTH
from free_app.core.models import Action, RunStatus
from free_app.device.adb import AdbError, ScreenInfo
from free_app.device.ocr.engine import OcrInitializationError
from free_app.engine import ActionError, AutomationEngine, StopRequested

from tests.helpers import FakeAdb, make_task

OCR_XML = (
    "<hierarchy>"
    '<node text="每日签到" resource-id="com.demo:id/sign" class="android.widget.TextView" '
    'clickable="true" enabled="true" visible-to-user="true" bounds="[0,0][200,60]" />'
    "</hierarchy>"
)


def ocr_boxes(*texts: str):
    """构造一个把固定文本映射到固定检测框的 OCR 客户端。"""

    def client(_image: bytes) -> list[tuple[str, list[tuple[int, int]]]]:
        return [(text, [(0, 0), (100, 0), (100, 100), (0, 100)]) for text in texts]

    return client


class EngineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        # 引擎的等待与轮询都基于 time.monotonic()；用可控时钟推进，
        # 测试既不会真的睡几秒，也不会在 no-op sleep 上空转。
        self.clock = [0.0]
        patcher = patch(
            "free_app.engine.time.monotonic", side_effect=lambda: self.clock[0]
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def sleep(self, seconds: float) -> None:
        self.clock[0] += max(0.0, float(seconds))

    def make_engine(self, adb: FakeAdb | None = None, **kwargs) -> AutomationEngine:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.logs: list[str] = []
        kwargs.setdefault("log_callback", self.logs.append)
        kwargs.setdefault("sleep_function", self.sleep)
        return AutomationEngine(adb or FakeAdb(), Path(directory.name), **kwargs)

    def run_action(self, engine: AutomationEngine, action: Action) -> None:
        engine._execute(action)


class RunTests(EngineTestCase):
    def test_successful_run_reports_steps_and_connects(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        task = make_task(actions=[Action("back", {}), Action("wait", {"seconds": 0})])
        result = engine.run(task)
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertEqual((result.completed_steps, result.total_steps), (2, 2))
        self.assertEqual(adb.backs, 1)
        self.assertTrue(any("任务完成" in line for line in self.logs))

    def test_failure_saves_a_screenshot_and_reports_the_step(self) -> None:
        adb = FakeAdb()
        adb.dump_error = AdbError("boom")
        engine = self.make_engine(adb)
        task = make_task(actions=[Action("click", {"texts": ["签到"], "timeout_seconds": 0})])
        result = engine.run(task)
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(result.failed_step, "UI 点击文本: 签到")
        self.assertIsNotNone(result.screenshot)
        self.assertTrue(result.screenshot.exists())

    def test_screenshots_can_be_disabled_entirely(self) -> None:
        adb = FakeAdb()
        adb.dump_error = AdbError("boom")
        engine = self.make_engine(adb, screenshots_enabled=False)
        task = make_task(actions=[Action("capture_screenshot", {}), Action("click", {"texts": ["签到"], "timeout_seconds": 0})])
        result = engine.run(task)
        self.assertIsNone(result.screenshot)
        self.assertEqual(result.key_screenshots, ())
        self.assertTrue(any("截图已禁用" in line for line in self.logs))

    def test_stop_request_is_honoured_and_never_cleared(self) -> None:
        engine = self.make_engine()
        engine.request_stop()
        result = engine.run(make_task())
        self.assertEqual(result.status, RunStatus.STOPPED)
        self.assertEqual(result.completed_steps, 0)
        # 停止标志不会被后续运行清除：再次运行同样立即停止。
        self.assertEqual(engine.run(make_task()).status, RunStatus.STOPPED)

    def test_wrong_screen_specification_aborts_before_actions(self) -> None:
        adb = FakeAdb()
        adb.screen = ScreenInfo(720, 1280, 320)
        engine = self.make_engine(adb)
        result = engine.run(make_task())
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertIn("模拟器规格不符合固定要求", result.error or "")
        self.assertEqual(adb.backs, 0)
        self.assertEqual(
            (SCREEN_WIDTH, SCREEN_HEIGHT, SCREEN_DENSITY), (1080, 1920, 480)
        )

    def test_stop_during_recognition_prevents_a_pending_tap(self) -> None:
        for locate in ("ui", "ocr"):
            with self.subTest(locate=locate):
                adb = FakeAdb()
                engine = self.make_engine(adb)

                def recognize(image: bytes):
                    engine.request_stop()
                    return ocr_boxes("领取")(image)

                def dump() -> str:
                    engine.request_stop()
                    return adb.ui_xml

                engine.ocr_boxes_client = recognize
                action = Action("click", {"locate": locate, "texts": ["领取"]})
                with patch.object(adb, "dump_ui", side_effect=dump):
                    result = engine.run(make_task(actions=[action]))
                self.assertEqual(adb.taps, [])
                self.assertEqual(result.status, RunStatus.STOPPED)
                self.assertIsNone(result.screenshot)

    def test_stop_during_final_adb_command_never_reports_success(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(adb, "press_back", side_effect=engine.request_stop):
            result = engine.run(make_task())
        self.assertEqual(result.status, RunStatus.STOPPED)
        self.assertEqual(result.completed_steps, 0)

    def test_stop_during_failed_command_prevents_reconnection(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)

        def fail_after_stop() -> None:
            engine.request_stop()
            raise AdbError("offline")

        with patch.object(adb, "press_back", side_effect=fail_after_stop), patch.object(
            adb, "reconnect"
        ) as reconnect:
            result = engine.run(make_task(actions=[Action("back", {"retries": 1})]))
        self.assertEqual(result.status, RunStatus.STOPPED)
        reconnect.assert_not_called()


class DispatchTests(EngineTestCase):
    def test_basic_adb_actions_reach_the_device(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        self.run_action(engine, Action("back", {}))
        self.run_action(engine, Action("swipe", {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "duration_ms": 250}))
        self.run_action(engine, Action("click", {"locate": "coordinate", "x": 5, "y": 6}))
        self.run_action(engine, Action("wait", {"seconds": 0}))
        self.assertEqual(adb.backs, 1)
        self.assertEqual(adb.swipes, [(1, 2, 3, 4, 250)])
        self.assertEqual(adb.taps, [(5, 6)])

    def test_coordinates_are_clamped_to_the_screen(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        self.run_action(engine, Action("click", {"locate": "coordinate", "x": 99999, "y": -5}))
        self.assertEqual(adb.taps, [(SCREEN_WIDTH - 1, 0)])

    def test_unknown_and_invalid_actions_fail_explicitly(self) -> None:
        engine = self.make_engine()
        with self.assertRaisesRegex(ActionError, "不支持的动作类型"):
            self.run_action(engine, Action("nope", {}))
        with self.assertRaises(ActionError):
            self.run_action(engine, Action("swipe", {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "duration_ms": -1}))

    def test_engine_fills_schema_defaults_before_dispatch(self) -> None:
        engine = self.make_engine()
        captured: dict[str, object] = {}

        def fake_handler(_engine: AutomationEngine, params: dict) -> None:
            captured.update(params)

        # 分发表持有函数对象，替换必须打在表上。
        with patch.dict(engine_module._ACTION_HANDLERS, {"click": fake_handler}):
            engine._execute(Action("click", {"texts": ["签到"]}))
        self.assertEqual(captured, effective_parameters("click", {"texts": ["签到"]}))

    def test_lifecycle_actions_use_the_task_package(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        engine._current_task = make_task(package="demo.package")
        self.run_action(engine, Action("stop", {}))
        self.run_action(engine, Action("launch", {"wait_seconds": 0}))
        self.assertEqual(adb.stopped, ["demo.package"])
        self.assertEqual(adb.launched, ["demo.package"])

    def test_launch_does_not_repeat_when_the_foreground_lags(self) -> None:
        # 冷启动本来就慢；发成功就不再拉起，等加载交给后续动作。
        adb = FakeAdb()
        adb.launch_sets_foreground = False
        adb.foreground = "other.package"
        engine = self.make_engine(adb)
        engine._current_task = make_task(package="demo.package")
        self.run_action(engine, Action("launch", {"wait_seconds": 0}))
        self.assertEqual(adb.launched, ["demo.package"])
        self.assertTrue(any("继续后续动作" in line for line in self.logs))

    def test_stop_retries_after_an_adb_error(self) -> None:
        # 退出只发一条 force-stop；ADB 掉线时由外层 retries 重连重发。
        adb = FakeAdb()
        engine = self.make_engine(adb)
        engine._current_task = make_task(package="demo.package")
        calls: list[str] = []

        def flaky(package: str) -> None:
            calls.append(package)
            if len(calls) == 1:
                raise AdbError("device offline")

        with patch.object(adb, "force_stop", side_effect=flaky):
            engine._run_with_retries(Action("stop", {"retries": 2}))
        self.assertEqual(calls, ["demo.package", "demo.package"])

    def test_stop_waits_after_killing_the_process(self) -> None:
        # 杀进程是异步的；不等一下就直接抓 UI 树会读到上一个 App 的残留界面。
        adb = FakeAdb()
        engine = self.make_engine(adb)
        engine._current_task = make_task(package="demo.package")
        before = self.clock[0]
        self.run_action(engine, Action("stop", {"wait_seconds": 4}))
        self.assertAlmostEqual(self.clock[0] - before, 4.0)
        self.assertEqual(adb.stopped, ["demo.package"])

    def test_launch_retries_after_an_adb_error(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        engine._current_task = make_task(package="demo.package")
        calls: list[str] = []

        def flaky(package: str) -> None:
            calls.append(package)
            if len(calls) == 1:
                raise AdbError("device offline")

        with patch.object(adb, "launch", side_effect=flaky):
            engine._run_with_retries(Action("launch", {"wait_seconds": 0, "retries": 2}))
        self.assertEqual(calls, ["demo.package", "demo.package"])

    def test_foreground_probe_failure_does_not_block_launch(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        engine._current_task = make_task(package="demo.package")
        with patch.object(adb, "current_package", side_effect=AdbError("no dumpsys")):
            self.run_action(engine, Action("launch", {"wait_seconds": 0}))
        self.assertEqual(len(adb.launched), 1)
        self.assertTrue(any("启动后前台读取失败" in line for line in self.logs))


class RetryTests(EngineTestCase):
    def test_omitted_and_null_retries_follow_the_schema_but_zero_disables_them(self) -> None:
        for params, attempts in (({}, 3), ({"retries": None}, 3), ({"retries": 0}, 1)):
            with self.subTest(params=params):
                adb = FakeAdb()
                engine = self.make_engine(adb)
                with patch.object(
                    adb, "press_back", side_effect=[AdbError("down"), AdbError("down"), None]
                ) as back:
                    result = engine.run(make_task(actions=[Action("back", params)]))
                self.assertEqual(back.call_count, attempts)
                expected = RunStatus.SUCCESS if attempts == 3 else RunStatus.FAILED
                self.assertEqual(result.status, expected)

    def test_retries_stop_after_the_first_success(self) -> None:
        engine = self.make_engine()
        with patch.object(engine, "_execute") as execute:
            execute.side_effect = [ActionError("boom"), None]
            engine._run_with_retries(Action("back", {"retries": 2}))
        self.assertEqual(execute.call_count, 2)

    def test_exhausted_retries_raise_the_last_error(self) -> None:
        engine = self.make_engine()
        with patch.object(engine, "_execute", side_effect=ActionError("boom")):
            with self.assertRaisesRegex(ActionError, "boom"):
                engine._run_with_retries(Action("back", {"retries": 1}))

    def test_adb_errors_trigger_a_reconnect_between_attempts(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(adb, "reconnect") as reconnect, patch.object(
            engine, "_execute", side_effect=[AdbError("offline"), None]
        ):
            engine._run_with_retries(Action("back", {"retries": 1}))
        reconnect.assert_called_once()

    def test_stop_request_is_never_retried(self) -> None:
        engine = self.make_engine()
        with patch.object(engine, "_execute", side_effect=StopRequested()):
            with self.assertRaises(StopRequested):
                engine._run_with_retries(Action("back", {"retries": 3}))


class PollingTests(EngineTestCase):
    def test_ocr_initialization_failure_does_not_skip_a_branch_or_keep_polling(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb, screenshots_enabled=False)
        branch = Action(
            "branch",
            {
                "texts": ["领取"],
                "cases": [{"equals": "领取", "then": [{"type": "back"}]}],
            },
        )
        with patch.object(
            engine, "ocr_boxes_client", side_effect=OcrInitializationError("模型损坏")
        ) as recognize:
            result = engine.run(make_task(actions=[branch, Action("back")]))
        recognize.assert_called_once()
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(result.error, "模型损坏")
        self.assertEqual(adb.backs, 0)
        self.assertEqual(self.clock[0], 0)

    def test_zero_timeout_checks_once_without_waiting(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        self.run_action(engine, Action("click", {"texts": ["领取"], "timeout_seconds": 0}))
        self.assertEqual(adb.taps, [(60, 50)])
        self.assertEqual(adb.dumps, 1)
        self.assertEqual(self.clock[0], 0)

    def test_interval_is_capped_by_remaining_timeout(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        action = Action(
            "click",
            {"texts": ["不存在"], "timeout_seconds": 0.25, "interval_seconds": 10},
        )
        with self.assertRaises(ActionError):
            self.run_action(engine, action)
        self.assertEqual(adb.dumps, 1)
        self.assertAlmostEqual(self.clock[0], 0.25)

    def test_slow_probe_does_not_trigger_an_extra_wait(self) -> None:
        engine = self.make_engine()

        def slow_probe() -> bool:
            self.sleep(2)
            return False

        self.assertFalse(engine._poll_until(1, 10, slow_probe, "detect"))
        self.assertEqual(self.clock[0], 2)

    def test_transient_errors_still_allow_later_matches(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(adb, "dump_ui", side_effect=[AdbError("busy"), adb.ui_xml]):
            self.run_action(engine, Action("click", {"texts": ["领取"]}))
        self.assertEqual(adb.taps, [(60, 50)])
        self.assertAlmostEqual(self.clock[0], 0.5)

    def test_default_wait_wakes_on_the_stop_event(self) -> None:
        engine = self.make_engine(sleep_function=None)

        def stop_while_waiting(seconds: float) -> bool:
            engine.request_stop()
            return True

        with patch.object(
            engine._stop_event, "wait", side_effect=stop_while_waiting
        ) as wait:
            result = engine.run(make_task(actions=[Action("wait", {"seconds": 30})]))
        wait.assert_called_once_with(30)
        self.assertEqual(result.status, RunStatus.STOPPED)


class DetectTests(EngineTestCase):
    def test_ocr_detect_writes_text_count_and_coordinate(self) -> None:
        engine = self.make_engine(ocr_boxes_client=ocr_boxes("每日签到"))
        engine._detect(
            effective_parameters(
                "branch",
                {"texts": ["签到"], "match_mode": "fuzzy", "timeout_seconds": 0.01, "result_var": "state", "cases": [{"equals": "签到", "then": [{"type": "back"}]}]},
            )
        )
        self.assertEqual(engine._context["state"], "签到")
        self.assertTrue(engine._context["state_found"])
        self.assertEqual(engine._context["state_count"], 1)
        self.assertEqual(engine._context["state_coord"], (50, 50))

    def test_ui_detect_writes_the_matched_target(self) -> None:
        adb = FakeAdb()
        adb.ui_xml = OCR_XML
        engine = self.make_engine(adb)
        engine._detect(
            effective_parameters(
                "branch",
                {"locate": "ui", "texts": ["每日签到"], "timeout_seconds": 0.01, "result_var": "v", "cases": [{"equals": "每日签到", "then": [{"type": "back"}]}]},
            )
        )
        self.assertEqual(engine._context["v"], "每日签到")
        self.assertEqual(engine._context["v_coord"], (100, 30))

    def test_detect_timeout_writes_none_instead_of_raising(self) -> None:
        # 超时一律按"没有这个状态"处理，任务继续往下跑。
        engine = self.make_engine()
        engine._detect(
            effective_parameters(
                "branch",
                {
                    "texts": ["签到"],
                    "timeout_seconds": 0.01,
                    "result_var": "v",
                    "cases": [{"equals": "签到", "then": [{"type": "back"}]}],
                },
            )
        )
        self.assertEqual(engine._context["v"], "")
        self.assertFalse(engine._context["v_found"])
        self.assertEqual(engine._context["v_count"], 0)

    def test_ocr_requires_a_client(self) -> None:
        engine = self.make_engine()
        # 缺客户端是轮询期错误：按超时结束并写空值，原因写在日志里。
        engine._detect(
            effective_parameters(
                "branch",
                {
                    "texts": ["签到"],
                    "timeout_seconds": 0.01,
                    "result_var": "v",
                    "cases": [{"equals": "签到", "then": [{"type": "back"}]}],
                },
            )
        )
        self.assertFalse(engine._context["v_found"])

    def test_malformed_ocr_boxes_are_normalized(self) -> None:
        engine = self.make_engine(
            ocr_boxes_client=lambda _image: [
                ("", []),
                ("文本", [(1, 2), "bad", (3,)]),
                ("另一个", [(1, 2), (3, 4), (5, 6)]),
                "garbage",
            ]
        )
        boxes = engine._ocr_boxes()
        self.assertEqual(boxes, [("文本", [(1, 2)]), ("另一个", [(1, 2), (3, 4), (5, 6)])])


class ClickTests(EngineTestCase):
    def test_ui_click_matches_the_first_available_target(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        self.run_action(
            engine,
            Action(
                "click",
                {"texts": ["nope", "领取"], "timeout_seconds": 0.01, "interval_seconds": 0.1},
            ),
        )
        self.assertEqual(adb.taps, [(60, 50)])

    def test_skip_condition_suppresses_the_click(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        self.run_action(
            engine,
            Action(
                "click",
                {"texts": ["领取"], "skip_if_texts": ["领取"], "timeout_seconds": 0.01},
            ),
        )
        self.assertEqual(adb.taps, [])
        self.assertTrue(any("跳过状态" in line for line in self.logs))

    def test_ocr_click_taps_the_box_centre(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb, ocr_boxes_client=ocr_boxes("签到"))
        self.run_action(
            engine,
            Action("click", {"locate": "ocr", "texts": ["签到"], "timeout_seconds": 0.01}),
        )
        self.assertEqual(adb.taps, [(50, 50)])

    def test_disabled_or_unbounded_targets_raise(self) -> None:
        adb = FakeAdb()
        adb.ui_xml = (
            '<hierarchy><node text="签到" clickable="false" enabled="false" '
            'visible-to-user="true" bounds="[0,0][10,10]" /></hierarchy>'
        )
        engine = self.make_engine(adb)
        with self.assertRaisesRegex(ActionError, "未找到可点击目标"):
            self.run_action(
                engine,
                Action("click", {"texts": ["签到"], "timeout_seconds": 0.01}),
            )
        self.assertTrue(any("目标控件已禁用" in line for line in self.logs))

    def test_missing_ui_target_times_out(self) -> None:
        engine = self.make_engine()
        with self.assertRaisesRegex(ActionError, "未找到可点击目标"):
            self.run_action(
                engine,
                Action("click", {"texts": ["不存在"], "timeout_seconds": 0.01}),
            )


class BranchTests(EngineTestCase):
    def test_booleans_and_strings_compare_equal(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(
            engine,
            "_detect",
            side_effect=lambda p: (
                engine._context.__setitem__(p["result_var"], True),
                engine._context.__setitem__(f"{p['result_var']}_found", True),
            ),
        ):
            self.run_action(
                engine,
                Action(
                    "branch",
                    {
                        "texts": ["true"],
                        "cases": [{"equals": "true", "then": [{"type": "back"}]}],
                    },
                ),
            )
        self.assertEqual(adb.backs, 1)

    def test_removed_loop_action_is_rejected_by_the_engine(self) -> None:
        # 引擎的处理器表与 ATOMIC_TYPES 在导入期比对；loop_until 已从两者移除，
        # 旧配置里的它现在必须是明确的「不支持的动作类型」，而不是跑满次数才报错。
        engine = self.make_engine()
        with self.assertRaisesRegex(ActionError, "不支持的动作类型: loop_until"):
            self.run_action(
                engine, Action("loop_until", {"var": "v", "equals": "x"})
            )

    def test_branch_runs_only_the_matching_case(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(
            engine,
            "_detect",
            side_effect=lambda p: (
                engine._context.__setitem__(p["result_var"], "领取"),
                engine._context.__setitem__(f"{p['result_var']}_found", True),
            ),
        ):
            self.run_action(
                engine,
                Action(
                    "branch",
                    {
                        "locate": "ocr",
                        "texts": ["领取", "已领取"],
                        "cases": [
                            {"equals": "已领取", "then": [{"type": "wait", "seconds": 0}]},
                            {"equals": "领取", "then": [{"type": "back"}]},
                        ],
                    },
                ),
            )
        self.assertEqual(adb.backs, 1)

    def test_branch_skips_silently_when_detection_times_out(self) -> None:
        # 超时路径会把命中的文本写成空串；分支只能看 found 标志，
        # 否则一条 equals 为空的 case 会被当成「否则」分支意外执行。
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(
            engine,
            "_detect",
            side_effect=lambda p: (
                engine._context.__setitem__(p["result_var"], ""),
                engine._context.__setitem__(f"{p['result_var']}_found", False),
            ),
        ):
            self.run_action(
                engine,
                Action(
                    "branch",
                    {
                        "locate": "ocr",
                        "texts": ["领取"],
                        "cases": [{"equals": "", "then": [{"type": "back"}]}],
                    },
                ),
            )
        self.assertEqual(adb.backs, 0)
        self.assertTrue(any("未命中任何文本" in line for line in self.logs))

    def test_branch_without_a_match_runs_nothing(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(
            engine,
            "_detect",
            side_effect=lambda p: (
                engine._context.__setitem__(p["result_var"], "其他"),
                engine._context.__setitem__(f"{p['result_var']}_found", True),
            ),
        ):
            self.run_action(
                engine,
                Action(
                    "branch",
                    {
                        "locate": "ocr",
                        "texts": ["领取"],
                        "cases": [{"equals": "领取", "then": [{"type": "back"}]}],
                    },
                ),
            )
        self.assertEqual(adb.backs, 0)

    def test_nested_steps_reject_compound_and_bad_containers(self) -> None:
        engine = self.make_engine()
        with self.assertRaisesRegex(ActionError, "必须是动作列表"):
            engine._run_nested_steps("x", "if then")
        with self.assertRaisesRegex(ActionError, "必须是动作对象"):
            engine._run_nested_steps(["x"], "if then")
        with self.assertRaisesRegex(ActionError, "不支持复合动作"):
            engine._run_nested_steps([{"type": "compound", "name": "x"}], "if then")


class SwipeUntilTests(EngineTestCase):
    def test_swipe_until_stops_as_soon_as_the_target_appears(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        results = iter([False, True])
        with patch.object(engine, "_swipe_until_detected", side_effect=lambda *_a: next(results)):
            self.run_action(
                engine,
                Action(
                    "swipe_until",
                    {
                        "x1": 1, "y1": 2, "x2": 3, "y2": 4,
                        "texts": ["签到"],
                        "max_iterations": 3, "timeout_seconds": 0.01,
                    },
                ),
            )
        self.assertEqual(len(adb.swipes), 1)

    def test_swipe_until_returns_immediately_when_already_visible(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        with patch.object(engine, "_swipe_until_detected", return_value=True):
            self.run_action(
                engine,
                Action(
                    "swipe_until",
                    {
                        "x1": 1, "y1": 2, "x2": 3, "y2": 4,
                        "texts": ["签到"],
                        "max_iterations": 3, "timeout_seconds": 0.01,
                    },
                ),
            )
        self.assertEqual(adb.swipes, [])

    def test_swipe_until_raises_after_max_iterations(self) -> None:
        engine = self.make_engine()
        with patch.object(engine, "_swipe_until_detected", return_value=False):
            with self.assertRaisesRegex(ActionError, "超过最大次数"):
                self.run_action(
                    engine,
                    Action(
                        "swipe_until",
                        {
                            "x1": 1, "y1": 2, "x2": 3, "y2": 4,
                            "texts": ["签到"],
                            "max_iterations": 2, "timeout_seconds": 0.01,
                        },
                    ),
                )


class ScreenshotTests(EngineTestCase):
    def test_capture_screenshot_records_a_key_screenshot(self) -> None:
        engine = self.make_engine()
        engine._current_task = make_task("demo")
        self.run_action(engine, Action("capture_screenshot", {}))
        self.assertEqual(len(engine._key_screenshots), 1)
        self.assertTrue(engine._key_screenshots[0].exists())

    def test_screenshot_retries_then_succeeds(self) -> None:
        # 截屏偶发失败（设备忙、ADB 抖动）重发一次往往就好了。
        adb = FakeAdb()
        engine = self.make_engine(adb)
        calls: list[int] = []
        real = adb.screenshot

        def flaky() -> bytes:
            calls.append(1)
            if len(calls) == 1:
                raise AdbError("no screen")
            return real()

        with patch.object(adb, "screenshot", side_effect=flaky):
            self.run_action(engine, Action("capture_screenshot", {"retries": 2}))
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(engine._key_screenshots), 1)

    def test_screenshot_gives_up_quietly_after_every_attempt(self) -> None:
        # 耗尽重试也只记日志：截图是留证据用的，不该让整个任务失败。
        adb = FakeAdb()
        engine = self.make_engine(adb)
        calls: list[int] = []

        def broken() -> bytes:
            calls.append(1)
            raise AdbError("no screen")

        with patch.object(adb, "screenshot", side_effect=broken):
            self.run_action(engine, Action("capture_screenshot", {"retries": 2}))
        self.assertEqual(len(calls), 3)
        self.assertEqual(engine._key_screenshots, [])
        self.assertTrue(any("截图最终失败" in line for line in self.logs))

    def test_screenshot_failures_never_break_the_action(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        engine._current_task = make_task("demo")
        with patch.object(adb, "screenshot", side_effect=AdbError("no screen")):
            self.run_action(engine, Action("capture_screenshot", {}))
        self.assertEqual(engine._key_screenshots, [])
        self.assertTrue(any("关键页面截图失败" in line for line in self.logs))

    def test_snapshot_reports_node_statistics(self) -> None:
        engine = self.make_engine()
        engine._snapshot()
        self.assertTrue(any("UI hierarchy 识别成功" in line for line in self.logs))
        self.assertTrue(any("nodes=2" in line for line in self.logs))

    def test_snapshot_converts_dump_failures_to_action_errors(self) -> None:
        adb = FakeAdb()
        adb.dump_error = AdbError("could not get idle state")
        engine = self.make_engine(adb)
        with self.assertRaisesRegex(ActionError, "读取当前页面失败"):
            engine._snapshot()
        adb.dump_error = None
        adb.ui_xml = "<hierarchy><node"
        with self.assertRaisesRegex(ActionError, "读取当前页面失败"):
            engine._snapshot()

    def test_foreground_logging_is_opt_in(self) -> None:
        adb = FakeAdb()
        engine = self.make_engine(adb)
        engine._log_current_package("动作")
        self.assertTrue(any("动作: 未知" in line for line in self.logs))
        with patch.object(adb, "current_package", side_effect=AdbError("x")):
            engine._log_current_package("动作")
        self.assertTrue(any("读取失败" in line for line in self.logs))


class ShippedTaskTests(EngineTestCase):
    def test_shipped_tasks_execute_in_a_fake_environment(self) -> None:
        from free_app.config import load_task_directory

        from tests.helpers import PROJECT_ROOT

        tasks, errors = load_task_directory(PROJECT_ROOT / "config" / "tasks")
        self.assertEqual(errors, [])
        adb = FakeAdb()
        engine = self.make_engine(adb)
        for task in tasks:
            with self.subTest(task=task.id):
                engine._stop_event.clear()
                result = engine.run(task)
                self.assertIn(result.status, {RunStatus.SUCCESS, RunStatus.FAILED})
                self.assertGreater(result.total_steps, 0)
