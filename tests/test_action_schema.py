from __future__ import annotations

import unittest

from free_app.core.action_schema import (
    ATOMIC_TYPES,
    describe_action,
    effective_parameters,
    specs_for,
    validate_action_params,
)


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

    def test_retries_are_accepted_by_every_atomic_action(self) -> None:
        for action_type in ATOMIC_TYPES:
            with self.subTest(action_type=action_type):
                self.assertIn(
                    "重试次数（retries）格式不正确",
                    validate_action_params(action_type, {"retries": -1}),
                )

    def test_unknown_parameters_are_rejected_but_description_is_allowed(self) -> None:
        self.assertEqual(
            validate_action_params("capture_screenshot", {"foo": 1}),
            ["capture_screenshot 不支持参数: foo"],
        )
        self.assertEqual(validate_action_params("back", {"description": "说明"}), [])

    def test_nested_steps_are_validated_recursively(self) -> None:
        self.assertEqual(
            validate_action_params(
                "if", {"var": "v", "equals": True, "then": [{"type": "nope"}]}
            ),
            ["if then[0] 未知动作类型: nope"],
        )
        self.assertEqual(
            validate_action_params("if", {"var": "v", "equals": True, "then": "x"}),
            ["成立时步骤（then）格式不正确"],
        )

    def test_equals_only_accepts_text_or_bool(self) -> None:
        self.assertEqual(
            validate_action_params("if", {"var": "v", "equals": ["a"]}),
            ["等于（equals）格式不正确"],
        )

    def test_compound_parameters_are_restricted(self) -> None:
        self.assertEqual(validate_action_params("compound", {}), ["复合动作缺少 name"])
        self.assertEqual(
            validate_action_params("compound", {"name": "x", "retries": -1}),
            ["重试次数（retries）必须是非负数字"],
        )
        self.assertEqual(
            validate_action_params("compound", {"name": "x", "extra": 1}),
            ["compound 不支持参数: extra"],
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
        detect = effective_parameters("detect", {})
        self.assertEqual((detect["locate"], detect["timeout_seconds"]), ("ocr", 30))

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
        self.assertEqual(describe_action("click", {"texts": ["a", "b"]}), "点击文本: a,b")
        self.assertEqual(
            describe_action("click", {"texts": ["a"], "match_mode": "fuzzy"}),
            "点击文本: a（模糊）",
        )
        self.assertEqual(
            describe_action("click", {"locate": "coordinate", "x": 1, "y": 2}),
            "点击坐标: (1, 2)",
        )
        self.assertEqual(
            describe_action(
                "click", {"locate": "ui", "target": "resource_id", "resource_id": "r"}
            ),
            "点击控件: r",
        )

    def test_detect_and_swipe_until_are_described(self) -> None:
        self.assertEqual(
            describe_action("detect", {"texts": ["a"], "result_var": "v"}),
            "OCR 检测文本: a -> v",
        )
        self.assertEqual(
            describe_action("swipe_until", {"texts": ["a"]}), "滑动直到 OCR 文本: a"
        )

    def test_remaining_atomics_are_described(self) -> None:
        self.assertEqual(
            describe_action("if", {"var": "v", "equals": True}), "分支: v == true"
        )
        self.assertEqual(
            describe_action("loop_until", {"var": "v", "equals": "x"}), "循环直到 v == x"
        )
        self.assertEqual(describe_action("wait", {"seconds": 2}), "等待 2 秒")
        self.assertEqual(describe_action("back", {}), "返回")
        self.assertEqual(describe_action("compound", {"name": "n"}), "复合动作: n")
        self.assertEqual(describe_action("capture_screenshot", {}), "截图")
        self.assertEqual(describe_action("unknown_type", {}), "unknown_type")
