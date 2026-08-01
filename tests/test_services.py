from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from free_app.core.logging import format_log_line
from free_app.core.models import BatchRunResult, RunResult, RunStatus
from free_app.services.notifications import send_run_notification
from free_app.services.task_completions import (
    completed_task_ids,
    completions_path,
    format_completion,
    is_completed_on,
    load_completions,
    mark_completed,
    parse_completion,
    reset_completion,
    reset_completions,
    sanitize_completions,
    save_completions,
)
from free_app.services.trash import (
    TrashError,
    clear_output_files,
    prune_files,
    send_to_recycle_bin,
)

from tests.helpers import make_task, sanitized_settings


def single(status: RunStatus, **kwargs) -> RunResult:
    return RunResult("demo", status, 1, 2, **kwargs)


def email_settings(**overrides) -> dict:
    email = {
        "enabled": True,
        "smtp_username": "me@example.com",
        "smtp_password": "secret",
        "recipients": ["you@example.com"],
    }
    email.update(overrides)
    return sanitized_settings({"email_notification": email})


class LogFormatTests(unittest.TestCase):
    def test_plain_messages_get_a_timestamp(self) -> None:
        line = format_log_line("hello", now=datetime(2026, 1, 2, 3, 4, 5))
        self.assertEqual(line, "[03:04:05] hello")

    def test_existing_timestamps_are_preserved(self) -> None:
        for message in ("[03:04:05] hello", "[03:04:05.123456] hello"):
            with self.subTest(message=message):
                self.assertEqual(format_log_line(message), message)

    def test_newlines_are_escaped(self) -> None:
        self.assertEqual(
            format_log_line("a\r\nb\nc\rd", now=datetime(2026, 1, 2, 3, 4, 5)),
            "[03:04:05] a\\nb\\nc\\rd",
        )


class CompletionStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = completions_path(Path(directory.name) / "settings.json")

    def test_path_sits_next_to_the_settings_file(self) -> None:
        self.assertEqual(self.path.name, "task_completions.json")

    def test_round_trip_uses_the_storage_format(self) -> None:
        moment = datetime(2026, 1, 2, 3, 4, 5)
        mark_completed(self.path, "demo", moment)
        self.assertEqual(load_completions(self.path), {"demo": "2026-01-02 03:04:05"})
        self.assertEqual(format_completion(moment), "2026-01-02 03:04:05")
        self.assertEqual(parse_completion("  2026-01-02 03:04:05 "), moment)
        self.assertIsNone(parse_completion("2026-01-02"))
        self.assertIsNone(parse_completion(5))

    def test_sanitize_drops_bad_entries(self) -> None:
        cleaned = sanitize_completions(
            {"a": "2026-01-02 03:04:05", "b": "nope", "": "2026-01-02 03:04:05", 3: "x"}
        )
        self.assertEqual(cleaned, {"a": "2026-01-02 03:04:05"})
        self.assertEqual(sanitize_completions([]), {})

    def test_corrupt_files_are_treated_as_empty(self) -> None:
        self.assertEqual(load_completions(self.path), {})
        self.path.write_text("{ not json", encoding="utf-8")
        self.assertEqual(load_completions(self.path), {})
        self.path.write_text("[]", encoding="utf-8")
        self.assertEqual(load_completions(self.path), {})

    def test_save_sorts_keys_and_merges(self) -> None:
        save_completions(self.path, {"b": "2026-01-02 03:04:05", "a": "2026-01-02 03:04:05"})
        self.assertEqual(list(json.loads(self.path.read_text(encoding="utf-8"))), ["a", "b"])
        mark_completed(self.path, "c")
        self.assertEqual(sorted(load_completions(self.path)), ["a", "b", "c"])

    def test_reset_removes_only_the_named_task(self) -> None:
        mark_completed(self.path, "a")
        mark_completed(self.path, "b")
        self.assertEqual(list(reset_completion(self.path, "a")), ["b"])
        self.assertEqual(list(reset_completion(self.path, "missing")), ["b"])
        self.assertEqual(reset_completions(self.path), {})

    def test_day_comparison_uses_calendar_dates(self) -> None:
        completions = {"a": "2026-01-02 23:59:59"}
        self.assertTrue(is_completed_on(completions, "a", date(2026, 1, 2)))
        self.assertFalse(is_completed_on(completions, "a", date(2026, 1, 3)))
        self.assertFalse(is_completed_on(completions, "missing"))
        self.assertEqual(
            completed_task_ids(completions, ["a", "a", "b"], date(2026, 1, 2)), ["a"]
        )


class PruneTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        for index in range(4):
            path = self.directory / f"f{index}.txt"
            path.write_text(str(index), encoding="utf-8")
            path.touch()
            import os

            os.utime(path, (index, index))

    def test_prune_keeps_only_the_newest_files(self) -> None:
        logs: list[str] = []
        removed = prune_files(self.directory, 2, "permanent", logs.append)
        self.assertEqual(removed, 2)
        self.assertEqual(
            sorted(path.name for path in self.directory.iterdir()),
            ["f2.txt", "f3.txt"],
        )
        self.assertTrue(any("清理 2 个旧文件" in line for line in logs))

    def test_non_positive_limits_and_missing_directories_are_noops(self) -> None:
        self.assertEqual(prune_files(self.directory, 0, "permanent"), 0)
        self.assertEqual(prune_files(self.directory / "gone", 1, "permanent"), 0)
        self.assertEqual(clear_output_files(self.directory / "gone", "permanent"), 0)

    def test_clear_output_files_removes_everything(self) -> None:
        removed = clear_output_files(self.directory, "permanent")
        self.assertEqual(removed, 4)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_failures_are_logged_and_skipped(self) -> None:
        logs: list[str] = []
        with patch("free_app.services.trash.send_to_recycle_bin", side_effect=OSError("busy")):
            removed = clear_output_files(self.directory, "recycle", logs.append)
        self.assertEqual(removed, 0)
        self.assertTrue(any("失败，已跳过" in line for line in logs))

    def test_recycle_backend_is_used_for_the_default_mode(self) -> None:
        with patch("free_app.services.trash.send_to_recycle_bin") as send:
            removed = clear_output_files(self.directory, "recycle")
        self.assertEqual(removed, 4)
        self.assertEqual(send.call_count, 4)

    def test_recycle_bin_rejects_non_windows(self) -> None:
        with patch("free_app.services.trash.os.name", "posix"):
            with self.assertRaisesRegex(TrashError, "仅 Windows"):
                send_to_recycle_bin(self.directory / "f0.txt")

    def test_recycle_bin_reports_the_native_error_code(self) -> None:
        with patch("free_app.services.trash.ctypes.windll", create=True) as windll:
            windll.shell32.SHFileOperationW.return_value = 5
            with self.assertRaisesRegex(TrashError, "错误码: 5"):
                send_to_recycle_bin(self.directory / "f0.txt")


class NotificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.logs: list[str] = []

    def send(self, settings, summary, tasks=(), errors=()) -> bool:
        return send_run_notification(
            settings, summary, tasks, self.logs.append, errors
        )

    def test_disabled_or_incomplete_configuration_never_connects(self) -> None:
        with patch("smtplib.SMTP_SSL") as smtp:
            self.assertFalse(self.send(sanitized_settings(), single(RunStatus.SUCCESS)))
            self.assertFalse(
                self.send(
                    sanitized_settings({"email_notification": {"enabled": True}}),
                    single(RunStatus.SUCCESS),
                )
            )
        smtp.assert_not_called()
        self.assertTrue(any("SMTP 配置不完整" in line for line in self.logs))

    def test_notify_on_filters_by_status(self) -> None:
        settings = email_settings(notify_on=["failed"])
        with patch("smtplib.SMTP_SSL") as smtp:
            self.assertFalse(self.send(settings, single(RunStatus.SUCCESS)))
        smtp.assert_not_called()
        with patch("smtplib.SMTP_SSL") as smtp:
            self.assertTrue(self.send(settings, single(RunStatus.FAILED)))
        smtp.return_value.__enter__.return_value.login.assert_called_once_with(
            "me@example.com", "secret"
        )

    def test_empty_notify_on_sends_nothing(self) -> None:
        settings = email_settings(notify_on=[])
        with patch("smtplib.SMTP_SSL") as smtp:
            self.assertFalse(self.send(settings, single(RunStatus.SUCCESS)))
        smtp.assert_not_called()

    def test_starttls_performs_ehlo_tls_and_login(self) -> None:
        settings = email_settings(smtp_security="starttls", smtp_port=587)
        with patch("smtplib.SMTP") as smtp:
            self.assertTrue(self.send(settings, single(RunStatus.SUCCESS)))
        client = smtp.return_value.__enter__.return_value
        self.assertEqual(client.ehlo.call_count, 2)
        client.starttls.assert_called_once()
        client.login.assert_called_once()

    def test_smtp_errors_are_logged_and_swallowed(self) -> None:
        settings = email_settings()
        with patch("smtplib.SMTP_SSL", side_effect=OSError("network down")):
            self.assertFalse(self.send(settings, single(RunStatus.FAILED)))
        self.assertTrue(any("邮件通知发送失败" in line for line in self.logs))

    def test_unsupported_security_mode_is_reported(self) -> None:
        settings = email_settings()
        settings["email_notification"]["smtp_security"] = "plain"
        self.assertFalse(self.send(settings, single(RunStatus.SUCCESS)))
        self.assertTrue(any("不支持的 SMTP 安全模式" in line for line in self.logs))

    def test_non_list_recipients_raise_instead_of_char_splitting(self) -> None:
        settings = email_settings()
        settings["email_notification"]["recipients"] = "you@example.com"
        with self.assertRaises(TypeError):
            self.send(settings, single(RunStatus.SUCCESS))

    def test_subject_uses_the_configured_prefix(self) -> None:
        settings = email_settings(subject_prefix="CI")
        with patch("smtplib.SMTP_SSL") as smtp:
            self.send(settings, single(RunStatus.SUCCESS))
        message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(message["Subject"], "CI")
        self.assertEqual(message["To"], "you@example.com")
        self.assertIn("✅成功", message.get_content())

    def test_screenshots_are_attached_inline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            shot = Path(directory) / "shot.png"
            shot.write_bytes(b"\x89PNG")
            summary = single(RunStatus.FAILED, screenshot=shot, error="boom")
            with patch("smtplib.SMTP_SSL") as smtp:
                self.send(email_settings(), summary)
            message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
            html_part = next(
                part
                for part in message.walk()
                if part.get_content_type() == "text/html"
            )
            html = html_part.get_payload(decode=True).decode("utf-8")
            self.assertIn("cid:free-image-1", html)
            self.assertEqual(
                [
                    part.get("Content-ID")
                    for part in message.walk()
                    if part.get_content_maintype() == "image"
                ],
                ["<free-image-1>"],
            )

    def test_unreadable_screenshots_are_skipped(self) -> None:
        summary = single(RunStatus.FAILED, screenshot=Path("missing.png"))
        with patch("smtplib.SMTP_SSL") as smtp:
            self.assertTrue(self.send(email_settings(), summary))
        message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(message.get_content_type(), "text/plain")

    def test_batch_summary_lists_failures_and_uncompleted_tasks(self) -> None:
        tasks = [make_task("a"), make_task("b"), make_task("c")]
        summary = BatchRunResult(
            status=RunStatus.FAILED,
            results=(RunResult("a", RunStatus.SUCCESS, 1, 1), RunResult("b", RunStatus.FAILED, 0, 1, error="x")),
            total_tasks=3,
            completed_tasks=2,
            failed_task="b",
        )
        with patch("smtplib.SMTP_SSL") as smtp:
            self.send(email_settings(), summary, tasks)
        body = smtp.return_value.__enter__.return_value.send_message.call_args.args[0].get_content()
        self.assertIn("❌ 失败指令：任务 b", body)
        self.assertIn("⏸ 未完成指令：任务 c", body)
        self.assertIn("失败原因：x", body)

    def test_all_success_batch_sends_a_short_body(self) -> None:
        summary = BatchRunResult(
            status=RunStatus.SUCCESS,
            results=(RunResult("a", RunStatus.SUCCESS, 1, 1),),
            total_tasks=1,
            completed_tasks=1,
        )
        with patch("smtplib.SMTP_SSL") as smtp:
            self.send(email_settings(), summary, [make_task("a")])
        body = smtp.return_value.__enter__.return_value.send_message.call_args.args[0].get_content()
        self.assertIn("✅✅全部成功", body)

    def test_prepare_failure_batch_includes_the_error(self) -> None:
        summary = BatchRunResult(
            status=RunStatus.FAILED,
            results=(),
            total_tasks=1,
            completed_tasks=0,
            error="设备未就绪",
        )
        with patch("smtplib.SMTP_SSL") as smtp:
            self.send(email_settings(), summary, [make_task("a")])
        body = smtp.return_value.__enter__.return_value.send_message.call_args.args[0].get_content()
        self.assertIn("❌ 执行失败：设备未就绪", body)

    def test_config_errors_are_listed_in_the_body(self) -> None:
        from free_app.config import TaskFileError

        error = TaskFileError(Path("broken.json"), "解析失败")
        with patch("smtplib.SMTP_SSL") as smtp:
            self.send(email_settings(), single(RunStatus.SUCCESS), (), [error])
        body = smtp.return_value.__enter__.return_value.send_message.call_args.args[0].get_content()
        self.assertIn("broken.json：解析失败", body)
