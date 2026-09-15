"""应用入口：唯一定义 ``main()`` / ``create_window()`` / ``default_base_directory()``。

这些不是界面职责，放在界面层会让「入口被 UI 模块绑定」，
所以单独成模块：``python main.py`` 与控制台脚本 ``free`` 都指向这里。
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Sequence
from pathlib import Path


def default_base_directory() -> Path:
    """返回基准目录：用户配置与运行产物都相对它解析。

    源码运行时是项目根目录；PyInstaller 打包后是 exe 所在目录
    （冻结环境的 ``__file__`` 指向解包临时目录，不能放用户数据）。
    """

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_directory() -> Path:
    """返回随应用打包的只读资源目录（源码运行时就是项目根目录）。"""

    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle)
    return Path(__file__).resolve().parent.parent


def bootstrap_user_data(base_directory: Path) -> None:
    """首次运行时把随应用分发的配置与任务库复制到用户目录。

    源码运行时资源就在项目里，什么也不用做；打包后资源在只读的
    ``_internal`` 里，而用户配置要落在 exe 旁边，因此这里复制一次。
    已存在的文件一律不覆盖，用户可以放心改。
    """

    source = bundled_directory()
    if source == base_directory:
        return

    for relative in ("config/settings.example.json", "config/tasks", "config/actions"):
        origin = source / relative
        target = base_directory / relative
        if not origin.exists() or target.exists():
            continue
        if origin.is_dir():
            shutil.copytree(origin, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origin, target)


def create_window(base_directory: Path):
    """构造主窗口（延迟导入，使 ``python -c "import free_app.app"`` 不需 Qt）。"""

    from free_app.ui.main_window import MainWindow

    return MainWindow(base_directory)


def main(argv: Sequence[str] | None = None) -> int:
    """GUI 入口：建 QApplication、设中文字体、显示主窗口。"""

    del argv  # 仅 GUI 入口；不解释命令行参数。
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    from free_app.ui.theme import FONT_FAMILY, FONT_SM

    base_directory = default_base_directory()
    bootstrap_user_data(base_directory)
    application = QApplication(sys.argv)
    application.setApplicationName("FREE")
    # 默认字号取设计令牌：列表行等未显式写 font-size 的控件据此渲染。
    base_font = QFont(FONT_FAMILY)
    base_font.setPixelSize(FONT_SM)
    application.setFont(base_font)
    window = create_window(base_directory)
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
