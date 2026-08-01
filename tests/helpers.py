"""测试共用的小工具：真实清洗的设置、任务工厂与假 ADB。"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from free_app.config import load_settings
from free_app.core.constants import SCREEN_DENSITY, SCREEN_HEIGHT, SCREEN_WIDTH
from free_app.core.models import Action, TaskDefinition
from free_app.device.adb import Device, ScreenInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_UI_XML = (
    "<hierarchy>"
    '<node text="领取" resource-id="com.demo:id/claim" class="android.widget.Button" '
    'clickable="true" enabled="true" visible-to-user="true" bounds="[10,20][110,80]" />'
    '<node text="" resource-id="com.demo:id/title" class="android.widget.TextView" '
    'clickable="false" enabled="true" visible-to-user="true" bounds="[0,0][200,40]" />'
    "</hierarchy>"
)


def sanitized_settings(
    overrides: dict[str, Any] | None = None, **extra: Any
) -> dict[str, Any]:
    """返回一份经过真实清洗的设置字典（键齐全、类型正确）。

    既可以传一个映射，也可以直接传关键字参数。
    """

    merged = dict(overrides or {})
    merged.update(extra)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "settings.json"
        path.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
        return load_settings(path)


def make_task(
    task_id: str = "demo",
    *,
    package: str = "demo.package",
    actions: list[Action] | None = None,
) -> TaskDefinition:
    """构造一个最小可用任务。"""

    return TaskDefinition(
        id=task_id,
        name=f"任务 {task_id}",
        package=package,
        actions=tuple(actions) if actions is not None else (Action("back", {}),),
    )


class FakeAdb:
    """引擎与 worker 用的假 ADB：记录调用，UI 树与前台包名可控。"""

    serial = "emulator-5556"

    def __init__(self) -> None:
        self.taps: list[tuple[int, int]] = []
        self.backs = 0
        self.swipes: list[tuple[int, int, int, int, int]] = []
        self.stopped: list[str] = []
        self.launched: list[str] = []
        self.dumps = 0
        self.ui_xml = DEFAULT_UI_XML
        self.dump_error: Exception | None = None
        self.screen = ScreenInfo(SCREEN_WIDTH, SCREEN_HEIGHT, SCREEN_DENSITY)
        self.foreground: str | None = None
        self.launch_sets_foreground = True
        self.screenshot_bytes = b"png-bytes"
        self.select_error: Exception | None = None

    def select_device(self, _preferred: str | None = None) -> Device:
        if self.select_error is not None:
            raise self.select_error
        return Device(self.serial, "device")

    def screen_info(self) -> ScreenInfo:
        return self.screen

    def current_package(self) -> str | None:
        return self.foreground

    def reconnect(self) -> bool:
        return True

    def dump_ui(self) -> str:
        self.dumps += 1
        if self.dump_error is not None:
            raise self.dump_error
        return self.ui_xml

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))

    def press_back(self) -> None:
        self.backs += 1

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.swipes.append((x1, y1, x2, y2, duration_ms))

    def force_stop(self, package: str) -> None:
        self.stopped.append(package)

    def launch(self, package: str) -> None:
        self.launched.append(package)
        if self.launch_sets_foreground:
            self.foreground = package

    def screenshot(self) -> bytes:
        return self.screenshot_bytes
