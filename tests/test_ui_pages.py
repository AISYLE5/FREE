from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from free_app.core.helpers import deep_copy
from free_app.services.task_completions import load_completions, mark_completed
from free_app.ui.completion_panel import CompletionPanel
from free_app.ui.main_page import MainPage
from free_app.ui.settings import SettingsDialog, create_embedded_dialog
from free_app.ui.task_manager import TaskManagerPage
from PySide6.QtCore import (
    QEvent,
    QPointF,
    Qt,
)
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget

from tests.helpers import PROJECT_ROOT, make_task


def qt_application() -> QApplication:
    return QApplication.instance() or QApplication([])


class MainPageTests(unittest.TestCase):
    def test_task_rows_follow_display_order_without_rescanning(self) -> None:
        qt_application()
        page = MainPage(make_adb=MagicMock())
        self.addCleanup(page.deleteLater)
        page.tasks = [make_task("a"), make_task("b"), make_task("c")]
        page.task_by_id = {task.id: task for task in page.tasks}
        items = page.task_list
        with patch.object(items, "item", wraps=items.item) as read_row:
            page.populate_tasks(select_first=True)
            read_row.assert_not_called()
            self.assertEqual(page.selected_task(), page.tasks[0])
            items.insertItem(0, items.takeItem(2))
            page.task_states["c"] = "running"
            page.update_all_task_items()
            self.assertEqual(read_row.call_count, len(page.tasks))
        self.assertTrue(items.item(0).text().startswith("01  任务 c\n运行中"))
        self.assertTrue(items.item(1).text().startswith("02  任务 a\n待执行"))
        page.task_states["c"] = "success"
        page.update_task_item("c")
        self.assertTrue(items.item(0).text().startswith("01  任务 c\n已完成"))


class PageTestCase(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        config = self.base / "config"
        config.mkdir()
        shutil.copy2(
            PROJECT_ROOT / "config" / "settings.example.json",
            config / "settings.json",
        )
        shutil.copytree(PROJECT_ROOT / "config" / "tasks", config / "tasks")
        actions = PROJECT_ROOT / "config" / "actions"
        if actions.exists():
            shutil.copytree(actions, config / "actions")
        self.settings_path = config / "settings.json"

    def make_dialog(self) -> SettingsDialog:
        dialog = SettingsDialog(
            self.settings_path, base_directory=self.base, embedded=True
        )
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.shutdown_downloads)
        return dialog


class SettingsDialogTests(PageTestCase):
    def test_values_round_trip_through_save(self) -> None:
        dialog = self.make_dialog()
        dialog.auto_start_mumu.setCurrentIndex(
            dialog.auto_start_mumu.findData(False)
        )
        dialog.max_log_files_edit.setText("42")
        self.assertTrue(dialog.has_unsaved_changes())
        dialog._save()
        saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertIs(saved["auto_start_mumu"], False)
        self.assertEqual(saved["max_log_files"], 42)
        self.assertFalse(dialog.has_unsaved_changes())

    def test_saving_writes_only_native_fields(self) -> None:
        dialog = self.make_dialog()
        dialog._save()
        saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertNotIn("zzz", saved)
        self.assertIn("email_notification", saved)
        self.assertNotIn("sender", saved["email_notification"])

    def test_discard_confirmation_is_skipped_when_untouched(self) -> None:
        dialog = self.make_dialog()
        with patch("free_app.ui.settings.confirm_dialog") as confirm:
            dialog.reject()
        confirm.assert_not_called()

    def test_dirty_dialog_asks_before_discarding(self) -> None:
        dialog = self.make_dialog()
        dialog.max_log_files_edit.setText("7")
        with patch("free_app.ui.settings.confirm_dialog", return_value=False) as confirm:
            dialog.reject()
        confirm.assert_called_once()
        self.assertTrue(dialog.has_unsaved_changes())
        with patch("free_app.ui.settings.confirm_dialog", return_value=True):
            dialog.reject()
        self.assertTrue(dialog._discard_confirmed)

    def test_security_switch_only_rewrites_the_untouched_default_port(self) -> None:
        dialog = self.make_dialog()
        dialog.smtp_security.setCurrentIndex(
            dialog.smtp_security.findData("starttls")
        )
        self.assertEqual(dialog.smtp_port.text(), "587")
        dialog.smtp_port.setText("2525")
        dialog.smtp_security.setCurrentIndex(dialog.smtp_security.findData("ssl"))
        self.assertEqual(dialog.smtp_port.text(), "2525")

    def test_navigation_merges_execution_and_completion_pages(self) -> None:
        dialog = self.make_dialog()
        self.assertEqual(dialog.stack.count(), 4)
        nav = dialog.findChild(QListWidget, "settingsNav")
        self.assertIsNotNone(nav)
        self.assertEqual(nav.count(), 4)
        self.assertIn("任务执行", [nav.item(row).text() for row in range(nav.count())])

    def test_execution_count_rows_follow_the_task_list(self) -> None:
        dialog = self.make_dialog()
        combos = dialog.completion_panel.execution_combos
        self.assertEqual(len(combos), len(dialog.tasks))
        task_id, combo = next(iter(combos.items()))
        combo.setValue(3)
        self.assertTrue(dialog.has_unsaved_changes())
        dialog._save()
        saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["task_execution_counts"][task_id], 3)

    def test_embedded_dialog_is_a_widget(self) -> None:
        from PySide6.QtWidgets import QWidget

        dialog = create_embedded_dialog(self.settings_path, QWidget(), self.base)
        self.addCleanup(dialog.shutdown_downloads)
        self.assertTrue(dialog.embedded)
        self.assertIsNotNone(dialog.ocr_panel)
        self.assertIsNotNone(dialog.completion_panel)

    def test_rebuilding_instance_options_does_not_count_as_an_edit(self) -> None:
        # clear()/addItem() 会发 currentIndexChanged；若不屏蔽信号，只是打开
        # 设置页就会排队一次自动保存，把回落到 0 的实例编号写进磁盘。
        dialog = self.make_dialog()
        dialog._autosave_timer.stop()
        expected = int(dialog.settings.get("mumu_vm_index", 0))
        dialog._apply_mumu_instances({})
        self.assertFalse(dialog._autosave_timer.isActive())
        self.assertFalse(dialog.has_unsaved_changes())
        self.assertEqual(dialog.settings.get("mumu_vm_index", 0), expected)

    def test_execution_count_edit_is_autosaved_after_rows_are_rebuilt(self) -> None:
        # 每次打开设置页 refresh_values() 都会重建「任务执行」的行，下拉框
        # 一并换新；重建后若没重新挂接自动保存，改执行次数既不落盘也不清脏标记，
        # 点「返回」就会误报「设置尚未保存」。
        dialog = self.make_dialog()
        dialog.refresh_values()
        combo = dialog.completion_panel.execution_combos[next(iter(dialog.tasks)).id]
        combo.setValue(0)
        self.assertTrue(dialog._autosave_timer.isActive())
        dialog._autosave_timer.stop()
        dialog._autosave()
        self.assertFalse(dialog.has_unsaved_changes())
        saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["task_execution_counts"][next(iter(dialog.tasks)).id], 0)

    def test_discarding_changes_cancels_the_pending_autosave(self) -> None:
        # 防抖 600ms 内就点「返回」并选择放弃，改动不能被那次挂起的保存写盘。
        dialog = self.make_dialog()
        dialog.refresh_values()
        task_id = next(iter(dialog.tasks)).id
        dialog.completion_panel.execution_combos[task_id].setValue(0)
        before = json.loads(self.settings_path.read_text(encoding="utf-8"))
        with patch("free_app.ui.settings.confirm_dialog", return_value=True):
            dialog.reject()
        self.assertFalse(dialog._autosave_timer.isActive())
        QTest.qWait(800)
        after = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(
            before.get("task_execution_counts", {}), after.get("task_execution_counts", {})
        )

    def test_clear_output_files_confirms_first(self) -> None:
        dialog = self.make_dialog()
        logs = self.base / "logs"
        logs.mkdir()
        (logs / "old.log").write_text("x", encoding="utf-8")
        with patch("free_app.ui.settings.confirm_dialog", return_value=False) as confirm, patch(
            "free_app.ui.settings.clear_output_files"
        ) as clear:
            dialog._clear_output_files("logs")
        confirm.assert_called_once()
        clear.assert_not_called()


class CompletionPanelTests(PageTestCase):
    def make_panel(self) -> CompletionPanel:
        panel = CompletionPanel(self.settings_path, list)
        self.addCleanup(panel.deleteLater)
        return panel

    def test_rows_are_built_for_every_task(self) -> None:
        from tests.helpers import make_task

        tasks = [make_task("a"), make_task("b")]
        panel = CompletionPanel(self.settings_path, lambda: tasks)
        self.addCleanup(panel.deleteLater)
        panel.refresh_rows()
        self.assertEqual(sorted(panel.rows), ["a", "b"])

    def test_today_and_stale_records_are_distinguished(self) -> None:
        from tests.helpers import make_task

        tasks = [make_task("today"), make_task("old")]
        path = self.settings_path.with_name("task_completions.json")
        mark_completed(path, "today", datetime.now())
        mark_completed(path, "old", datetime(2020, 1, 1, 8, 0, 0))
        panel = CompletionPanel(self.settings_path, lambda: tasks)
        self.addCleanup(panel.deleteLater)
        panel.refresh_rows()
        today_text = panel.rows["today"][0].text()
        # 只显示完成时刻（MM-DD HH:MM），不带「今日 / 未完成」等前缀。
        self.assertRegex(today_text, r"^\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(panel.rows["old"][0].text(), "01-01 08:00")

    def test_reset_one_requires_confirmation(self) -> None:
        from tests.helpers import make_task

        tasks = [make_task("a")]
        path = self.settings_path.with_name("task_completions.json")
        mark_completed(path, "a", datetime.now())
        panel = CompletionPanel(self.settings_path, lambda: tasks)
        self.addCleanup(panel.deleteLater)
        panel.refresh_rows()
        with patch("free_app.ui.completion_panel.confirm_dialog", return_value=False):
            panel.reset_one("a")
        self.assertIn("a", load_completions(path))
        with patch("free_app.ui.completion_panel.confirm_dialog", return_value=True):
            panel.reset_one("a")
        self.assertNotIn("a", load_completions(path))

    def test_reset_all_clears_every_record(self) -> None:
        from tests.helpers import make_task

        tasks = [make_task("a"), make_task("b")]
        path = self.settings_path.with_name("task_completions.json")
        mark_completed(path, "a")
        mark_completed(path, "b")
        panel = CompletionPanel(self.settings_path, lambda: tasks)
        self.addCleanup(panel.deleteLater)
        panel.refresh_rows()
        with patch("free_app.ui.completion_panel.confirm_dialog", return_value=True):
            panel.reset_all()
        self.assertEqual(load_completions(path), {})

    def test_write_failures_are_reported_without_raising(self) -> None:
        from tests.helpers import make_task

        tasks = [make_task("a")]
        panel = CompletionPanel(self.settings_path, lambda: tasks)
        self.addCleanup(panel.deleteLater)
        panel.refresh_rows()
        with patch(
            "free_app.ui.completion_panel.reset_completion", side_effect=OSError("readonly")
        ), patch("free_app.ui.completion_panel.confirm_dialog", return_value=True), patch(
            "free_app.ui.completion_panel.QMessageBox.warning"
        ) as warning:
            panel.reset_one("a")
        warning.assert_called_once()


class TaskManagerPageTests(PageTestCase):
    def make_page(self) -> TaskManagerPage:
        page = TaskManagerPage(self.settings_path, self.base, lambda: None)
        self.addCleanup(page.shutdown)
        self.addCleanup(page.deleteLater)
        return page

    def test_widget_is_created_lazily(self) -> None:
        page = self.make_page()
        self.assertIsNone(page.widget)
        self.assertIsNotNone(page.ensure_widget())
        self.assertIs(page.widget, page.ensure_widget())

    def test_task_list_loads_project_tasks(self) -> None:
        page = self.make_page()
        page.preload()
        self.assertGreater(page.widget.task_list.count(), 0)

    def test_editor_follows_the_active_tab(self) -> None:
        page = self.make_page()
        page.preload()
        widget = page.widget
        self.assertEqual(widget.editor_stack.currentIndex(), 0)
        widget.left_tabs.setCurrentIndex(1)
        self.assertEqual(widget.editor_stack.currentIndex(), 1)
        widget.left_tabs.setCurrentIndex(0)
        self.assertEqual(widget.editor_stack.currentIndex(), 0)

    def test_dragging_across_the_tab_bar_switches_tabs(self) -> None:
        # 左栏列表按住拖动就能换选中行，分段条也要能拖动切换。
        page = self.make_page()
        page.preload()
        widget = page.widget
        bar = widget.left_tabs.tabBar()
        target = bar.tabRect(1).center()
        QTest.mousePress(
            bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(0).center()
        )
        self.assertEqual(widget.left_tabs.currentIndex(), 0)
        QApplication.sendEvent(
            bar,
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(target),
                QPointF(bar.mapToGlobal(target)),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        # 拖动途中就该切换，而不是等到抬手才判定。
        self.assertEqual(widget.left_tabs.currentIndex(), 1)
        self.assertEqual(widget.editor_stack.currentIndex(), 1)
        QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=target)
        self.assertEqual(widget.left_tabs.currentIndex(), 1)

    def test_refreshing_the_inactive_list_keeps_the_editor(self) -> None:
        # 未激活的列表在刷新时也会自动选中首行，不能借此抢占右侧编辑区。
        page = self.make_page()
        page.preload()
        widget = page.widget
        widget.left_tabs.setCurrentIndex(1)
        widget._refresh_task_list()
        self.assertEqual(widget.editor_stack.currentIndex(), 1)

    def test_go_back_returns_false_without_an_editor(self) -> None:
        page = self.make_page()
        self.assertFalse(page.go_back())

    def test_back_from_an_untouched_new_action_does_not_validate(self) -> None:
        # 新建动作的表单会按规格填好默认值（点击 = UI/文本/精确）；基线必须取
        # 载入后的快照，否则「什么都没填就点返回」会被当成有改动并去提交，
        # 弹出「目标文本不能为空」。
        page = self.make_page()
        page.preload()
        widget = page.widget
        widget._new_task()
        widget._add_current()
        self.assertFalse(widget._embedded_editor_has_changes())
        with patch.object(
            widget.embedded_action_editor, "collect"
        ) as collect, patch(
            "free_app.ui.action_editor.QMessageBox.warning"
        ) as warning:
            self.assertTrue(widget.go_back())
        collect.assert_not_called()
        warning.assert_not_called()
        self.assertIsNot(
            widget.editor_stack.currentWidget(), widget.embedded_action_editor_panel
        )

    def test_back_from_an_edited_new_action_commits_it(self) -> None:
        page = self.make_page()
        page.preload()
        widget = page.widget
        widget._new_task()
        widget._add_current()
        widget.embedded_action_editor._field_widgets["texts"].setText("签到")
        self.assertTrue(widget._embedded_editor_has_changes())
        self.assertTrue(widget.go_back())
        self.assertEqual(widget._actions_buffer[-1]["texts"], ["签到"])

    def test_edits_are_persisted_without_asking(self) -> None:
        # 编辑由自动保存落盘，切换上下文与退出都不再询问"未保存"。
        page = self.make_page()
        page.preload()
        page.widget.task_name_edit.setText("changed")
        page.widget._autosave_now()
        saved = json.loads(
            (
                self.base
                / "config"
                / "tasks"
                / f"{page.widget._task_state.selected}.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(saved["name"], "changed")

    def test_saving_a_task_emits_tasks_changed(self) -> None:
        page = self.make_page()
        page.preload()
        emitted: list[int] = []
        page.tasks_changed.connect(lambda: emitted.append(1))
        with patch.object(page.widget, "_validate_task_actions", return_value=[]):
            page.widget.task_name_edit.setText("新的名字")
            self.assertTrue(page.widget._save_task())
        self.assertEqual(emitted, [1])

class OcrPanelTests(PageTestCase):
    def make_panel(self):
        from free_app.device.ocr.models import model_root
        from free_app.ui.ocr_panel import OcrModelPanel

        settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
        panel = OcrModelPanel(
            settings, model_root(settings, self.base), self.base
        )
        panel.bind(
            mumu_directory=lambda: "",
            cleanup_mode=lambda: "recycle",
            spawn=lambda *_args, **_kwargs: None,
            tasks=list,
        )
        self.addCleanup(panel.shutdown_downloads)
        self.addCleanup(panel.deleteLater)
        return panel

    def test_test_image_dialog_opens_in_the_screenshot_directory(self) -> None:
        panel = self.make_panel()
        with patch("free_app.ui.ocr_panel.QFileDialog.getOpenFileName") as dialog:
            dialog.return_value = ("", "")
            panel.capture_test_image()
        directory = dialog.call_args.args[2]
        self.assertEqual(Path(directory), self.base / "screenshots")
        self.assertTrue((self.base / "screenshots").is_dir())

    def test_every_catalog_model_has_a_row(self) -> None:
        from free_app.device.ocr.models import PP_OCR_MODELS

        panel = self.make_panel()
        self.assertEqual(sorted(panel.model_action), sorted(PP_OCR_MODELS))
        self.assertEqual(sorted(panel.model_radios), sorted(PP_OCR_MODELS))

    def test_missing_models_are_disabled_and_marked_undownloaded(self) -> None:
        panel = self.make_panel()
        statuses = panel.refresh_model_statuses()
        self.assertFalse(any(statuses.values()))
        self.assertFalse(panel.model_radios["PP-OCRv6_small_det"].isEnabled())
        self.assertEqual(panel.model_action["PP-OCRv6_small_det"].text(), "下载")

    def test_installed_models_are_enabled(self) -> None:
        from tests.test_ocr import make_model_directory

        make_model_directory(self.base / "models", "PP-OCRv6_small_det")
        panel = self.make_panel()
        panel.refresh_model_statuses()
        self.assertTrue(panel.model_radios["PP-OCRv6_small_det"].isEnabled())
        self.assertEqual(panel.model_action["PP-OCRv6_small_det"].text(), "删除")

    def test_feedback_label_is_hidden_until_there_is_a_message(self) -> None:
        panel = self.make_panel()
        self.assertTrue(panel.ocr_feedback_label.isHidden())
        panel.set_ocr_feedback("识别成功")
        self.assertEqual(panel.ocr_feedback_label.text(), "识别成功")
        self.assertFalse(panel.ocr_feedback_label.isHidden())
        panel.clear_ocr_feedback()
        self.assertEqual(panel.ocr_feedback_label.text(), "")

    def test_download_progress_updates_the_button_text(self) -> None:
        panel = self.make_panel()
        panel.on_download_progress("PP-OCRv6_small_det", 50, 100)
        self.assertEqual(panel.model_action["PP-OCRv6_small_det"].text(), "下载中 50%")
        panel.on_download_progress("PP-OCRv6_small_det", 1, 0)
        self.assertEqual(panel.model_action["PP-OCRv6_small_det"].text(), "下载中…")

    def test_cancel_marks_the_button_and_signals_the_worker(self) -> None:
        panel = self.make_panel()
        worker = MagicMock()
        panel.download_workers["PP-OCRv6_small_det"] = worker
        panel.cancel_download("PP-OCRv6_small_det")
        worker.cancel.assert_called_once()
        self.assertEqual(panel.model_action["PP-OCRv6_small_det"].text(), "取消中…")
        panel.cancel_download("PP-OCRv6_small_rec")

    def test_download_failure_is_reported(self) -> None:
        panel = self.make_panel()
        with patch("free_app.ui.ocr_panel.QMessageBox.warning") as warning:
            panel.on_download_failed("PP-OCRv6_small_det", "网络错误")
        warning.assert_called_once()
        self.assertIn("网络错误", warning.call_args.args[2])

    def test_delete_asks_for_confirmation_first(self) -> None:
        panel = self.make_panel()
        with patch("free_app.ui.ocr_panel.confirm_dialog", return_value=False) as confirm, patch(
            "free_app.ui.ocr_panel.delete_model"
        ) as remove:
            panel.delete_model("PP-OCRv6_small_det")
        confirm.assert_called_once()
        remove.assert_not_called()

    def test_delete_failures_are_reported(self) -> None:
        panel = self.make_panel()
        with patch("free_app.ui.ocr_panel.confirm_dialog", return_value=True), patch(
            "free_app.ui.ocr_panel.delete_model", side_effect=RuntimeError("busy")
        ), patch("free_app.ui.ocr_panel.QMessageBox.warning") as warning:
            panel.delete_model("PP-OCRv6_small_det")
        warning.assert_called_once()

    def test_ocr_test_requires_installed_models(self) -> None:
        panel = self.make_panel()
        with patch("free_app.ui.ocr_panel.QMessageBox.warning") as warning:
            panel.test_ocr()
        warning.assert_called_once()
        self.assertIn("模型未就绪", warning.call_args.args[1])

    def test_download_worker_maps_each_outcome_to_a_signal(self) -> None:
        from free_app.device.ocr.models import DownloadCancelled
        from free_app.ui.ocr_panel import ModelDownloadWorker

        worker = ModelDownloadWorker("PP-OCRv6_small_det", self.base / "models")
        events: list[tuple] = []
        worker.succeeded.connect(lambda name: events.append(("ok", name)))
        worker.failed.connect(lambda name, error: events.append(("fail", error)))
        worker.cancelled.connect(lambda name: events.append(("cancel", name)))
        with patch("free_app.ui.ocr_panel.download_model"):
            worker.run()
        with patch(
            "free_app.ui.ocr_panel.download_model", side_effect=DownloadCancelled("x")
        ):
            worker.run()
        with patch(
            "free_app.ui.ocr_panel.download_model", side_effect=RuntimeError("boom")
        ):
            worker.run()
        self.assertEqual(
            events,
            [
                ("ok", "PP-OCRv6_small_det"),
                ("cancel", "PP-OCRv6_small_det"),
                ("fail", "boom"),
            ],
        )

    def test_model_sections_switch_between_one_and_two_columns(self) -> None:
        panel = self.make_panel()
        threshold = panel._two_column_width()
        layout = panel._model_sections_layout

        def place(width: int) -> tuple[int, int]:
            panel.resize(width, 600)
            panel.relayout_model_sections()
            positions = [
                layout.getItemPosition(layout.indexOf(widget))[:2]
                for widget in panel._model_section_widgets
            ]
            return positions[0], positions[1]

        # 宽：两列并排（同一行、不同列）。
        first, second = place(threshold + 200)
        self.assertEqual(first[0], second[0])
        self.assertNotEqual(first[1], second[1])
        # 窄：上下堆叠（不同行、同一列）。
        first, second = place(threshold - 1)
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(first[1], second[1])

    def test_model_row_buttons_keep_one_width_in_every_state(self) -> None:
        """按钮文案在下载过程中变化，但宽度必须保持不变。

        宽度由样式表按 ``modelAction`` 属性夹死：QSS 的 min-width 会盖过
        setFixedWidth，所以只能写在样式里。
        """

        panel = self.make_panel()
        # 必须真的显示出来：隐藏时 Qt 不会布局子控件，按钮宽度恒等于
        # 面板宽度，断言会永远成立。
        panel.resize(992, 700)
        panel.show()
        self.addCleanup(panel.hide)
        QApplication.processEvents()
        panel.refresh_model_statuses()
        QApplication.processEvents()
        buttons = list(panel.model_action.values())
        self.assertTrue(all(button.property("modelAction") for button in buttons))

        widths = {button.width() for button in buttons}
        self.assertEqual(len(widths), 1, f"各行按钮宽度不一致: {widths}")

        expected = widths.pop()
        button = panel.model_action["PP-OCRv6_small_det"]
        # 最后一条是"会溢出"的文案：没有宽度锁定时它会把按钮撑宽。
        for text in (
            "下载",
            "下载中 57%",
            "下载中 100%",
            "取消中…",
            "删除",
            "正在下载模型文件…",
        ):
            with self.subTest(text=text):
                button.setText(text)
                # 不处理事件就不会重新布局，断言会永远成立。
                QApplication.processEvents()
                self.assertEqual(button.width(), expected)

    def test_model_size_labels_share_one_width(self) -> None:
        panel = self.make_panel()
        labels = [
            child
            for card in panel.model_cards.values()
            for child in card.children()
            if getattr(child, "objectName", lambda: "")() == "settingsModelSize"
        ]
        self.assertEqual(len(labels), len(panel.model_cards))
        self.assertEqual(len({label.width() for label in labels}), 1)

    def test_two_column_threshold_follows_the_widest_row(self) -> None:
        panel = self.make_panel()
        widest = max(
            widget.minimumSizeHint().width()
            for widget in panel._model_section_widgets
        )
        spacing = panel._model_sections_layout.horizontalSpacing()
        self.assertEqual(panel._two_column_width(), widest * 2 + spacing)


class ComboPopupTests(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()

    def test_popup_lists_every_item_and_accepts_selection(self) -> None:
        from free_app.ui.widgets import SettingsComboBox

        combo = SettingsComboBox()
        self.addCleanup(combo.deleteLater)
        combo.addItems(["a", "b", "c"])
        combo.showPopup()
        self.assertIsNotNone(combo._settings_popup)
        popup = combo._settings_popup
        self.assertEqual(popup.width(), combo.width())
        combo.hidePopup()
        self.assertIsNone(combo._settings_popup)

    def test_long_lists_scroll(self) -> None:
        from free_app.ui.widgets import SettingsComboBox

        combo = SettingsComboBox()
        self.addCleanup(combo.deleteLater)
        combo.addItems([str(index) for index in range(15)])
        combo.showPopup()
        popup = combo._settings_popup
        self.assertEqual(popup.height(), 360)
        combo.hidePopup()

    def test_accepting_an_item_updates_the_index(self) -> None:
        from free_app.ui.widgets import SettingsComboBox
        from PySide6.QtWidgets import QListWidgetItem

        combo = SettingsComboBox()
        self.addCleanup(combo.deleteLater)
        combo.addItems(["a", "b"])
        item = QListWidgetItem("b")
        item.setData(Qt.ItemDataRole.UserRole, 1)
        seen: list[int] = []
        combo.activated.connect(seen.append)
        combo._accept_popup_item(item)
        self.assertEqual(combo.currentIndex(), 1)
        self.assertEqual(seen, [1])

class TaskManagerEditingTests(PageTestCase):
    def make_widget(self):
        page = TaskManagerPage(self.settings_path, self.base, lambda: None)
        self.addCleanup(page.shutdown)
        self.addCleanup(page.deleteLater)
        page.preload()
        widget = page.widget
        patcher = patch("free_app.ui.task_manager.QMessageBox")
        patcher.start()
        self.addCleanup(patcher.stop)
        return widget

    def tasks_directory(self) -> Path:
        return self.base / "config" / "tasks"

    def test_new_task_is_written_to_the_tasks_directory(self) -> None:
        widget = self.make_widget()
        widget._begin_create_entry(widget._task_panel)
        widget.task_id_edit.setText("brand_new")
        widget.task_name_edit.setText("新任务")
        widget.task_package_edit.setText("demo.package")
        widget._actions_buffer = [{"type": "back"}]
        with patch.object(widget, "_validate_task_actions", return_value=[]):
            self.assertTrue(widget._save_task())
        saved = json.loads(
            (self.tasks_directory() / "brand_new.json").read_text(encoding="utf-8")
        )
        self.assertEqual(saved["id"], "brand_new")
        self.assertEqual(saved["actions"], [{"type": "back"}])

    def test_invalid_ids_and_missing_fields_are_rejected(self) -> None:
        widget = self.make_widget()
        widget._begin_create_entry(widget._task_panel)
        widget.task_id_edit.setText("-bad")
        widget.task_name_edit.setText("名字")
        widget.task_package_edit.setText("pkg")
        widget._actions_buffer = [{"type": "back"}]
        self.assertFalse(widget._save_task())
        widget.task_id_edit.setText("good")
        widget.task_name_edit.setText("")
        self.assertFalse(widget._save_task())
        widget.task_name_edit.setText("名字")
        widget.task_package_edit.setText("")
        self.assertFalse(widget._save_task())
        widget.task_package_edit.setText("pkg")
        widget._actions_buffer = []
        self.assertFalse(widget._save_task())

    def test_existing_ids_are_not_overwritten_by_a_new_task(self) -> None:
        widget = self.make_widget()
        existing = next(iter(widget._tasks))
        widget._begin_create_entry(widget._task_panel)
        widget.task_id_edit.setText(existing)
        widget.task_name_edit.setText("重复")
        widget.task_package_edit.setText("pkg")
        widget._actions_buffer = [{"type": "back"}]
        self.assertFalse(widget._save_task())

    def test_validation_errors_block_saving(self) -> None:
        widget = self.make_widget()
        widget._begin_create_entry(widget._task_panel)
        widget.task_id_edit.setText("valid_id")
        widget.task_name_edit.setText("名字")
        widget.task_package_edit.setText("pkg")
        widget._actions_buffer = [{"type": "back"}]
        with patch.object(
            widget, "_validate_task_actions", return_value=["动作无效"]
        ):
            self.assertFalse(widget._save_task())
        self.assertFalse((self.tasks_directory() / "valid_id.json").exists())

    def test_renaming_a_compound_rewrites_branch_references(self) -> None:
        widget = self.make_widget()
        actions = self.base / "config" / "actions"
        (actions / "claim.json").write_text(
            json.dumps({"name": "claim", "steps": [{"type": "back"}]}),
            encoding="utf-8",
        )
        (actions / "flow.json").write_text(
            json.dumps(
                {
                    "name": "flow",
                    "steps": [
                        {
                            "type": "branch",
                            "texts": ["a"],
                            "cases": [{"equals": "a", "then": "claim"}],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        widget.reload()
        renamed = deep_copy(widget._compound_library["claim"])
        renamed["name"] = "claim2"
        self.assertTrue(widget._save_compound(renamed, previous_name="claim"))
        saved = json.loads((actions / "flow.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"][0]["cases"][0]["then"], "claim2")
        self.assertFalse((actions / "claim.json").exists())

    def test_duplicate_task_appends_a_copy_suffix(self) -> None:
        widget = self.make_widget()
        source = next(iter(widget._tasks))
        widget._task_state.selected = source
        widget._duplicate_task()
        self.assertIn(f"{source}_copy", widget._tasks)

    def test_delete_task_recycles_the_file_and_updates_the_order(self) -> None:
        widget = self.make_widget()
        task_id = next(iter(widget._tasks))
        widget._task_state.selected = task_id
        path = self.tasks_directory() / f"{task_id}.json"
        self.assertTrue(path.exists())
        with patch(
            "free_app.ui.task_manager.confirm_dialog", return_value=True
        ), patch("free_app.ui.task_manager.remove_path") as remove:
            widget._delete_task()
        remove.assert_called_once()
        self.assertNotIn(task_id, widget._tasks)

    def test_cancelled_deletion_keeps_the_task(self) -> None:
        widget = self.make_widget()
        task_id = next(iter(widget._tasks))
        widget._task_state.selected = task_id
        with patch(
            "free_app.ui.task_manager.confirm_dialog", return_value=False
        ):
            widget._delete_task()
        self.assertIn(task_id, widget._tasks)

    def test_validation_reports_unknown_types_and_bad_parameters(self) -> None:
        widget = self.make_widget()
        errors = widget._validate_task_actions(
            [
                {"type": "nope"},
                {"type": "click", "locate": "bogus"},
                {"type": "compound", "name": "missing_compound"},
                {"type": "back"},
            ]
        )
        self.assertTrue(any("nope" in error for error in errors))
        self.assertTrue(any("locate" in error for error in errors))
        self.assertTrue(any("missing_compound" in error for error in errors))
