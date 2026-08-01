from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from free_app.core.helpers import LogCallback, noop_log, number_setting
from free_app.device.adb import AdbClient


def cleanup_apps(
    adb: AdbClient,
    settings: dict[str, Any],
    log_callback: LogCallback | None = None,
    sleep_function: Callable[[float], None] = time.sleep,
) -> None:
    """关闭模拟器里所有第三方 App，让下一个任务从干净状态开始。

    清理范围是 ``pm list packages -3`` 列出的全部用户安装应用：任务之间
    互相残留（QQ 分享页、上一个任务没退干净的 App）会顶住下一个任务的
    启动，逐个声明包名既容易漏也维护不动。系统包不在其列，避免误停
    模拟器自身的服务。
    """

    log = noop_log(log_callback)
    # 设置清洗层保证 cleanup_after_task 为布尔；此处直接信任。
    if not settings.get("cleanup_after_task", True):
        log("任务结束清理跳过：cleanup_after_task=False")
        return

    try:
        packages = adb.list_third_party_packages()
    except Exception as exc:
        # 列不出包名通常意味着 ADB 通道已经不可用，此时继续逐条
        # force-stop 只会再失败一遍。
        log(f"任务结束清理跳过：无法读取应用列表: {exc}")
        return
    if not packages:
        log("任务结束清理跳过：模拟器里没有第三方应用")
        return

    delay_seconds = number_setting(settings, "cleanup_delay_seconds", 5.0, minimum=0)
    if delay_seconds:
        log(f"任务结束，{delay_seconds:g} 秒后开始关闭 App 进程")
        sleep_function(delay_seconds)
    log(f"开始关闭 App 进程（{len(packages)} 个）: {', '.join(packages)}")
    stopped = 0
    for package in packages:
        try:
            adb.force_stop(package)
        except Exception as exc:
            log(f"关闭 App 进程失败: {package}: {exc}")
        else:
            stopped += 1
            log(f"已关闭 App 进程: {package}")
    log(f"清理完成：{stopped}/{len(packages)} 个 App 已关闭")
