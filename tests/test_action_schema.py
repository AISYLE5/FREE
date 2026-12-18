from __future__ import annotations

import unittest

from free_app.core.action_schema import (
    ATOMIC_TYPES,
    RETRYABLE_TYPES,
    action_uses_ocr,
    describe_action,
    effective_parameters,
    specs_for,
    validate_action_params,
)


class ActionUsesOcrTests(unittest.TestCase):
    def test_only_ocr_locate_needs_the_model(self) -> None:
        self.assertTrue(action_uses_ocr("click", {"locate": "ocr"}))
        self.assertFalse(action_uses_ocr("click", {"locate": "ui"}))
        self.assertFalse(
            action_uses_ocr("click", {"locate": "coordinate", "x": 1, "y": 2})
        )

    def test_default_locate_follows_the_action_type(self) -> None:
        # click 默认走 UI 树，branch / swipe_until 默认走 OCR。
        self.assertFalse(action_uses_ocr("click", {}))
        self.assertTrue(action_uses_ocr("branch", {}))
        self.assertTrue(action_uses_ocr("swipe_until", {}))

    def test_actions_without_locate_never_need_ocr(self) -> None:
        for action_type in ("launch", "stop", "wait", "back", "swipe", "capture_screenshot"):
            self.assertFalse(action_uses_ocr(action_type, {}))

    def test_ui_branch_checks_nested_expanded_steps_for_ocr(self) -> None:
        steps = [{"type": "click", "locate": "ui"}]
        inner = {"type": "branch", "locate": "ui", "cases": [{"then": steps}]}
        params = {"locate": "ui", "cases": [{"then": [inner]}]}
        self.assertFalse(action_uses_ocr("branch", params))
        steps.append({"type": "swipe_until"})
        self.assertTrue(action_uses_ocr("branch", params))


class ValidateTests(unittest.TestCase):
    def test_unknown_action_type_is_reported(self) -> None:
        self.assertEqual(validate_action_params("nope", {}), ["未知动作类型: nope"])

    def test_missing_required_parameter_differs_from_bad_type(self) -> None:
        self.assertEqual(
            validate_action_params("click", {}), ["目标文本（texts）为必填项"]
        )
        self.assertEqual(
            validate_action_params("click", {"texts": "签到"}),
            ["目标文本（texts）格式不正确"],
        )

    def test_click_locate_and_ui_target_are_validated(self) -> None:
        self.assertIn(
            "click 的 locate 必须是 ui/ocr/coordinate 之一",
            validate_action_params("click", {"locate": "bogus"}),
        )
        self.assertEqual(
            validate_action_params(
                "click", {"locate": "ui", "target": "bogus", "texts": ["a"]}
            ),
            ["click ui 的 target 必须是 text/resource_id 之一"],
        )

    def test_number_parameters_reject_negative_string_bool_and_infinity(self) -> None:
        for value in (-1, "3", True, float("inf"), float("nan")):
            with self.subTest(value=value):
                self.assertEqual(
                    validate_action_params("wait", {"seconds": value}),
                    ["等待秒数（seconds）格式不正确"],
                )
        self.assertEqual(validate_action_params("wait", {"seconds": 0}), [])

    def test_retries_default_to_two_everywhere(self) -> None:
        # 一次 ADB 抖动不该让整个任务失败；重连后重发一条命令几乎没有代价。
        for action_type in RETRYABLE_TYPES:
            with self.subTest(action_type=action_type):
                self.assertEqual(
                    effective_parameters(action_type, {}).get("retries"), 2
                )

    def test_retries_are_accepted_only_by_actions_that_can_fail(self) -> None:
        for action_type in RETRYABLE_TYPES:
            with self.subTest(action_type=action_type):
                self.assertIn(
                    "失败后重试(次)（retries）格式不正确",
                    validate_action_params(action_type, {"retries": -1}),
                )
                self.assertNotIn(
                    "retries",
                    " ".join(validate_action_params(action_type, {"retries": 2})),
                )

    def test_non_retryable_actions_reject_retries(self) -> None:
        # launch / stop 各有自己的「尝试次数」，wait 只被停止请求打断，
        # 截图吞掉所有异常；给它们挂 retries 只会造出一个永不生效的输入框。
        for action_type in set(ATOMIC_TYPES) - set(RETRYABLE_TYPES):
            with self.subTest(action_type=action_type):
                self.assertIn(
                    "不支持参数: retries",
                    " ".join(validate_action_params(action_type, {"retries": 2})),
                )

    def test_launch_and_stop_are_symmetric(self) -> None:
        # 启动与退出对称：各发一条 ADB 命令，都等一段时间，都用通用的
        # 「重试次数」（与返回/滑动同一套语义），没有各自专属的「尝试次数」。
        for action_type in ("launch", "stop"):
            with self.subTest(action_type=action_type):
                self.assertEqual(
                    [spec.key for spec in specs_for(action_type, {})],
                    ["wait_seconds", "retries"],
                )
        self.assertEqual(
            specs_for("stop", {})[0].default, specs_for("launch", {})[0].default
        )
        self.assertEqual(specs_for("stop", {})[0].default, 5)

    def test_unknown_parameters_are_rejected_but_description_is_allowed(self) -> None:
        self.assertEqual(
            validate_action_params("capture_screenshot", {"foo": 1}),
            ["capture_screenshot 不支持参数: foo"],
        )
        self.assertEqual(validate_action_params("back", {"description": "说明"}), [])

    def test_branch_cases_reject_an_empty_equals(self) -> None:
        # 「未命中即静默跳过」是唯一语义，因此不提供「否则」分支：
        # 空 equals 会与超时写入的空串撞车，必须在校验层就拒绝。
        for equals in ("", "   "):
            with self.subTest(equals=equals):
                self.assertIn(
                    "branch cases[0] 缺少 equals",
                    validate_action_params(
                        "branch",
                        {"texts": ["a"], "cases": [{"equals": equals, "then": "claim"}]},
                    ),
                )

    def test_branch_references_are_validated(self) -> None:
        # 分支只接受复合动作名；空引用直接判为格式错误。
        self.assertEqual(
            validate_action_params(
                "branch",
                {"texts": ["a"], "cases": [{"equals": "a", "then": "claim"}]},
            ),
            [],
        )
        self.assertIn(
            "branch cases[0].then 不能为空",
            validate_action_params(
                "branch",
                {"texts": ["a"], "cases": [{"equals": "a", "then": ""}]},
            ),
        )

    def test_branch_requires_a_non_empty_case_list(self) -> None:
        base = {"texts": ["a"]}
        self.assertEqual(validate_action_params("branch", base), ["分支（cases）为必填项"])
        self.assertEqual(
            validate_action_params("branch", {**base, "cases": []}),
            ["分支（cases）格式不正确"],
        )
        self.assertEqual(
            validate_action_params(
                "branch", {**base, "cases": [{"equals": "a", "then": "claim"}]}
            ),
            [],
        )

    def test_removed_action_types_are_reported_as_unknown(self) -> None:
        # loop_until 的 var/equals 依赖运行上下文变量，而删掉「检测」后已经
        # 没有任何动作会写入用户命名的变量，它永远不可能成立。
        for action_type in ("loop_until", "detect", "if"):
            with self.subTest(action_type=action_type):
                self.assertEqual(
                    validate_action_params(action_type, {}),
                    [f"未知动作类型: {action_type}"],
                )

    def test_keys_are_validated_against_the_selected_variant(self) -> None:
        # locate 决定字段集合：坐标点击没有 texts，OCR 点击没有 x/y。
        # 按所有变体的并集放行，就会存下永远不会被读取的参数。
        self.assertEqual(
            validate_action_params(
                "click", {"locate": "coordinate", "x": 1, "y": 2, "texts": ["签到"]}
            ),
            ["click 不支持参数: texts"],
        )
        self.assertEqual(
            validate_action_params(
                "click", {"locate": "ocr", "texts": ["签到"], "x": 1}
            ),
            ["click 不支持参数: x"],
        )
        self.assertEqual(
            validate_action_params(
                "branch",
                {
                    "locate": "ocr",
                    "texts": ["a"],
                    "cases": [{"equals": "a", "then": "claim"}],
                    "resource_id": "r",
                },
            ),
            ["branch 不支持参数: resource_id"],
        )

    def test_lifecycle_actions_no_longer_take_a_package(self) -> None:
        # 目标应用永远取自任务顶层 package，动作上再存一份只会多出一个
        # 必须等于任务包名的冗余输入框。
        for action_type in ("stop", "launch"):
            with self.subTest(action_type=action_type):
                self.assertIn(
                    "不支持参数: package",
                    " ".join(
                        validate_action_params(action_type, {"package": "demo"})
                    ),
                )
                self.assertEqual(
                    [spec.key for spec in specs_for(action_type, {})].count("package"),
                    0,
                )

    def test_compound_parameters_are_restricted(self) -> None:
        self.assertEqual(validate_action_params("compound", {}), ["复合动作缺少 name"])
        self.assertEqual(
            validate_action_params("compound", {"name": "x", "extra": 1}),
            ["compound 不支持参数: extra"],
        )

    def test_compound_has_no_retries_of_its_own(self) -> None:
        # 复合动作不执行，也没有自己的重试；重试由内部每个步骤各自负责。
        # 曾经在这里提供一个下放值，它在界面上不显示，语义还与步骤自己的
        # 值叠加，容易两头都配却只生效一个。
        self.assertIn(
            "compound 不支持参数: retries",
            " ".join(
                validate_action_params("compound", {"name": "x", "retries": 2})
            ),
        )

    def test_number_specs_declare_their_minimums(self) -> None:
        for spec in specs_for("click", {"locate": "coordinate"}):
            if spec.kind == "number":
                with self.subTest(spec=spec.key):
                    self.assertEqual(spec.minimum, 0)


class EffectiveParameterTests(unittest.TestCase):
    def test_click_and_detect_fill_documented_defaults(self) -> None:
        click = effective_parameters("click", {})
        self.assertEqual(
            (click["locate"], click["target"], click["match_mode"]),
            ("ui", "text", "exact"),
        )
        self.assertEqual(
            (click["timeout_seconds"], click["interval_seconds"]), (15, 0.5)
        )
        branch = effective_parameters("branch", {})
        self.assertEqual((branch["locate"], branch["timeout_seconds"]), ("ocr", 30))

    def test_swipe_until_polls_ten_seconds_by_default(self) -> None:
        # 每次滑动之后最多等 10 秒看目标出现；8 秒对冷启动后的列表太紧。
        for variant in (
            {"locate": "ocr"},
            {"locate": "ui", "target": "text"},
            {"locate": "ui", "target": "resource_id"},
        ):
            with self.subTest(variant=variant):
                self.assertEqual(
                    effective_parameters("swipe_until", variant)["timeout_seconds"], 10
                )

    def test_explicit_null_falls_back_to_defaults(self) -> None:
        effective = effective_parameters("click", {"locate": None, "target": None})
        self.assertEqual((effective["locate"], effective["target"]), ("ui", "text"))

    def test_user_values_are_never_overridden(self) -> None:
        effective = effective_parameters(
            "wait", {"seconds": 5, "retries": 2, "description": "说明"}
        )
        self.assertEqual(
            (effective["seconds"], effective["retries"], effective["description"]),
            (5, 2, "说明"),
        )


class DescribeTests(unittest.TestCase):
    def test_click_variants_are_described(self) -> None:
        # 前缀说明"靠什么找到目标"：UI 走控件树，OCR 走识别文本，两者不能混。
        self.assertEqual(
            describe_action("click", {"texts": ["a", "b"]}), "UI 点击文本: a,b"
        )
        self.assertEqual(
            describe_action("click", {"texts": ["a"], "match_mode": "fuzzy"}),
            "UI 点击文本: a（模糊）",
        )
        self.assertEqual(
            describe_action(
                "click", {"locate": "ocr", "texts": ["a"], "match_mode": "fuzzy"}
            ),
            "OCR 点击文本: a（模糊）",
        )
        self.assertEqual(
            describe_action("click", {"locate": "coordinate", "x": 1, "y": 2}),
            "点击坐标: (1, 2)",
        )
        self.assertEqual(
            describe_action(
                "click", {"locate": "ui", "target": "resource_id", "resource_id": "r"}
            ),
            "UI 点击控件: r",
        )

    def test_branch_and_swipe_until_are_described(self) -> None:
        self.assertEqual(
            describe_action(
                "branch", {"texts": ["a"], "cases": [{"equals": "a", "then": "x"}]}
            ),
            "OCR 分支: a（1 路）",
        )
        self.assertEqual(
            describe_action("swipe_until", {"texts": ["a"]}), "滑动直到 OCR 文本: a"
        )

    def test_remaining_atomics_are_described(self) -> None:
        self.assertEqual(describe_action("wait", {"seconds": 2}), "等待 2 秒")
        self.assertEqual(describe_action("back", {}), "返回")
        self.assertEqual(describe_action("compound", {"name": "n"}), "复合动作: n")
        self.assertEqual(describe_action("capture_screenshot", {}), "截图")
        self.assertEqual(describe_action("unknown_type", {}), "unknown_type")
