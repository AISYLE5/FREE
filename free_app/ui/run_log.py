"""运行日志：内存缓冲、批量刷新到日志视图，并同步写入本次运行的日志文件。"""

from __future__ import annotations

from pathlib import Path
from typing import TextIO

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QPlainTextEdit

from free_app.core.logging import format_log_line

# 批量刷新的间隔：任务运行期每个 ADB 命令会产生多行日志，
# 逐行 appendPlainText 会让 UI 线程每行都做一次布局与重绘。
FLUSH_INTERVAL_MS = 50

# 只有滚动条本来就接近底部时才跟随，避免用户上翻查看时被拉走。
FOLLOW_BOTTOM_THRESHOLD = 8


class RunLogWriter(QObject):
    """把日志行批量写进视图，并同步落盘到本次运行的日志文件。"""

    def __init__(self, view: QPlainTextEdit, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._view = view
        self._pending: list[str] = []
        self._file: TextIO | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(FLUSH_INTERVAL_MS)
        self._timer.timeout.connect(self.flush)

    def open_file(self, path: Path) -> None:
        """开始写入新的日志文件（已有文件先关闭）。"""

        self.close_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("w", encoding="utf-8")

    def close_file(self) -> None:
        """先刷新当前批次，避免仅供界面显示的日志混入下一个文件。"""

        self.flush()
        if self._file is not None:
            self._file.close()
            self._file = None

    @property
    def file_path(self) -> Path | None:
        """当前日志文件路径（未开文件时为 None）。"""

        if self._file is None:
            return None
        return Path(self._file.name)

    def append(self, message: str) -> None:
        """加入一行日志；首次加入时启动定时刷新。"""

        self._pending.append(format_log_line(message))
        if not self._timer.isActive():
            self._timer.start()

    def flush(self) -> None:
        """把缓冲内容一次性写进视图与文件。"""

        self._timer.stop()
        if not self._pending:
            return
        text = "\n".join(self._pending)
        self._pending.clear()
        scroll_bar = self._view.verticalScrollBar()
        follow_bottom = (
            scroll_bar.value() >= scroll_bar.maximum() - FOLLOW_BOTTOM_THRESHOLD
        )
        self._view.appendPlainText(text)
        if self._file is not None:
            self._file.write(text + "\n")
            self._file.flush()
        if follow_bottom:
            scroll_bar.setValue(scroll_bar.maximum())
