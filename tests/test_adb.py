from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from free_app.device.adb import AdbClient, AdbError, Device, ScreenInfo


def completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class AdbTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._directory = tempfile.TemporaryDirectory()
        self.executable = Path(self._directory.name) / "adb.exe"
        self.executable.write_bytes(b"")
        self.addCleanup(self._directory.cleanup)

    def make_client(self, **kwargs) -> AdbClient:
        return AdbClient(self.executable, serial="127.0.0.1:16416", **kwargs)


class RunTests(AdbTestCase):
    def test_command_is_built_with_device_serial_and_output_trimmed(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("  ok  \n")
            self.assertEqual(client.shell("wm", "size"), "ok")
        command = run.call_args.args[0]
        self.assertEqual(command, [str(self.executable), "-s", "127.0.0.1:16416", "shell", "wm", "size"])
        self.assertTrue(run.call_args.kwargs["capture_output"])

    def test_missing_executable_is_rejected_before_running(self) -> None:
        client = AdbClient(self.executable.parent / "missing.exe", serial="s")
        with patch("free_app.device.adb.subprocess.run") as run:
            with self.assertRaisesRegex(AdbError, "找不到 ADB"):
                client.list_devices()
        run.assert_not_called()

    def test_nonzero_exit_and_timeout_raise_adb_error(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed(stderr="boom", returncode=1)
            with self.assertRaisesRegex(AdbError, "boom"):
                client.shell("input", "tap", "1", "2")
            run.side_effect = subprocess.TimeoutExpired(cmd="adb", timeout=1)
            with self.assertRaisesRegex(AdbError, "命令超时"):
                client.shell("input", "tap", "1", "2")

    def test_check_false_returns_output_instead_of_raising(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed(stdout="noise", returncode=139)
            self.assertEqual(client.shell("sh", "-c", "true", check=False), "noise")

    def test_log_callback_failures_never_break_the_command(self) -> None:
        def boom(_message: str) -> None:
            raise RuntimeError("log broken")

        client = self.make_client(log_callback=boom)
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("ok")
            self.assertEqual(client.shell("wm", "size"), "ok")


class DeviceTests(AdbTestCase):
    def test_device_list_parses_states_and_skips_malformed_lines(self) -> None:
        client = self.make_client()
        output = (
            "List of devices attached\n"
            "127.0.0.1:16416\tdevice product:mumu model:MuMu\n"
            "127.0.0.1:16417\toffline\n"
            "garbage\n"
            "\tdevice"
        )
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed(output)
            devices = client.list_devices()
        self.assertEqual(
            devices,
            [
                Device("127.0.0.1:16416", "device", "product:mumu model:MuMu"),
                Device("127.0.0.1:16417", "offline"),
            ],
        )

    def test_select_device_requires_an_explicit_serial(self) -> None:
        client = AdbClient(self.executable)
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("List of devices attached\n127.0.0.1:1\tdevice")
            with self.assertRaisesRegex(AdbError, "未指定目标 ADB serial"):
                client.select_device()

    def test_offline_target_is_reported_and_never_replaced(self) -> None:
        client = self.make_client()
        output = "List of devices attached\n127.0.0.1:16416\toffline\n127.0.0.1:9999\tdevice"
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed(output)
            with self.assertRaisesRegex(AdbError, "当前状态为 offline"):
                client.select_device()

    def test_missing_target_lists_current_devices(self) -> None:
        client = AdbClient(self.executable, serial="1.2.3.4:5")
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("List of devices attached\n127.0.0.1:1\tdevice")
            with self.assertRaisesRegex(AdbError, "找不到目标 ADB 设备"):
                client.select_device()
            run.return_value = completed("List of devices attached")
            with self.assertRaisesRegex(AdbError, "没有设备"):
                client.select_device()

    def test_ready_device_is_selected_and_serial_updated(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("List of devices attached\n127.0.0.1:16416\tdevice")
            self.assertEqual(client.select_device().serial, "127.0.0.1:16416")

    def test_reconnect_only_applies_to_network_serials(self) -> None:
        local = AdbClient(self.executable, serial="emulator-5556")
        with patch("free_app.device.adb.subprocess.run") as run:
            self.assertFalse(local.reconnect())
            run.assert_not_called()
        network = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.side_effect = [
                completed("connected"),
                completed("List of devices attached\n127.0.0.1:16416\tdevice"),
            ]
            self.assertTrue(network.reconnect())
            run.side_effect = subprocess.TimeoutExpired(cmd="adb", timeout=1)
            self.assertFalse(network.reconnect())


class ScreenAndPackageTests(AdbTestCase):
    def test_screen_info_parses_mumu_size_and_density(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.side_effect = [
                completed("Physical size: 1080x1920\nOverride size: 720x1280"),
                completed("Physical density: 480\nOverride density: 320"),
            ]
            self.assertEqual(client.screen_info(), ScreenInfo(720, 1280, 320))

    def test_screen_info_rejects_unparseable_output(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.side_effect = [completed("nonsense"), completed("nonsense")]
            with self.assertRaisesRegex(AdbError, "无法解析模拟器规格"):
                client.screen_info()

    def test_current_package_prefers_window_dump_and_falls_back(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("  mCurrentFocus=Window{1 u0 com.demo.app/com.demo.Main}")
            self.assertEqual(client.current_package(), "com.demo.app")
            self.assertEqual(run.call_count, 1)
        with patch("free_app.device.adb.subprocess.run") as run:
            run.side_effect = [
                completed("nothing here"),
                completed("topResumedActivity=ActivityRecord{2 u0 com.demo.app/.Main t1}"),
            ]
            self.assertEqual(client.current_package(), "com.demo.app")
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("nothing here")
            self.assertIsNone(client.current_package())


class ActionCommandTests(AdbTestCase):
    def assert_command(self, client: AdbClient, call, expected: list[str]) -> None:
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed()
            call()
        self.assertEqual(run.call_args.args[0][3:], expected)

    def test_simple_commands_forward_arguments(self) -> None:
        client = self.make_client()
        self.assert_command(client, lambda: client.tap(1, 2), ["shell", "input", "tap", "1", "2"])
        self.assert_command(client, client.press_back, ["shell", "input", "keyevent", "KEYCODE_BACK"])
        self.assert_command(
            client,
            lambda: client.swipe(1, 2, 3, 4, 500),
            ["shell", "input", "swipe", "1", "2", "3", "4", "500"],
        )
        self.assert_command(
            client, lambda: client.force_stop("p"), ["shell", "am", "force-stop", "p"]
        )
        self.assert_command(
            client,
            lambda: client.launch("p"),
            [
                "shell",
                "monkey",
                "-p",
                "p",
                "-c",
                "android.intent.category.LAUNCHER",
                "1",
            ],
        )

    def test_connect_does_not_use_the_device_serial(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("connected to 127.0.0.1:16416")
            client.connect("127.0.0.1:16416")
        self.assertEqual(
            run.call_args.args[0][1:], ["connect", "127.0.0.1:16416"]
        )

    def test_screenshot_returns_bytes_and_reports_failures(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed(stdout=b"\x89PNG", returncode=0)
            self.assertEqual(client.screenshot(), b"\x89PNG")
        self.assertFalse(run.call_args.kwargs.get("text", False))
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed(stdout=b"", stderr=b"boom", returncode=1)
            with self.assertRaisesRegex(AdbError, "boom"):
                client.screenshot()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.side_effect = subprocess.TimeoutExpired(cmd="adb", timeout=1)
            with self.assertRaisesRegex(AdbError, "截图命令超时"):
                client.screenshot()

    def test_screenshot_requires_a_selected_device(self) -> None:
        client = AdbClient(self.executable)
        with self.assertRaisesRegex(AdbError, "尚未选择 ADB 设备"):
            client.screenshot()

    def test_dump_ui_uses_a_single_shell_script(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("<hierarchy><node /></hierarchy>")
            self.assertIn("<hierarchy", client.dump_ui())
        arguments = run.call_args.args[0][3:]
        self.assertEqual(arguments[:2], ["shell", "sh"])
        script = arguments[3]
        self.assertIn("uiautomator dump", script)
        self.assertIn("cat ", script)
        self.assertFalse(run.call_args.kwargs.get("check", True))

    def test_dump_ui_rejects_output_without_hierarchy(self) -> None:
        client = self.make_client()
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed("ERROR: could not get idle state.")
            with self.assertRaisesRegex(AdbError, "没有返回有效的 hierarchy"):
                client.dump_ui()
    def test_third_party_packages_are_listed_without_system_apps(self) -> None:
        client = self.make_client()
        output = (
            "package:com.demo.one\n"
            "package:com.demo.two\n"
            "package:com.demo.one\n"
            "garbage line\n"
            "package:\n"
        )
        with patch("free_app.device.adb.subprocess.run") as run:
            run.return_value = completed(output)
            packages = client.list_third_party_packages()
        self.assertEqual(packages, ["com.demo.one", "com.demo.two"])
        command = run.call_args.args[0]
        self.assertEqual(
            command[3:], ["shell", "pm", "list", "packages", "-3"]
        )
        self.assertFalse(run.call_args.kwargs.get("check", True))
