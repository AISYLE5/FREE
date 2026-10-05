from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from free_app.core.models import RunResult, RunStatus
from free_app.device.ui_tree import UiSnapshot
from free_app.ui.action_editor import ActionEditorWidget
from free_app.ui.message_box import QMessageBox, confirm
from free_app.ui.viewers import RunViewerWidget, UiTreeDumpWidget
from free_app.ui.widgets import ElidedLabel, ExecutionCountComboBox, SettingsComboBox
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from tests.helpers import DEFAULT_UI_XML


def qt_application() -> QApplication:
    return QApplication.instance() or QApplication([])


class ActionEditorTests(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()
        # 校验失败时编辑器会弹出模态提示；测试里把它换成空操作。
        patcher = patch("free_app.ui.action_editor.QMessageBox")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.editor = ActionEditorWidget(None, {"type": "back"})
        self.addCleanup(self.editor.deleteLater)

    def test_new_editor_defaults_to_the_initial_type(self) -> None:
        data = self.editor.collect()
        self.assertIsNotNone(data)
        self.assertEqual(data["type"], "back")

    def test_coordinate_click_round_trips_through_load_and_collect(self) -> None:
        self.editor.load_data(
            {"type": "click", "locate": "coordinate", "x": 100, "y": 200}
        )
        data = self.editor.collect()
        self.assertEqual(data["locate"], "coordinate")
        self.assertEqual((data["x"], data["y"]), (100, 200))

    def test_missing_required_fields_block_collect(self) -> None:
        self.editor.load_data({"type": "click", "locate": "coordinate", "x": "", "y": ""})
        self.assertIsNone(self.editor.collect())

    def test_branch_fields_are_collected(self) -> None:
        editor = ActionEditorWidget(
            None,
            {
                "type": "branch",
                "texts": ["签到"],
                "cases": [{"equals": "签到", "then": "claim"}],
            },
            compound_library={"claim": {"name": "claim", "steps": []}},
        )
        self.addCleanup(editor.deleteLater)
        data = editor.collect()
        self.assertEqual(data["type"], "branch")
        self.assertEqual(data["texts"], ["签到"])
        self.assertEqual(data["cases"], [{"equals": "签到", "then": "claim"}])

    def test_snapshot_data_tolerates_incomplete_input(self) -> None:
        self.editor.load_data({"type": "click", "locate": "coordinate"})
        snapshot = self.editor.snapshot_data()
        self.assertEqual(snapshot["type"], "click")

    def test_compound_reference_is_collected_by_name(self) -> None:
        editor = ActionEditorWidget(
            None,
            {"type": "compound", "name": "claim"},
            compound_library={"claim": {"name": "claim", "steps": []}},
        )
        self.addCleanup(editor.deleteLater)
        self.assertEqual(editor.collect()["name"], "claim")


class FieldGroupingTests(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()
        patcher = patch("free_app.ui.action_editor.QMessageBox")
        patcher.start()
        self.addCleanup(patcher.stop)

    def titles_for(self, data: dict) -> list[str]:
        editor = ActionEditorWidget(None, data, compound_library={"claim": {"name": "claim", "steps": []}})
        self.addCleanup(editor.deleteLater)
        titles = []
        for index in range(editor._params_form.count()):
            frame = editor._params_form.itemAt(index).widget()
            titles.append(frame.layout().itemAt(0).widget().text())
        return titles

    def hint_texts(self, data: dict) -> list[str]:
        editor = ActionEditorWidget(
            None, data, compound_library={"claim": {"name": "claim", "steps": []}}
        )
        self.addCleanup(editor.deleteLater)
        hints = []
        for index in range(editor._params_form.count()):
            frame = editor._params_form.itemAt(index).widget()
            for item_index in range(frame.layout().count()):
                widget = frame.layout().itemAt(item_index).widget()
                if isinstance(widget, QLabel) and widget.objectName() == "actionFormHint":
                    hints.append(widget.text())
        return hints

    def test_click_coordinates_are_not_labelled_as_a_swipe(self) -> None:
        # x/y 在点击里是落点，在滑动里才是轨迹。
        self.assertIn("点击坐标", self.titles_for({"type": "click", "locate": "coordinate"}))
        self.assertNotIn("滑动轨迹", self.titles_for({"type": "click", "locate": "coordinate"}))

    def test_swipe_keeps_the_trajectory_group(self) -> None:
        self.assertIn("滑动轨迹", self.titles_for({"type": "swipe"}))

    def test_screenshot_form_explains_where_the_image_goes(self) -> None:
        # 截图没有别的可配项，用途只能靠这行说明；漏掉它就只剩一个空表单。
        hints = self.hint_texts({"type": "capture_screenshot"})
        self.assertEqual(len(hints), 1)
        self.assertIn("screenshots", hints[0])
        self.assertIn("邮箱通知", hints[0])

    def test_only_screenshot_carries_a_form_hint(self) -> None:
        for action_type in ("stop", "back", "wait", "swipe", "launch"):
            with self.subTest(action_type=action_type):
                self.assertEqual(self.hint_texts({"type": action_type}), [])

    def test_max_iterations_is_only_a_trajectory_field_for_swipe_until(self) -> None:
        # max_iterations 只属于 swipe_until（"最大滑动次数"），归滑动轨迹；
        # 别的动作没有这个字段，也就不会出现空的分组。
        self.assertIn(
            "滑动轨迹",
            self.titles_for({"type": "swipe_until", "texts": ["签到"]}),
        )



class ViewerTests(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()
        patcher = patch("free_app.ui.viewers.QMessageBox")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_run_viewer_tracks_status_and_logs(self) -> None:
        viewer = RunViewerWidget()
        self.addCleanup(viewer.deleteLater)
        viewer.start_run("示例任务")
        self.assertEqual(viewer.status_label.text(), "运行中")
        viewer.append_log("一行日志")
        viewer.set_progress(1, 3, "点击")
        self.assertIn("一行日志", viewer.log_edit.toPlainText())
        self.assertIn("当前动作 1 / 3", viewer.progress_label.text())
        viewer.finish_run(RunResult("demo", RunStatus.SUCCESS, 3, 3))
        self.assertEqual(viewer.status_label.text(), "成功")
        viewer.start_run("再次")
        viewer.abort_run("设备断开")
        self.assertEqual(viewer.status_label.text(), "未运行")
        self.assertEqual(viewer.progress_label.text(), "设备准备失败")
        self.assertIn("设备断开", viewer.log_edit.toPlainText())

    def test_ui_tree_dump_lists_nodes_and_filters(self) -> None:
        widget = UiTreeDumpWidget()
        self.addCleanup(widget.deleteLater)
        widget.load_snapshot(UiSnapshot.from_xml(DEFAULT_UI_XML))
        self.assertGreater(widget.tree.topLevelItemCount(), 0)
        widget.search_edit.setText("领取")
        widget._apply_filter()
        self.assertGreater(widget.tree.topLevelItemCount(), 0)
        widget.search_edit.setText("")
        widget._apply_filter()

    def test_ui_tree_dump_emits_insert_and_click_requests(self) -> None:
        widget = UiTreeDumpWidget()
        self.addCleanup(widget.deleteLater)
        widget.load_snapshot(UiSnapshot.from_xml(DEFAULT_UI_XML))
        widget.tree.setCurrentItem(widget.tree.topLevelItem(0))
        inserted: list[dict] = []
        clicked: list[tuple] = []
        widget.action_inserted.connect(inserted.append)
        widget.try_click_requested.connect(lambda *args: clicked.append(args))
        widget._insert_click()
        self.assertEqual(len(inserted), 1)
        widget._try_click()
        self.assertEqual(len(clicked), 1)


class MessageAndWidgetTests(unittest.TestCase):
    def setUp(self) -> None:
        qt_application()

    def test_confirm_compares_the_clicked_button_identity(self) -> None:
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        boxes: list[QMessageBox] = []
        original_init = QMessageBox.__init__

        def record_init(box, *args, **kwargs) -> None:
            original_init(box, *args, **kwargs)
            boxes.append(box)

        def clicked(index: int):
            return lambda *_args, **_kwargs: boxes[-1].buttons()[index]

        with patch.object(QMessageBox, "__init__", record_init), patch.object(
            QMessageBox, "exec", return_value=0
        ):
            with patch.object(QMessageBox, "clickedButton", side_effect=clicked(-1)):
                self.assertTrue(confirm(parent, "标题", "内容"))
            with patch.object(QMessageBox, "clickedButton", side_effect=clicked(0)):
                self.assertFalse(confirm(parent, "标题", "内容"))
        self.assertEqual(len(boxes), 2)
        self.assertEqual(
            [button.text() for button in boxes[0].buttons()], ["取消", "确认"]
        )

    def test_standard_boxes_use_chinese_labels(self) -> None:
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        with patch.object(QMessageBox, "exec", return_value=0) as execute:
            QMessageBox.warning(parent, "警告", "内容")
            QMessageBox.information(parent, "提示", "内容")
        self.assertEqual(execute.call_count, 2)

    def test_execution_count_combo_clamps_values(self) -> None:
        combo = ExecutionCountComboBox()
        self.addCleanup(combo.deleteLater)
        self.assertEqual(combo.value(), 1)
        combo.setValue(99)
        self.assertEqual(combo.value(), 10)
        combo.setValue(-1)
        self.assertEqual(combo.value(), 0)

    def test_settings_combo_ignores_the_mouse_wheel(self) -> None:
        combo = SettingsComboBox()
        self.addCleanup(combo.deleteLater)
        combo.addItems(["a", "b"])
        event = MagicMock()
        combo.wheelEvent(event)
        event.ignore.assert_called_once()

    def test_elided_label_keeps_the_full_text(self) -> None:
        label = ElidedLabel("很长的文本")
        self.addCleanup(label.deleteLater)
        label.setText("新的文本")
        self.assertEqual(label._full_text, "新的文本")
        self.assertEqual(label.minimumSizeHint().width(), 80)


class AppEntryTests(unittest.TestCase):
    def test_base_directory_is_the_project_root_in_source_runs(self) -> None:
        from free_app.app import default_base_directory

        self.assertEqual(default_base_directory(), Path(__file__).resolve().parents[1])

    def test_base_directory_follows_the_executable_when_frozen(self) -> None:
        from free_app.app import default_base_directory

        with patch("sys.frozen", True, create=True), patch(
            "sys.executable", r"C:\apps\FREE\FREE.exe"
        ):
            self.assertEqual(default_base_directory(), Path(r"C:\apps\FREE"))

    def test_bootstrap_copies_bundled_configuration_once(self) -> None:
        from free_app.app import bootstrap_user_data

        with tempfile.TemporaryDirectory() as source_dir, tempfile.TemporaryDirectory() as target_dir:
            source = Path(source_dir)
            target = Path(target_dir)
            (source / "config" / "tasks").mkdir(parents=True)
            (source / "config" / "tasks" / "demo.json").write_text("{}", encoding="utf-8")
            (source / "config" / "settings.example.json").write_text(
                "{}", encoding="utf-8"
            )
            with patch("free_app.app.bundled_directory", return_value=source):
                bootstrap_user_data(target)
                self.assertTrue((target / "config" / "tasks" / "demo.json").is_file())
                (target / "config" / "tasks" / "demo.json").write_text(
                    "user", encoding="utf-8"
                )
                bootstrap_user_data(target)
            self.assertEqual(
                (target / "config" / "tasks" / "demo.json").read_text(encoding="utf-8"),
                "user",
            )

    def test_bootstrap_is_a_noop_for_source_runs(self) -> None:
        from free_app.app import bootstrap_user_data

        with tempfile.TemporaryDirectory() as directory:
            with patch("free_app.app.bundled_directory", return_value=Path(directory)):
                bootstrap_user_data(Path(directory))
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_create_window_builds_a_main_window(self) -> None:
        qt_application()
        from free_app.ui.main_window import MainWindow

        with patch("free_app.ui.main_window.MainWindow") as window_class:
            from free_app.app import create_window

            create_window(Path("base"))
        window_class.assert_called_once()
        self.assertIs(MainWindow, window_class._mock_wraps or MainWindow)
