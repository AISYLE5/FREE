from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from free_app.ui.run_log import RunLogWriter


class RunLogBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = QApplication.instance() or QApplication([])
        self.view = QPlainTextEdit()
        self.addCleanup(self.view.deleteLater)
        self.writer = RunLogWriter(self.view)

    def test_timer_renders_the_whole_batch_once_then_stops(self) -> None:
        changes = QSignalSpy(self.view.textChanged)
        self.writer.append("[12:00:00] 第一行\n续行")
        self.writer.append("[12:00:01] 第二行")
        self.assertTrue(changes.wait(1000))
        self.assertEqual(changes.count(), 1)
        self.assertEqual(
            self.view.toPlainText(), "[12:00:00] 第一行\\n续行\n[12:00:01] 第二行"
        )
        self.assertFalse(self.writer._timer.isActive())

        self.writer.append("[12:00:02] 第三行")
        self.assertTrue(self.writer._timer.isActive())
        self.writer.flush()
        self.assertFalse(self.writer._timer.isActive())
        self.assertEqual(changes.count(), 2)
        self.assertTrue(self.view.toPlainText().endswith("\n[12:00:02] 第三行"))

    def test_open_file_excludes_pending_messages_from_before_the_run(self) -> None:
        self.writer.append("[12:00:00] 设置已保存")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.log"
            self.writer.open_file(path)
            self.writer.append("[12:00:01] 开始")
            self.writer.append("[12:00:02] 完成")
            self.writer.close_file()
            expected = "[12:00:01] 开始\n[12:00:02] 完成"
            self.assertEqual(path.read_text(encoding="utf-8"), expected + "\n")
        self.assertEqual(self.view.toPlainText(), "[12:00:00] 设置已保存\n" + expected)
