"""OCR 模型面板：模型选择、下载/删除与识别测试。

从设置对话框里独立出来的控件：它只管模型这一件事，运行设置、邮件等其他分页
仍在 :mod:`free_app.ui.settings`。宿主通过 :meth:`OcrModelPanel.bind` 注入
「未保存的安装目录」「清理方式」「后台执行」「任务列表」这四个环境依赖。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from free_app.config import resolve_path
from free_app.device.mumu import adb_candidates, connect_to_mumu
from free_app.device.ocr.engine import OnnxOcrClient
from free_app.device.ocr.models import (
    AUTO_SOURCE,
    DET_MODELS,
    PP_OCR_MODELS,
    REC_MODELS,
    DownloadCancelled,
    delete_model,
    download_model,
    installed_models,
)
from free_app.ui.common import (
    HEADER_ACTION_MIN_WIDTH,
    SETTINGS_LIST_ROW,
    SETTINGS_LIST_SPACING,
    SETTINGS_PAGE_MARGINS,
    SETTINGS_ROW_MARGINS,
    ElidedLabel,
    ModelRowCard,
    QMessageBox,
    card_body,
    confirm_dialog,
    option_card,
    secondary_button,
    settings_page,
)
from free_app.ui.theme import BUTTON_SECONDARY

# 默认模型：与配置层的默认值保持一致。
# 模型行里"下载/删除"按钮与大小标签的固定宽度。
# 按钮文案会随状态变化（下载 → 下载中 57% → 删除），若让它按文字自适应，
# 同一列里各行的按钮宽度就会互不相同；这里锁死宽度，保证整列对齐。
# 宽度在样式表里用属性选择器锁死（QSS 的 min-width 会盖过 setFixedWidth）。
# 模型按钮比其它按钮窄一点：文案最长是「下载中 100%」，
# 13px 下约 87px，配上 6px 内边距后 104px 仍能完整显示。
MODEL_ACTION_BUTTON_WIDTH = 104
MODEL_ACTION_PADDING = 6

DEFAULT_DET_MODEL = "PP-OCRv6_small_det"
DEFAULT_REC_MODEL = "PP-OCRv6_small_rec"


class ModelDownloadWorker(QObject):
    """在后台线程下载 OCR 模型。"""

    progress = Signal(str, int, int)
    succeeded = Signal(str)
    failed = Signal(str, str)
    cancelled = Signal(str)

    def __init__(self, name: str, root: Path, source: str = AUTO_SOURCE):
        super().__init__()
        self.name = name
        self.root = root
        self.source = source
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    @Slot()
    def run(self) -> None:
        try:
            download_model(
                self.name,
                self.root,
                progress_callback=lambda done, total: self.progress.emit(
                    self.name, done, total
                ),
                cancel_event=self._cancel_event,
                source=self.source,
            )
        except DownloadCancelled:
            self.cancelled.emit(self.name)
        except Exception as exc:
            self.failed.emit(self.name, str(exc))
        else:
            self.succeeded.emit(self.name)


class OcrModelPanel(QWidget):
    """OCR 模型分页：模型卡、下载/删除按钮与识别测试。"""

    log_message = Signal(str)

    ocr_test_finished = Signal()

    def __init__(
        self,
        settings: dict[str, Any],
        model_root: Path,
        base_directory: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._model_root = model_root
        # 截图目录是相对路径，要靠基准目录解析成实际位置。
        self._base_directory = base_directory or model_root.parent
        self._mumu_directory: Callable[[], str] = lambda: ""
        self._cleanup_mode: Callable[[], str] = lambda: "recycle"
        self._spawn: Callable[
            [Callable[[], Any], Callable[[Any], None], Callable[[str], None]], None
        ] = lambda _work, _done, _fail: None
        self._tasks: Callable[[], list[Any]] = list
        self.download_threads: dict[str, QThread] = {}
        self.download_workers: dict[str, Any] = {}
        self.model_radios: dict[str, QRadioButton] = {}
        self.model_action: dict[str, QPushButton] = {}
        self.model_cards: dict[str, ModelRowCard] = {}
        self.model_groups: dict[str, QButtonGroup] = {}
        self._model_sections_stacked: bool | None = None
        self._build_ui()

    def bind(
        self,
        *,
        mumu_directory: Callable[[], str],
        cleanup_mode: Callable[[], str],
        spawn: Callable[
            [Callable[[], Any], Callable[[Any], None], Callable[[str], None]], None
        ],
        tasks: Callable[[], list[Any]],
    ) -> None:
        """注入宿主环境依赖（未保存的安装目录、清理方式、后台执行、任务列表）。"""

        self._mumu_directory = mumu_directory
        self._cleanup_mode = cleanup_mode
        self._spawn = spawn
        self._tasks = tasks

    def _apply_style(self) -> None:
        """刷新按钮的 ``downloaded`` 属性后重新套用样式表。"""

        self.setStyleSheet(self.styleSheet())
        for button in self.model_action.values():
            button.style().unpolish(button)
            button.style().polish(button)

    # ==== 以下方法由拆分脚本追加 ====

    def _build_ui(self) -> None:
        self.ocr_feedback_label = QLabel("")
        self.ocr_feedback_label.setObjectName("settingsOcrFeedback")
        # 无消息时不占位、不绘制背景块。
        self.ocr_feedback_label.setVisible(False)

        self.test_ocr_button = secondary_button(
            "测试识别",
            object_name=BUTTON_SECONDARY,
            minimum_width=HEADER_ACTION_MIN_WIDTH,
        )
        self.test_ocr_button.clicked.connect(self.test_ocr)
        self.refresh_ocr_button = secondary_button(
            "刷新",
            object_name=BUTTON_SECONDARY,
            minimum_width=HEADER_ACTION_MIN_WIDTH,
        )
        self.refresh_ocr_button.clicked.connect(self.refresh_model_status)

        # 页头只放状态与操作按钮，与其它分页一致。
        header_tail = QWidget()
        header_row = QHBoxLayout(header_tail)
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(10)
        header_row.addWidget(self.ocr_feedback_label, 0, Qt.AlignmentFlag.AlignVCenter)
        header_row.addWidget(self.test_ocr_button, 0, Qt.AlignmentFlag.AlignVCenter)
        header_row.addWidget(self.refresh_ocr_button, 0, Qt.AlignmentFlag.AlignVCenter)

        container, page = settings_page("OCR 模型", header_tail)

        # 下载源固定为「自动」：按镜像顺序尝试，不再暴露选择项。
        self._model_sections_layout = QGridLayout()
        self._model_sections_layout.setContentsMargins(0, 0, 0, 0)
        # 两列卡片之间的横向间距。比卡片内行距（8px）略大，仍能看出是两列。
        self._model_sections_layout.setHorizontalSpacing(8)
        self._model_sections_layout.setVerticalSpacing(16)
        self._model_section_widgets = (
            self._build_model_section("det", "检测模型 · Det"),
            self._build_model_section("rec", "识别模型 · Rec"),
        )
        page.addLayout(self._model_sections_layout)
        page.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(container)

    def _two_column_width(self) -> int:
        """并排两列所需的最小宽度：两倍分区最小宽度 + 列间距。"""

        widest = max(
            widget.minimumSizeHint().width()
            for widget in self._model_section_widgets
        )
        return widest * 2 + self._model_sections_layout.horizontalSpacing()

    def relayout_model_sections(self) -> None:
        # 用「扣掉页边距后的可用宽度」判定，而不是控件总宽：
        # 否则刚好卡在临界值时两列会被挤出横向滚动条。
        available = self.width() - SETTINGS_PAGE_MARGINS[0] - SETTINGS_PAGE_MARGINS[2]
        stacked = available < self._two_column_width()
        if stacked == self._model_sections_stacked:
            return
        for widget in self._model_section_widgets:
            self._model_sections_layout.removeWidget(widget)
        if stacked:
            self._model_sections_layout.addWidget(self._model_section_widgets[0], 0, 0)
            self._model_sections_layout.addWidget(self._model_section_widgets[1], 1, 0)
            self._model_sections_layout.setColumnStretch(0, 1)
            self._model_sections_layout.setColumnStretch(1, 0)
        else:
            self._model_sections_layout.addWidget(self._model_section_widgets[0], 0, 0)
            self._model_sections_layout.addWidget(self._model_section_widgets[1], 0, 1)
            self._model_sections_layout.setColumnStretch(0, 1)
            self._model_sections_layout.setColumnStretch(1, 1)
        self._model_sections_stacked = stacked

    def resizeEvent(self, event) -> None:
        """面板宽度变化时重排：分页切换会改变本控件宽度，而不只是窗口缩放。"""

        super().resizeEvent(event)
        if hasattr(self, "_model_sections_layout"):
            self.relayout_model_sections()

    def _build_model_section(self, kind: str, title: str) -> QFrame:
        """一个模型分区：卡片标题 + 若干模型行，与其它分页的卡片外观一致。"""

        names = DET_MODELS if kind == "det" else REC_MODELS
        section = option_card(title)
        layout = card_body(section)
        layout.setSpacing(SETTINGS_LIST_SPACING)

        group = QButtonGroup(self)
        group.setExclusive(True)
        self.model_groups[kind] = group
        for name in names:
            layout.addWidget(self._build_model_row(name, group))
        return section

    def _build_model_row(self, name: str, group: QButtonGroup) -> QFrame:
        info = PP_OCR_MODELS[name]
        card = ModelRowCard(name)
        card.setObjectName(SETTINGS_LIST_ROW)
        card.clicked.connect(self.select_model_card)
        self.model_cards[name] = card
        row = QHBoxLayout(card)
        row.setContentsMargins(*SETTINGS_ROW_MARGINS)
        row.setSpacing(12)

        radio = QRadioButton()
        radio.setObjectName("settingsModelRadio")
        group.addButton(radio)
        self.model_radios[name] = radio
        row.addWidget(radio)

        name_label = ElidedLabel(info.name)
        # 模型名用单独的对象名：这一行只有「名字 + 大小 + 按钮」，
        # 名字可以比设置页其它正文大一号，读起来更清楚。
        name_label.setObjectName("settingsModelName")
        # Ignored：模型名不参与行最小宽度计算，否则两列并排会挤出横向滚动条；
        # 名字过长时由 ElidedLabel 自己画省略号。
        name_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        row.addWidget(name_label, 1)

        size_label = QLabel(f"{info.size_mb:.1f} MB")
        size_label.setObjectName("settingsModelSize")
        size_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        size_label.setProperty("modelSize", True)
        row.addWidget(size_label)

        # 模型卡上的"下载/取消"按钮：沿用既有 objectName 的次要按钮。
        # 宽度锁死，避免文案在"下载 / 下载中 57% / 删除"之间切换时各行宽度不一。
        action_button = secondary_button("下载", object_name=BUTTON_SECONDARY)
        action_button.setProperty("modelAction", True)
        action_button.setFixedWidth(MODEL_ACTION_BUTTON_WIDTH)
        # 独立使用本面板时（没有对话框样式表）靠这个锁定；
        # 嵌进设置页时由 QSS 的 [modelAction] 规则接管，因为全局
        # QPushButton 的 min-width 会盖过 setFixedWidth。
        action_button.clicked.connect(
            lambda _checked=False, n=name: self.toggle_model_action(n)
        )
        self.model_action[name] = action_button
        row.addWidget(action_button)
        return card

    def select_model_card(self, name: str) -> None:
        radio = self.model_radios.get(name)
        if radio is not None and radio.isEnabled():
            radio.setChecked(True)

    def toggle_model_action(self, name: str) -> None:
        if name in self.download_threads:
            self.cancel_download(name)
            return
        if self.model_action[name].property("downloaded"):
            self.delete_model(name)
        else:
            self.start_download(name)

    def load_model_values(self) -> None:
        self.refresh_model_statuses()
        for kind, selected_key in (("det", "ocr_det_model"), ("rec", "ocr_rec_model")):
            names = DET_MODELS if kind == "det" else REC_MODELS
            default_name = DEFAULT_DET_MODEL if kind == "det" else DEFAULT_REC_MODEL
            preferred = str(self._settings.get(selected_key, default_name)).strip()
            enabled = [name for name in names if self.model_radios[name].isEnabled()]
            selected = (
                preferred if preferred in enabled else (enabled[0] if enabled else "")
            )
            if selected:
                self.model_radios[selected].setChecked(True)

    def refresh_model_statuses(self) -> dict[str, bool]:
        installed = installed_models(self._model_root)
        for name, present in installed.items():
            action = self.model_action[name]
            action.setText("删除" if present else "下载")
            action.setProperty("downloaded", present)
            action.setEnabled(True)
            radio = self.model_radios[name]
            if not present and radio.isChecked():
                group = self.model_groups[PP_OCR_MODELS[name].kind]
                group.setExclusive(False)
                radio.setChecked(False)
                group.setExclusive(True)
            radio.setEnabled(present)
            card = self.model_cards.get(name)
            if card is not None:
                card.setCursor(
                    Qt.CursorShape.PointingHandCursor
                    if present
                    else Qt.CursorShape.ArrowCursor
                )
        self._apply_style()
        return installed

    @Slot()
    def refresh_model_status(self) -> None:
        """重新扫描本地模型目录，并重新套用当前模型选择。"""

        self.refresh_ocr_button.setEnabled(False)
        self.refresh_ocr_button.setText("刷新中…")
        try:
            installed = self.refresh_model_statuses()
            self.reapply_model_selection()
        finally:
            self.refresh_ocr_button.setText("刷新")
            self.refresh_ocr_button.setEnabled(True)
        downloaded = sum(1 for present in installed.values() if present)
        self.set_ocr_feedback(f"已刷新 · {downloaded} 个模型已下载")
        QTimer.singleShot(2500, self.clear_ocr_feedback)

    def set_ocr_feedback(self, message: str) -> None:
        """显示一条 OCR 反馈；空文本等价于清除。"""

        self.ocr_feedback_label.setText(message)
        self.ocr_feedback_label.setVisible(bool(message))

    def clear_ocr_feedback(self) -> None:
        self.set_ocr_feedback("")

    def reapply_model_selection(self) -> None:
        """保留当前选中模型；其已不再安装时回退。"""

        for kind, selected_key in (("det", "ocr_det_model"), ("rec", "ocr_rec_model")):
            names = DET_MODELS if kind == "det" else REC_MODELS
            checked = next(
                (name for name in names if self.model_radios[name].isChecked()),
                "",
            )
            if checked and self.model_radios[checked].isEnabled():
                continue
            enabled = [name for name in names if self.model_radios[name].isEnabled()]
            if not enabled:
                group = self.model_groups[kind]
                group.setExclusive(False)
                for name in names:
                    self.model_radios[name].setChecked(False)
                group.setExclusive(True)
                continue
            preferred = str(
                self._settings.get(
                    selected_key,
                    DEFAULT_DET_MODEL if kind == "det" else DEFAULT_REC_MODEL,
                )
            ).strip()
            selected = preferred if preferred in enabled else enabled[0]
            self.model_radios[selected].setChecked(True)

    def selected_model(self, kind: str) -> str:
        names = DET_MODELS if kind == "det" else REC_MODELS
        for name in names:
            if self.model_radios[name].isChecked():
                return name
        return str(
            self._settings.get(
                ("ocr_det_model" if kind == "det" else "ocr_rec_model"),
                DEFAULT_DET_MODEL if kind == "det" else DEFAULT_REC_MODEL,
            )
        )

    def start_download(self, name: str) -> None:
        if name in self.download_threads:
            return
        self.model_action[name].setEnabled(True)
        self.model_action[name].setText("下载中…")

        thread = QThread(self)
        worker = ModelDownloadWorker(name, self._model_root, AUTO_SOURCE)
        worker.moveToThread(thread)
        self.download_threads[name] = thread
        self.download_workers[name] = worker

        thread.started.connect(worker.run)
        worker.progress.connect(
            lambda n, done, total: self.on_download_progress(n, done, total)
        )
        worker.succeeded.connect(lambda n: self.on_download_succeeded(n))
        worker.failed.connect(lambda n, error: self.on_download_failed(n, error))
        worker.cancelled.connect(lambda n: self.on_download_cancelled(n))
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(lambda n=name: self.download_finished(n))
        thread.start()

    def cancel_download(self, name: str) -> None:
        worker = self.download_workers.get(name)
        if worker is None:
            return
        action = self.model_action.get(name)
        if action is not None:
            action.setEnabled(False)
            action.setText("取消中…")
        worker.cancel()

    def on_download_cancelled(self, name: str) -> None:
        self.refresh_model_statuses()
        self.set_ocr_feedback(f"已取消 {name} 的下载")
        QTimer.singleShot(2500, self.clear_ocr_feedback)

    def download_finished(self, name: str) -> None:
        thread = self.download_threads.pop(name, None)
        self.download_workers.pop(name, None)
        if thread is not None:
            thread.deleteLater()

    def on_download_progress(self, name: str, done: int, total: int) -> None:
        button = self.model_action.get(name)
        if button is None:
            return
        if total > 0:
            percent = min(99, max(0, done * 100 // total))
            button.setText(f"下载中 {percent}%")
        else:
            button.setText("下载中…")

    def on_download_succeeded(self, name: str) -> None:
        self.refresh_model_statuses()
        radio = self.model_radios.get(name)
        if radio is not None and radio.isEnabled():
            radio.setChecked(True)

    def on_download_failed(self, name: str, error: str) -> None:
        self.refresh_model_statuses()
        QMessageBox.warning(self, "下载失败", f"{name}\n{error}")

    def delete_model(self, name: str) -> None:
        mode = self._cleanup_mode()
        mode_label = "永久删除" if mode == "permanent" else "删除至回收站"
        if not confirm_dialog(
            self,
            "删除模型",
            f"确定{mode_label}模型 {name}？",
        ):
            return
        try:
            delete_model(name, self._model_root, mode=mode)
        except Exception as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.refresh_model_statuses()
        self.reapply_model_selection()
        QMessageBox.information(self, "已删除", f"{name} 已{mode_label}。")

    def test_ocr(self) -> None:
        det = self.selected_model("det")
        rec = self.selected_model("rec")
        client = OnnxOcrClient(self._model_root, det, rec)
        if not client.models_ready():
            QMessageBox.warning(
                self, "模型未就绪", f"请先下载并选择模型：\n{det}\n{rec}"
            )
            return

        image_bytes, source = self.capture_test_image()
        if image_bytes is None:
            return

        self.log_message.emit(f"OCR 测试开始：模型 {det} + {rec}，来源 {source}")
        self.test_ocr_button.setEnabled(False)
        self.test_ocr_button.setText("识别中…")
        started = time.monotonic()

        def _run_ocr() -> tuple[list[str], float]:
            return client.recognize(image_bytes), time.monotonic() - started

        def _finish_ocr(texts_result: object) -> None:
            self.finish_ocr_test(det, rec, source, texts_result)

        self._spawn(
            lambda: _run_ocr(),
            _finish_ocr,
            lambda message: self.finish_ocr_test_failed(det, rec, source, message),
        )

    def finish_ocr_test(self, det: str, rec: str, source: str, result: object) -> None:
        texts, elapsed = cast(tuple[list[str], float], result)
        status = "识别成功" if texts else "未识别到文字"
        self.log_message.emit(
            f"OCR 测试结果：{status}，模型 {det} + {rec}，来源 {source}，"
            f"耗时 {elapsed:.1f}s，共 {len(texts)} 行"
        )
        if texts:
            for text in texts:
                self.log_message.emit(f"OCR 识别: {text}")
        else:
            self.log_message.emit("OCR 识别: （未识别到文字）")
        self.ocr_test_finished.emit()
        self.test_ocr_button.setEnabled(True)
        self.test_ocr_button.setText("测试识别")

    def finish_ocr_test_failed(
        self, det: str, rec: str, source: str, message: str
    ) -> None:
        self.log_message.emit(
            f"OCR 测试失败：模型 {det} + {rec}，来源 {source}，错误：{message}"
        )
        self.ocr_test_finished.emit()
        self.test_ocr_button.setEnabled(True)
        self.test_ocr_button.setText("测试识别")

    def capture_test_image(self) -> tuple[bytes | None, str]:
        # 用当前对话框里的“模拟器文件夹”推导 ADB 路径（与保存时同套候选），
        # 而不是读旧 self.settings——用户未保存的更改应立即生效。
        merged = dict(self.settings)
        folder_value = self._mumu_directory()
        if folder_value:
            merged["mumu_directory"] = folder_value
            # 用未保存的安装目录即时推导 ADB 路径，而不是读旧 self.settings。
            found_adb = next(
                (path for path in adb_candidates(Path(folder_value)) if path.exists()),
                None,
            )
            if found_adb:
                merged["adb_path"] = str(found_adb)
        adb_path = merged.get("adb_path")
        if isinstance(adb_path, str) and adb_path:
            try:
                adb = connect_to_mumu(merged)
                return adb.screenshot(), "模拟器截图"
            except Exception:
                # 模拟器截图失败时回退到本地文件选择。
                pass

        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择测试图片",
            str(self._screenshot_directory()),
            "图片 (*.png *.jpg *.jpeg *.bmp)",
        )
        if not path:
            return None, ""
        try:
            return Path(path).read_bytes(), Path(path).name
        except OSError as exc:
            QMessageBox.warning(self, "读取失败", str(exc))
            return None, ""

    def _screenshot_directory(self) -> Path:
        """截图目录：任务运行时的截图都落在这里。"""

        directory = resolve_path(
            self._settings.get("screenshot_directory"), self._base_directory
        )
        # 目录不存在时文件对话框会退回默认位置；先建出来才能稳定地
        # 开在截图目录上。建不出来就由对话框自己退回默认位置。
        with suppress(OSError):
            directory.mkdir(parents=True, exist_ok=True)
        return directory

    def _shutdown_downloads(self) -> None:
        for worker in self.download_workers.values():
            worker.cancel()
        for name, thread in list(self.download_threads.items()):
            if thread.isRunning():
                thread.quit()
                thread.wait(3000)
            self.download_finished(name)

    @property
    def settings(self) -> dict[str, Any]:
        """面板当前使用的设置快照（只读）。"""

        return self._settings

    def refresh_values(self) -> None:
        """重载模型选择并刷新状态（分页每次打开时调用）。"""

        self.load_model_values()

    def relayout(self) -> None:
        """按当前宽度重排模型分区（窄时上下堆叠）。"""

        if hasattr(self, "_model_sections_layout"):
            self.relayout_model_sections()

    def shutdown_downloads(self) -> None:
        """退出前取消并等待所有下载线程。"""

        self._shutdown_downloads()
