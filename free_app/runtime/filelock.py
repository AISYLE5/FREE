"""平台级非阻塞文件锁原语（跨平台薄封装）。

锁语义只有一个要求：进程退出（含被强杀）时由操作系统释放，
这样崩溃后不会残留死锁。Windows 用 msvcrt.locking，其它平台用 fcntl.flock。

两个后端都用 importlib 按平台动态取得并标注为 Any：
Windows 上类型检查看不到 fcntl，非 Windows 上又看不到 msvcrt，
强行静态导入会让其中一侧永远报 attr-defined。
"""

from __future__ import annotations

import importlib
import sys
from typing import Any

# 单次加锁覆盖的字节数（msvcrt.locking 必须给出长度）。
_LOCK_BYTES = 1

_IS_WINDOWS = sys.platform == "win32"


def _backend() -> tuple[str, Any]:
    """返回后端名字与模块对象。"""

    if _IS_WINDOWS:
        return "msvcrt", importlib.import_module("msvcrt")
    return "fcntl", importlib.import_module("fcntl")


def lock_file(handle: int) -> None:
    """对已打开的 fd 加非阻塞独占锁；已被他人持有时抛 OSError。"""

    name, module = _backend()
    if name == "msvcrt":
        module.locking(handle, module.LK_NBLCK, _LOCK_BYTES)
    else:
        module.flock(handle, module.LOCK_EX | module.LOCK_NB)


def unlock_file(handle: int) -> None:
    """解除 lock_file 加的锁。"""

    name, module = _backend()
    if name == "msvcrt":
        module.locking(handle, module.LK_UNLCK, _LOCK_BYTES)
    else:
        module.flock(handle, module.LOCK_UN)
