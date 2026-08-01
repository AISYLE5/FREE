from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from free_app.device import mumu as mumu_module
from free_app.device.adb import AdbError, Device
from free_app.device.mumu import (
    MuMuController,
    MuMuError,
    MuMuStopRequested,
    adb_candidates,
    cli_candidates,
    connect_to_running_mumu,
    mumu_adb_address,
    mumu_cli_path,
    prepare_device,
    resolve_adb_path,
    shutdown_mumu,
    shutdown_mumu_app,
)

from tests.helpers import sanitized_settings


def completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class FakeController:
    """替身控制器：按脚本返回实例信息，并记录控制命令。"""

    def __init__(self, states: list[dict] | None = None, error: Exception | None = None):
        self.states = list(states or [])
        self.error = error
        self.calls: list[str] = []
        self.instances: dict[int, str] = {}
        # prepare_device 会把 CLI 路径写进日志，替身也要有这一项。
        self.executable = Path("mumu-cli.exe")

    def instance_info(self, vmindex: str) -> dict:
        self.calls.append(f"info:{vmindex}")
        if self.error is not None:
            raise self.error
        if len(self.states) > 1:
            return self.states.pop(0)
        return self.states[0]

    def list_instances(self) -> dict[int, str]:
        return self.instances

    def launch(self, vmindex: str) -> str:
        self.calls.append(f"launch:{vmindex}")
        return ""

    def shutdown(self, vmindex: str) -> str:
        self.calls.append(f"shutdown:{vmindex}")
        return ""

    def close_main(self) -> str:
        self.calls.append("close_main")
        return ""


class FakeStopEvent:
    """停止标志 + 可控时钟：``wait`` 只推进时钟，不真的睡。"""

    def __init__(self, clock: list[float]):
        self.clock = clock
        self._set = False

    def is_set(self) -> bool:
        return self._set

    def set(self) -> None:
        self._set = True

    def wait(self, seconds: float) -> bool:
        self.clock[0] += max(0.0, float(seconds))
        return self._set


class FakeAdbForMuMu:
    def __init__(self, devices: list[Device] | None = None):
        self.devices = devices or []
        self.connected: list[str] = []
        self.serial: str | None = None
        self.device_list_error: Exception | None = None

    def connect(self, address: str) -> str:
        self.connected.append(address)
        return "connected"

    def list_devices(self) -> list[Device]:
        if self.device_list_error is not None:
            raise self.device_list_error
        return self.devices


class ControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.executable = Path(directory.name) / "mumu-cli.exe"
        self.executable.write_bytes(b"")

    def test_instance_info_parses_json(self) -> None:
        controller = MuMuController(self.executable)
        with patch("free_app.device.mumu.subprocess.run") as run:
            run.return_value = completed(json.dumps({"adb_port": 16416}))
            self.assertEqual(controller.instance_info("0")["adb_port"], 16416)
        self.assertEqual(run.call_args.args[0][1:], ["info", "--vmindex", "0"])

    def test_invalid_json_and_non_objects_are_rejected(self) -> None:
        controller = MuMuController(self.executable)
        for payload in ("not json", "[]"):
            with self.subTest(payload=payload):
                with patch("free_app.device.mumu.subprocess.run") as run:
                    run.return_value = completed(payload)
                    with self.assertRaises(MuMuError):
                        controller.instance_info("0")

    def test_nonzero_exit_and_timeout_are_errors(self) -> None:
        controller = MuMuController(self.executable)
        with patch("free_app.device.mumu.subprocess.run") as run:
            run.return_value = completed(stderr="nope", returncode=1)
            with self.assertRaisesRegex(MuMuError, "nope"):
                controller.launch("0")
            run.side_effect = subprocess.TimeoutExpired(cmd="cli", timeout=1)
            with self.assertRaisesRegex(MuMuError, "命令超时"):
                controller.launch("0")

    def test_missing_executable_is_rejected(self) -> None:
        controller = MuMuController(self.executable.parent / "missing.exe")
        with self.assertRaisesRegex(MuMuError, "找不到 MuMu CLI"):
            controller.close_main()

    def test_qt_environment_is_stripped_from_the_child(self) -> None:
        controller = MuMuController(self.executable)
        with patch.dict("os.environ", {"QT_QPA_PLATFORM": "offscreen", "KEEP": "1"}), patch(
            "free_app.device.mumu.subprocess.run"
        ) as run:
            run.return_value = completed("")
            controller.shutdown("1")
        environment = run.call_args.kwargs["env"]
        self.assertNotIn("QT_QPA_PLATFORM", environment)
        self.assertEqual(environment["KEEP"], "1")

    def test_instance_listing_skips_unparsable_keys(self) -> None:
        controller = MuMuController(self.executable)
        payload = {"0": {"name": "主实例"}, "1": {}, "x": {"name": "坏键"}}
        with patch("free_app.device.mumu.subprocess.run") as run:
            run.return_value = completed(json.dumps(payload))
            self.assertEqual(controller.list_instances(), {0: "主实例", 1: "1"})
            self.assertEqual(run.call_args.kwargs["timeout"], 3.0)


class PathResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_candidates_cover_the_known_layouts(self) -> None:
        self.assertEqual(
            [path.relative_to(self.folder).as_posix() for path in adb_candidates(self.folder)],
            ["nx_main/adb.exe", "shell/adb.exe", "adb.exe"],
        )
        self.assertEqual(
            [path.relative_to(self.folder).as_posix() for path in cli_candidates(self.folder)],
            ["nx_main/mumu-cli.exe", "mumu-cli.exe"],
        )

    def test_configured_paths_win(self) -> None:
        (self.folder / "custom.exe").write_bytes(b"")
        (self.folder / "cli.exe").write_bytes(b"")
        settings = sanitized_settings(
            {"adb_path": str(self.folder / "custom.exe"), "mumu_cli_path": str(self.folder / "cli.exe")}
        )
        self.assertEqual(resolve_adb_path(settings), self.folder / "custom.exe")
        self.assertEqual(mumu_cli_path(settings), self.folder / "cli.exe")

    def test_existing_layout_beats_the_default_install(self) -> None:
        (self.folder / "nx_main").mkdir()
        (self.folder / "nx_main" / "adb.exe").write_bytes(b"")
        settings = sanitized_settings({"mumu_directory": str(self.folder)})
        self.assertEqual(resolve_adb_path(settings), self.folder / "nx_main" / "adb.exe")

    def test_unresolvable_paths_ask_the_user_to_configure(self) -> None:
        # 程序不猜 MuMu 装在哪里：解析不到就报错，让用户去设置里选目录。
        settings = sanitized_settings({"mumu_directory": str(self.folder / "gone")})
        with self.assertRaisesRegex(MuMuError, "选择 MuMu 安装目录"):
            resolve_adb_path(settings)
        with self.assertRaisesRegex(MuMuError, "选择 MuMu 安装目录"):
            mumu_cli_path(settings)

    def test_configured_folder_is_searched_before_failing(self) -> None:
        (self.folder / "shell").mkdir()
        (self.folder / "shell" / "adb.exe").write_bytes(b"")
        settings = sanitized_settings({"mumu_directory": str(self.folder)})
        self.assertEqual(
            resolve_adb_path(settings), self.folder / "shell" / "adb.exe"
        )

    def test_adb_address_is_built_from_host_and_port(self) -> None:
        self.assertEqual(
            mumu_adb_address({"adb_port": 16416}), "127.0.0.1:16416"
        )
        self.assertEqual(
            mumu_adb_address({"adb_port": 1, "adb_host_ip": "10.0.0.2"}), "10.0.0.2:1"
        )
        self.assertIsNone(mumu_adb_address({}))
        self.assertIsNone(mumu_adb_address({"adb_port": 1, "adb_host_ip": 5}))


class PrepareDeviceTests(unittest.TestCase):
    def setUp(self) -> None:
        # 超时与轮询间隔在清洗层被固定为 30s/3s，这里用可控时钟
        # 与假停止标志推进时间，测试不会真的等待。
        self.clock = [0.0]
        patcher = patch(
            "free_app.device.mumu.time.monotonic",
            side_effect=lambda: self.clock[0],
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stop_event = FakeStopEvent(self.clock)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cli_directory = Path(directory.name)

    def make_settings(self, **overrides) -> dict:
        # 准备流程会用到 CLI 路径，给一份指向真实文件的配置。
        cli = self.cli_directory / "mumu-cli.exe"
        cli.parent.mkdir(parents=True, exist_ok=True)
        cli.write_bytes(b"")
        overrides.setdefault("mumu_cli_path", str(cli))
        return sanitized_settings(overrides)

    def prepare(self, adb, settings, logs=None) -> object:
        return prepare_device(
            adb, settings, logs.append if logs is not None else None,
            stop_event=self.stop_event,
        )

    def test_running_instance_is_connected_without_launching(self) -> None:
        controller = FakeController([{"is_process_started": True, "is_android_started": True, "adb_port": 16416}])
        adb = FakeAdbForMuMu([Device("127.0.0.1:16416", "device")])
        logs: list[str] = []
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            device = self.prepare(adb, self.make_settings(), logs)
        self.assertEqual(device.serial, "127.0.0.1:16416")
        self.assertEqual(adb.connected, ["127.0.0.1:16416"])
        self.assertEqual(adb.serial, "127.0.0.1:16416")
        self.assertNotIn("launch:0", controller.calls)

    def test_stopped_instance_is_launched_when_auto_start_is_on(self) -> None:
        controller = FakeController(
            [
                {"is_process_started": False, "is_android_started": False},
                {"is_process_started": True, "is_android_started": True, "adb_port": 16416},
            ]
        )
        adb = FakeAdbForMuMu([Device("127.0.0.1:16416", "device")])
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            self.prepare(adb, self.make_settings(auto_start_mumu=True))
        self.assertIn("launch:0", controller.calls)

    def test_auto_start_off_still_waits_for_a_dynamic_address(self) -> None:
        controller = FakeController(
            [
                {"is_process_started": False, "is_android_started": False},
                {"is_process_started": True, "is_android_started": True, "adb_port": 16416},
            ]
        )
        adb = FakeAdbForMuMu([Device("127.0.0.1:16416", "device")])
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            self.prepare(adb, self.make_settings(auto_start_mumu=False))
        self.assertNotIn("launch:0", controller.calls)

    def test_missing_address_times_out(self) -> None:
        controller = FakeController([{"is_process_started": True, "is_android_started": True}])
        adb = FakeAdbForMuMu([])
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            with self.assertRaisesRegex(AdbError, "动态 ADB 地址超时"):
                self.prepare(adb, self.make_settings())

    def test_offline_address_times_out(self) -> None:
        controller = FakeController([{"is_process_started": True, "adb_port": 16416}])
        adb = FakeAdbForMuMu([Device("127.0.0.1:16416", "offline")])
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            with self.assertRaisesRegex(AdbError, "等待 MuMu ADB 设备超时"):
                self.prepare(adb, self.make_settings())

    def test_stop_request_aborts_preparation(self) -> None:
        self.stop_event.set()
        with self.assertRaises(MuMuStopRequested):
            self.prepare(FakeAdbForMuMu(), self.make_settings())

    def test_instance_info_failures_are_logged_and_tolerated(self) -> None:
        class FlakyController(FakeController):
            """首次读取失败，之后恢复正常。"""

            def instance_info(self, vmindex: str) -> dict:
                self.calls.append(f"info:{vmindex}")
                if len(self.calls) == 1:
                    raise MuMuError("cli broken")
                return {"adb_port": 16416}

        controller = FlakyController()
        adb = FakeAdbForMuMu([Device("127.0.0.1:16416", "device")])
        logs: list[str] = []
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            self.assertEqual(self.prepare(adb, self.make_settings(), logs).serial, "127.0.0.1:16416")
        self.assertTrue(any("读取 MuMu 实例状态失败" in line for line in logs))

    def test_connect_to_running_instance_requires_a_ready_device(self) -> None:
        controller = FakeController([{"adb_port": 16416}])
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            adb = FakeAdbForMuMu([Device("127.0.0.1:16416", "device")])
            self.assertEqual(
                connect_to_running_mumu(adb, self.make_settings()).serial,
                "127.0.0.1:16416",
            )
            with self.assertRaisesRegex(AdbError, "未上线"):
                connect_to_running_mumu(FakeAdbForMuMu([]), self.make_settings())

    def test_connect_to_running_instance_requires_an_address(self) -> None:
        controller = FakeController([{"is_process_started": True}])
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            with self.assertRaisesRegex(AdbError, "未返回动态 ADB 地址"):
                connect_to_running_mumu(FakeAdbForMuMu(), self.make_settings())


class ShutdownTests(unittest.TestCase):
    def test_shutdown_is_disabled_by_default(self) -> None:
        self.assertFalse(shutdown_mumu(sanitized_settings()))
        self.assertFalse(shutdown_mumu_app(sanitized_settings()))

    def test_shutdown_waits_until_the_instance_stops(self) -> None:
        controller = FakeController(
            [
                {"is_process_started": True, "is_android_started": True},
                {"is_process_started": False, "is_android_started": False},
            ]
        )
        settings = sanitized_settings(
            {"close_mumu_after_run": True, "mumu_poll_interval_seconds": 0}
        )
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            self.assertTrue(shutdown_mumu(settings, sleep_function=lambda _s: None))
        self.assertIn("shutdown:0", controller.calls)

    def test_shutdown_reports_timeout_when_the_process_keeps_running(self) -> None:
        controller = FakeController([{"is_process_started": True}])
        settings = sanitized_settings(
            {"close_mumu_after_run": True, "mumu_poll_interval_seconds": 0}
        )
        logs: list[str] = []
        with patch.object(mumu_module, "_mumu_controller", return_value=controller), patch(
            "free_app.device.mumu.time.monotonic", side_effect=[0, 0, 0, 1000, 1001]
        ):
            self.assertFalse(shutdown_mumu(settings, logs.append, sleep_function=lambda _s: None))
        self.assertTrue(any("超时" in line for line in logs))

    def test_shutdown_errors_are_logged(self) -> None:
        settings = sanitized_settings({"close_mumu_after_run": True})
        logs: list[str] = []
        with patch.object(mumu_module, "_mumu_controller", side_effect=MuMuError("no cli")):
            self.assertFalse(shutdown_mumu(settings, logs.append))
        self.assertTrue(any("关闭 MuMu 实例失败" in line for line in logs))

    def test_close_main_skips_when_other_instances_run(self) -> None:
        controller = FakeController([{"is_process_started": True}])
        controller.instances = {0: "主", 1: "副"}
        settings = sanitized_settings({"close_mumu_app_after_run": True})
        logs: list[str] = []
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            self.assertFalse(shutdown_mumu_app(settings, logs.append))
        self.assertNotIn("close_main", controller.calls)
        self.assertTrue(any("跳过退出 MuMu 软件程序" in line for line in logs))

    def test_close_main_runs_when_only_our_instance_exists(self) -> None:
        controller = FakeController([{"is_process_started": True}])
        controller.instances = {0: "主"}
        settings = sanitized_settings({"close_mumu_app_after_run": True})
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            self.assertTrue(shutdown_mumu_app(settings))
        self.assertIn("close_main", controller.calls)

    def test_close_main_treats_unknown_states_as_running(self) -> None:
        controller = FakeController([{"is_process_started": True}])
        controller.instances = {0: "主", 2: "未知"}
        controller.error = MuMuError("cannot read")
        settings = sanitized_settings({"close_mumu_app_after_run": True})
        logs: list[str] = []
        with patch.object(mumu_module, "_mumu_controller", return_value=controller):
            self.assertFalse(shutdown_mumu_app(settings, logs.append))
        self.assertTrue(any("状态未知" in line for line in logs))

    def test_close_main_logs_failures(self) -> None:
        settings = sanitized_settings({"close_mumu_app_after_run": True})
        logs: list[str] = []
        with patch.object(mumu_module, "_mumu_controller", side_effect=MuMuError("no cli")):
            self.assertFalse(shutdown_mumu_app(settings, logs.append))
        self.assertTrue(any("退出 MuMu 软件程序失败" in line for line in logs))
