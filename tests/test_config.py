from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from free_app.config import (
    DEFAULT_MAX_SCREENSHOT_FILES,
    _sanitize_settings,
    ensure_settings_file,
    load_settings,
    load_task_directory,
    order_tasks,
    save_settings,
    update_settings,
)
from free_app.core.constants import MAX_OUTPUT_FILE_LIMIT, MAX_TASK_EXECUTION_COUNT

from tests.helpers import PROJECT_ROOT, make_task

GOOD_TASK = {
    "id": "demo",
    "name": "示例任务",
    "package": "demo.package",
    "actions": [{"type": "back"}],
}


def write_json(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class SanitizeTests(unittest.TestCase):
    def test_empty_settings_get_documented_defaults(self) -> None:
        sanitized = _sanitize_settings({})
        self.assertEqual(sanitized["log_directory"], "logs")
        self.assertEqual(sanitized["screenshot_directory"], "screenshots")
        self.assertEqual(sanitized["ocr_model_directory"], "models")
        self.assertEqual(sanitized["cleanup_mode"], "recycle")
        self.assertIs(sanitized["auto_start_mumu"], True)
        self.assertIs(sanitized["close_mumu_after_run"], False)
        self.assertIs(sanitized["cleanup_after_task"], True)
        self.assertEqual(sanitized["cleanup_delay_seconds"], 5)
        self.assertEqual(sanitized["max_log_files"], -1)
        self.assertEqual(sanitized["max_screenshot_files"], DEFAULT_MAX_SCREENSHOT_FILES)
        self.assertEqual(sanitized["task_execution_counts"], {})

    def test_unknown_keys_are_dropped(self) -> None:
        sanitized = _sanitize_settings({"zzz": 1, "log_level": "debug"})
        self.assertNotIn("zzz", sanitized)
        self.assertNotIn("log_level", sanitized)

    def test_fixed_timeouts_ignore_configuration(self) -> None:
        sanitized = _sanitize_settings(
            {
                "command_timeout_seconds": 99,
                "mumu_start_timeout_seconds": 1,
                "mumu_poll_interval_seconds": 1,
                "mumu_command_timeout_seconds": 1,
            }
        )
        self.assertEqual(sanitized["command_timeout_seconds"], 10)
        self.assertEqual(sanitized["mumu_start_timeout_seconds"], 30)
        self.assertEqual(sanitized["mumu_poll_interval_seconds"], 3)
        self.assertEqual(sanitized["mumu_command_timeout_seconds"], 10)

    def test_booleans_fall_back_to_defaults_on_dirty_types(self) -> None:
        sanitized = _sanitize_settings(
            {"auto_start_mumu": "yes", "cleanup_after_task": None}
        )
        self.assertIs(sanitized["auto_start_mumu"], True)
        self.assertIs(sanitized["cleanup_after_task"], True)
        self.assertIs(
            _sanitize_settings({"auto_start_mumu": False})["auto_start_mumu"], False
        )

    def test_retention_values_are_clamped(self) -> None:
        sanitized = _sanitize_settings(
            {"max_log_files": 10**9, "max_screenshot_files": -5}
        )
        self.assertEqual(sanitized["max_log_files"], MAX_OUTPUT_FILE_LIMIT)
        self.assertEqual(sanitized["max_screenshot_files"], -1)

    def test_execution_counts_are_clamped_and_cleaned(self) -> None:
        sanitized = _sanitize_settings(
            {
                "task_execution_counts": {
                    "a": 3,
                    "b": -1,
                    "c": 99,
                    "": 1,
                    5: 2,
                    "d": "x",
                }
            }
        )
        self.assertEqual(
            sanitized["task_execution_counts"],
            {"a": 3, "c": MAX_TASK_EXECUTION_COUNT},
        )

    def test_cleanup_covers_every_app_so_extra_packages_are_gone(self) -> None:
        # 清理范围是模拟器里的全部第三方应用，不再有"额外包名"这个设置。
        sanitized = _sanitize_settings({"cleanup_extra_packages": ["a"]})
        self.assertNotIn("cleanup_extra_packages", sanitized)

    def test_cleanup_delay_is_never_negative(self) -> None:
        self.assertEqual(
            _sanitize_settings({"cleanup_delay_seconds": -3})[
                "cleanup_delay_seconds"
            ],
            0,
        )

    def test_mumu_directory_is_derived_from_adb_path(self) -> None:
        sanitized = _sanitize_settings({"adb_path": r"D:\MuMu\nx_main\adb.exe"})
        self.assertEqual(sanitized["mumu_directory"], r"D:\MuMu")

    def test_ocr_download_source_is_whitelisted(self) -> None:
        self.assertEqual(
            _sanitize_settings({"ocr_download_source": "bogus"})[
                "ocr_download_source"
            ],
            "auto",
        )
        self.assertEqual(
            _sanitize_settings({"ocr_download_source": "modelscope"})[
                "ocr_download_source"
            ],
            "modelscope",
        )

    def test_email_block_is_sanitized(self) -> None:
        email = _sanitize_settings(
            {
                "email_notification": {
                    "enabled": "yes",
                    "smtp_host": "  ",
                    "smtp_port": 0,
                    "smtp_security": "plain",
                    "recipients": ["a@b.c", 1, "  "],
                    "notify_on": "success",
                    "unknown": 1,
                }
            }
        )["email_notification"]
        self.assertIs(email["enabled"], False)
        self.assertEqual(email["smtp_host"], "smtp.qq.com")
        self.assertEqual(email["smtp_port"], 1)
        self.assertEqual(email["smtp_security"], "ssl")
        self.assertEqual(email["recipients"], ["a@b.c"])
        self.assertEqual(email["notify_on"], ["success", "failed", "stopped"])
        self.assertNotIn("unknown", email)


class SettingsIoTests(unittest.TestCase):
    def test_load_settings_rejects_missing_and_non_object_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            with self.assertRaises(FileNotFoundError):
                load_settings(path)
            path.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)

    def test_ensure_settings_file_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            template = write_json(
                base / "settings.example.json", {"mumu_vm_index": 1}
            )
            path = base / "settings.json"
            self.assertTrue(ensure_settings_file(path, template))
            self.assertEqual(load_settings(path)["mumu_vm_index"], 1)
            save_settings(path, {"mumu_vm_index": 2})
            self.assertFalse(ensure_settings_file(path, template))
            self.assertEqual(load_settings(path)["mumu_vm_index"], 2)

    def test_update_settings_merges_with_disk_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_settings(path, {"mumu_vm_index": 2, "max_log_files": 10})
            merged = update_settings(path, {"max_log_files": 20})
            self.assertEqual(merged["max_log_files"], 20)
            self.assertEqual(merged["mumu_vm_index"], 2)
            self.assertEqual(load_settings(path)["max_log_files"], 20)


class TaskLoaderTests(unittest.TestCase):
    def test_missing_and_empty_directories_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with self.assertRaises(FileNotFoundError):
                load_task_directory(base / "missing")
            (base / "tasks").mkdir()
            with self.assertRaisesRegex(ValueError, "没有任务文件"):
                load_task_directory(base / "tasks")

    def test_broken_files_are_reported_and_good_tasks_survive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tasks = Path(directory) / "tasks"
            write_json(tasks / "demo.json", GOOD_TASK)
            (tasks / "broken.json").write_text("{ not json", encoding="utf-8")
            loaded, errors = load_task_directory(tasks)
            self.assertEqual([task.id for task in loaded], ["demo"])
            self.assertEqual([error.path.name for error in errors], ["broken.json"])

    def test_structural_problems_are_reported_per_file(self) -> None:
        cases = {
            "array.json": [],
            "partial.json": {"id": "partial"},
            "empty.json": {**GOOD_TASK, "id": "empty", "actions": []},
            "extra.json": {**GOOD_TASK, "id": "extra", "zzz": 1},
            "mismatch.json": {**GOOD_TASK, "id": "other"},
        }
        with tempfile.TemporaryDirectory() as directory:
            tasks = Path(directory) / "tasks"
            write_json(tasks / "demo.json", GOOD_TASK)
            for name, data in cases.items():
                write_json(tasks / name, data)
            loaded, errors = load_task_directory(tasks)
            self.assertEqual([task.id for task in loaded], ["demo"])
            reasons = {error.path.name: error.reason for error in errors}
            self.assertIn("必须是对象", reasons["array.json"])
            self.assertIn("id、name 和 package", reasons["partial.json"])
            self.assertIn("不能为空", reasons["empty.json"])
            self.assertIn("不支持字段: zzz", reasons["extra.json"])
            self.assertIn("文件名必须与任务 id 一致", reasons["mismatch.json"])

    def test_duplicate_ids_reject_every_copy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tasks = Path(directory) / "tasks"
            write_json(tasks / "demo.json", GOOD_TASK)
            write_json(tasks / "demo_copy.json", {**GOOD_TASK, "id": "demo"})
            with self.assertRaisesRegex(ValueError, "没有可用任务"):
                load_task_directory(tasks)

    def test_variables_are_substituted_recursively(self) -> None:
        task = {
            **GOOD_TASK,
            "actions": [{"type": "click", "texts": ["${qq_group_name}"]}],
        }
        with tempfile.TemporaryDirectory() as directory:
            tasks = Path(directory) / "tasks"
            write_json(tasks / "demo.json", task)
            loaded, errors = load_task_directory(
                tasks, variables={"qq_group_name": "测试群"}
            )
            self.assertEqual(errors, [])
            self.assertEqual(loaded[0].actions[0].parameters["texts"], ["测试群"])

    def test_compound_actions_expand_into_atomics(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            write_json(
                base / "actions" / "claim.json",
                {"name": "claim", "steps": [{"type": "back"}]},
            )
            write_json(
                base / "tasks" / "demo.json",
                {**GOOD_TASK, "actions": [{"type": "compound", "name": "claim"}]},
            )
            loaded, errors = load_task_directory(base / "tasks")
            self.assertEqual(errors, [])
            self.assertEqual([action.type for action in loaded[0].actions], ["back"])

    def test_compound_rejects_retries_instead_of_downshifting(self) -> None:
        # 复合动作没有自己的重试，也不再把它下放给步骤：重试只由步骤自己配。
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            write_json(
                base / "actions" / "claim.json",
                {
                    "name": "claim",
                    "steps": [{"type": "back"}, {"type": "wait", "seconds": 1}],
                },
            )
            write_json(
                base / "tasks" / "demo.json",
                {
                    **GOOD_TASK,
                    "actions": [
                        {"type": "compound", "name": "claim", "retries": 2}
                    ],
                },
            )
            with self.assertRaises(ValueError) as caught:
                load_task_directory(base / "tasks")
            self.assertIn("compound 不支持参数: retries", str(caught.exception))

    def test_compound_problems_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            write_json(
                base / "actions" / "loop_a.json",
                {"name": "a", "steps": [{"type": "compound", "name": "b"}]},
            )
            write_json(
                base / "actions" / "loop_b.json",
                {"name": "b", "steps": [{"type": "compound", "name": "a"}]},
            )
            write_json(
                base / "tasks" / "missing.json",
                {
                    **GOOD_TASK,
                    "id": "missing",
                    "actions": [{"type": "compound", "name": "nope"}],
                },
            )
            write_json(
                base / "tasks" / "cycle.json",
                {
                    **GOOD_TASK,
                    "id": "cycle",
                    "actions": [{"type": "compound", "name": "a"}],
                },
            )
            with self.assertRaises(ValueError) as caught:
                load_task_directory(base / "tasks")
            self.assertIn("复合动作不存在: nope", str(caught.exception))
            self.assertIn("复合动作循环引用", str(caught.exception))

    def test_branch_cases_expand_compound_references(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            write_json(
                base / "actions" / "claim.json",
                {"name": "claim", "steps": [{"type": "back"}]},
            )
            write_json(
                base / "tasks" / "demo.json",
                {
                    **GOOD_TASK,
                    "actions": [
                        {
                            "type": "branch",
                            "texts": ["领取"],
                            "cases": [{"equals": "领取", "then": "claim"}],
                        }
                    ],
                },
            )
            loaded, errors = load_task_directory(base / "tasks")
            self.assertEqual(errors, [])
            cases = loaded[0].actions[0].parameters["cases"]
            self.assertEqual(cases, [{"equals": "领取", "then": [{"type": "back"}]}])

    def test_branch_case_reference_to_a_missing_compound_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            write_json(
                base / "tasks" / "demo.json",
                {
                    **GOOD_TASK,
                    "actions": [
                        {
                            "type": "branch",
                            "texts": ["领取"],
                            "cases": [{"equals": "领取", "then": "nope"}],
                        }
                    ],
                },
            )
            with self.assertRaises(ValueError) as caught:
                load_task_directory(base / "tasks")
            self.assertIn("分支引用的复合动作不存在: nope", str(caught.exception))

    def test_inline_branch_steps_are_rejected(self) -> None:
        # 分支只接受复合动作名，内联步骤列表已经取消。
        task = {
            **GOOD_TASK,
            "actions": [
                {
                    "type": "branch",
                    "texts": ["领取"],
                    "cases": [{"equals": "领取", "then": [{"type": "back"}]}],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            tasks = Path(directory) / "tasks"
            write_json(tasks / "demo.json", task)
            with self.assertRaises(ValueError) as caught:
                load_task_directory(tasks)
            self.assertIn("then 不能为空", str(caught.exception))

    def test_order_tasks_follows_saved_order_and_appends_new_ones(self) -> None:
        first, second, third = make_task("a"), make_task("b"), make_task("c")
        ordered = order_tasks([first, second, third], ["c", "missing", "c", 5, "a"])
        self.assertEqual([task.id for task in ordered], ["c", "a", "b"])
        self.assertEqual(
            [task.id for task in order_tasks([first], "not-a-list")], ["a"]
        )

    def test_shipped_configuration_loads_without_errors(self) -> None:
        loaded, errors = load_task_directory(PROJECT_ROOT / "config" / "tasks")
        self.assertEqual(errors, [])
        self.assertTrue(loaded)
        self.assertTrue(all(task.actions for task in loaded))
        settings = load_settings(PROJECT_ROOT / "config" / "settings.example.json")
        self.assertEqual(settings["email_notification"]["smtp_password"], "")
