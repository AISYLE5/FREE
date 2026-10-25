"""设置页与设置对话框（含 OCR 模型下载）。

``SettingsPage``：设置页面外壳（页头 + 内容区）。
``SettingsDialog``：MuMu/ADB 路径、执行与清理、任务执行（执行次数 + 今日完成）、
OCR 模型选择与下载、SMTP 邮件的分页设置；``_FieldBinding`` 一张表驱动控件的读写与收集，保存经
``config.update_settings()`` 单点读-改-写。
``ModelDownloadWorker``：后台下载 OCR 模型。

界面层另外三个模块：``ui_common.py`` / ``ui_main.py`` / ``ui_task_manager.py``。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QStandardPaths, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import free_app.ui.theme as _t
from free_app.config import (
    DEFAULT_CLEANUP_MODE,
    DEFAULT_MAX_LOG_FILES,
    DEFAULT_MAX_SCREENSHOT_FILES,
    DEFAULT_SMTP_HOST,
    DEFAULT_SMTP_PORT,
    DEFAULT_SMTP_SECURITY,
    DEFAULT_SMTP_TIMEOUT_SECONDS,
    DEFAULT_SUBJECT_PREFIX,
    load_settings,
    load_task_directory,
    order_tasks,
    resolve_path,
    update_settings,
)
from free_app.core.models import RunResult, RunStatus, TaskDefinition
from free_app.device.mumu import (
    MuMuController,
    MuMuError,
    adb_candidates,
    cli_candidates,
    mumu_cli_path,
)
from free_app.device.ocr.models import (
    installed_models,
    model_root,
)
from free_app.services.notifications import send_run_notification
from free_app.services.trash import clear_output_files
from free_app.ui.background_task import BackgroundTaskOwner
from free_app.ui.common import (
    CARD_TITLE_QSS,
    COMMON_CONTROLS_QSS,
    HEADER_ACTION_MIN_WIDTH,
    LIST_QSS,
    MESSAGE_BOX_QSS,
    OCR_FEEDBACK_QSS,
    PAGE_BASE_QSS,
    ROW_ACTION_MIN_WIDTH,
    SCROLLBAR_QSS,
    SECTION_QSS,
    SETTINGS_ROWS_QSS,
    SETTINGS_TYPO_QSS,
    QMessageBox,
    SettingsComboBox,
    bool_combo,
    confirm_dialog,
    danger_button,
    int_row,
    option_card,
    page_header,
    secondary_button,
    set_bool_combo,
    settings_page,
    settings_row,
    settings_rows,
)
from free_app.ui.completion_panel import (
    COLUMN_COUNT_WIDTH,
    COLUMN_RESET_WIDTH,
    CompletionPanel,
)
from free_app.ui.ocr_panel import (  # noqa: F401  测试从本模块导入
    MODEL_ACTION_BUTTON_WIDTH,
    MODEL_ACTION_PADDING,
    ModelDownloadWorker,
    OcrModelPanel,
)
from free_app.ui.theme import BUTTON_SECONDARY

# 页面内容区边距：与任务管理页的页头左右留白保持一致。
# 页面外边距：左右收窄到 20，与卡片内边距、导航栏间距一起构成
# 「外松内紧」的一档比例（20 / 16 / 12）。
CONTENT_MARGINS = (16, 22, 16, 22)
CONTENT_SPACING = 14


class SettingsPage(QWidget):
    """设置页面外壳；内嵌对话框由窗口惰性创建后挂进来。"""

    def __init__(self, on_back: Callable[[], None]) -> None:
        super().__init__()
        self.setObjectName("appRoot")
        self.content_layout = QVBoxLayout(self)
        self.content_layout.setContentsMargins(*CONTENT_MARGINS)
        self.content_layout.setSpacing(CONTENT_SPACING)
        header, self.back_button = page_header("设置", on_back)
        self.content_layout.addLayout(header)
        self.setStyleSheet(PAGE_BASE_QSS)

    def add_dialog(self, dialog: SettingsDialog) -> None:
        """把内嵌设置对话框挂进页面内容区。"""

        self.content_layout.addWidget(dialog)


def create_embedded_dialog(
    settings_path: Path, parent: QWidget, base_directory: Path
) -> SettingsDialog:
    """按"嵌入式控件"方式创建设置对话框。"""

    dialog = SettingsDialog(
        settings_path,
        parent,
        base_directory=base_directory,
        embedded=True,
    )
    dialog.setWindowFlags(Qt.WindowType.Widget)
    return dialog


_DEFAULT_TASK_EXECUTION_COUNT = 1

_DEFAULT_DET_MODEL = "PP-OCRv6_small_det"

_DEFAULT_REC_MODEL = "PP-OCRv6_small_rec"

OUTPUT_CLEAR_BUTTON_MIN_WIDTH = 118


@dataclass
class _FieldBinding:
    """一项可编辑设置与其控件的绑定。

    ``read`` 读取控件当前值，``stored`` 从所属设置字典（顶层或 email 块）
    读取持久化值，``write`` 在加载阶段把持久化值写回控件。
    加载 / 未保存检测 / 收集全部由这一张表驱动，新增设置只需改一处。
    """

    key: str
    read: Callable[[SettingsDialog], Any]
    stored: Callable[[dict[str, Any]], Any]
    write: Callable[[SettingsDialog, Any], None] | None = None


def _normalize_recipients(value: object) -> list[str]:
    """把收件人取值（列表或以 ``;``/`,``,`` 分隔的文本）规范化为去空白后的条目列表。"""
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


_TOP_LEVEL_FIELDS: tuple[_FieldBinding, ...] = (
    _FieldBinding(
        "close_mumu_after_run",
        lambda d: d.close_mumu_after_run.currentData(),
        lambda s: bool(s.get("close_mumu_after_run", False)),
        lambda d, v: set_bool_combo(d.close_mumu_after_run, bool(v)),
    ),
    _FieldBinding(
        "close_mumu_app_after_run",
        lambda d: d.close_mumu_app_after_run.currentData(),
        lambda s: bool(s.get("close_mumu_app_after_run", False)),
        lambda d, v: set_bool_combo(d.close_mumu_app_after_run, bool(v)),
    ),
    _FieldBinding(
        "auto_start_mumu",
        lambda d: bool(d.auto_start_mumu.currentData()),
        lambda s: bool(s.get("auto_start_mumu", True)),
        lambda d, v: set_bool_combo(d.auto_start_mumu, bool(v)),
    ),
    _FieldBinding(
        "max_log_files",
        lambda d: d._clamped_int(
            d.max_log_files_edit.text(), DEFAULT_MAX_LOG_FILES, -1, 1000
        ),
        lambda s: int(s.get("max_log_files", DEFAULT_MAX_LOG_FILES)),
        lambda d, v: d.max_log_files_edit.setText(str(v)),
    ),
    _FieldBinding(
        "max_screenshot_files",
        lambda d: d._clamped_int(
            d.max_screenshot_files_edit.text(), DEFAULT_MAX_SCREENSHOT_FILES, -1, 1000
        ),
        lambda s: int(s.get("max_screenshot_files", DEFAULT_MAX_SCREENSHOT_FILES)),
        lambda d, v: d.max_screenshot_files_edit.setText(str(v)),
    ),
    _FieldBinding(
        "cleanup_mode",
        lambda d: d.cleanup_mode_combo.currentData(),
        lambda s: str(s.get("cleanup_mode", DEFAULT_CLEANUP_MODE)),
        lambda d, v: d.cleanup_mode_combo.setCurrentIndex(
            max(0, d.cleanup_mode_combo.findData(v))
        ),
    ),
    _FieldBinding(
        "mumu_directory",
        lambda d: d.mumu_directory_edit.text().strip(),
        lambda s: str(s.get("mumu_directory", "") or ""),
        lambda d, v: d.mumu_directory_edit.setText(str(v)),
    ),
)

_EMAIL_FIELDS: tuple[_FieldBinding, ...] = (
    _FieldBinding(
        "enabled",
        lambda d: d.email_enabled.currentData(),
        lambda e: bool(e.get("enabled", False)),
        lambda d, v: set_bool_combo(d.email_enabled, bool(v)),
    ),
    _FieldBinding(
        "smtp_host",
        lambda d: d.smtp_host.text().strip(),
        lambda e: str(e.get("smtp_host", DEFAULT_SMTP_HOST)),
        lambda d, v: d.smtp_host.setText(str(v)),
    ),
    _FieldBinding(
        "smtp_port",
        lambda d: d._clamped_int(d.smtp_port.text(), DEFAULT_SMTP_PORT, 1, 65535),
        lambda e: int(e.get("smtp_port", DEFAULT_SMTP_PORT)),
        lambda d, v: d.smtp_port.setText(str(v)),
    ),
    _FieldBinding(
        "smtp_security",
        lambda d: d.smtp_security.currentData(),
        lambda e: str(e.get("smtp_security", DEFAULT_SMTP_SECURITY)).lower(),
        lambda d, v: d.smtp_security.setCurrentIndex(
            max(0, d.smtp_security.findData(v))
        ),
    ),
    _FieldBinding(
        "smtp_username",
        lambda d: d.smtp_username.text().strip(),
        lambda e: str(e.get("smtp_username", "")),
        lambda d, v: d.smtp_username.setText(str(v)),
    ),
    _FieldBinding(
        "smtp_password",
        lambda d: d.smtp_password.text(),
        lambda e: str(e.get("smtp_password", "")),
        lambda d, v: d.smtp_password.setText(str(v)),
    ),
    _FieldBinding(
        "recipients",
        lambda d: _normalize_recipients(d.recipients.text()),
        lambda e: _normalize_recipients(e.get("recipients", [])),
        lambda d, v: d.recipients.setText(", ".join(str(item) for item in v)),
    ),
    _FieldBinding(
        "subject_prefix",
        lambda d: d.subject_prefix.text().strip() or DEFAULT_SUBJECT_PREFIX,
        lambda e: str(e.get("subject_prefix", DEFAULT_SUBJECT_PREFIX)),
        lambda d, v: d.subject_prefix.setText(str(v)),
    ),
    _FieldBinding(
        "smtp_timeout_seconds",
        lambda d: d._clamped_int(
            d.smtp_timeout_seconds.text(), DEFAULT_SMTP_TIMEOUT_SECONDS, 1, 120
        ),
        lambda e: int(e.get("smtp_timeout_seconds", DEFAULT_SMTP_TIMEOUT_SECONDS)),
        lambda d, v: d.smtp_timeout_seconds.setText(str(v)),
    ),
)


class SettingsDialog(BackgroundTaskOwner, QDialog):
    """设置对话框：运行/任务执行/邮件分页；任务执行与 OCR 见各自面板。"""

    log_message = Signal(str)

    ocr_test_finished = Signal()

    # 字段变动自动落盘后发出，供主窗口同步设置。
    settings_saved = Signal()

    def __init__(
        self,
        settings_path: Path,
        parent: QWidget | None = None,
        base_directory: Path | None = None,
        embedded: bool = False,
    ):
        super().__init__(parent)
        self.settings_path = settings_path
        self.base_directory = base_directory or settings_path.parent
        self.embedded = embedded
        self.settings = load_settings(settings_path)
        tasks_directory = self.base_directory / "config" / "tasks"
        raw_tasks, _config_errors = load_task_directory(tasks_directory)
        self.tasks = order_tasks(raw_tasks, self.settings.get("task_order"))
        self._model_root = model_root(self.settings, self.base_directory)
        self.ocr_panel = OcrModelPanel(
            self.settings, self._model_root, self.base_directory
        )
        self.ocr_panel.log_message.connect(self.log_message.emit)
        self.ocr_panel.ocr_test_finished.connect(self.ocr_test_finished.emit)
        self.ocr_panel.bind(
            mumu_directory=lambda: self.mumu_directory_edit.text().strip(),
            cleanup_mode=lambda: str(self.cleanup_mode_combo.currentData()),
            spawn=self.spawn_background,
            tasks=lambda: self.tasks,
        )
        self._discard_confirmed = False
        self._smtp_port_edited = False
        self._mumu_index_loaded: int | None = None
        self._loading_settings = False
        # 页面一旦关闭（保存或放弃），后台回调仍可能改动控件（例如刷新 MuMu
        # 实例列表会重建下拉项）；那些改动不能把已经放弃的编辑又写进磁盘。
        self._page_closed = False
        # 字段变动后延迟落盘，避免每次按键都写文件。
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(600)
        self._autosave_timer.timeout.connect(self._autosave)
        self._init_background_tasks()
        self.completion_panel = CompletionPanel(
            self.settings_path, lambda: self.tasks, self
        )
        self._build_ui()
        self._load_setting_values()
        self._wire_autosave_signals()
        self.ocr_panel.refresh_values()
        self.completion_panel.refresh_rows()

    def _build_ui(self) -> None:
        self.setWindowTitle("FREE · 设置")
        if not self.embedded:
            self.setMinimumSize(620, 620)
            self.resize(800, 700)

        root = QVBoxLayout(self)
        if self.embedded:
            root.setContentsMargins(0, 0, 0, 0)
        else:
            root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(16)

        nav_panel = QFrame()
        nav_panel.setObjectName("settingsNavPanel")
        nav_panel.setFixedWidth(176)
        nav_panel_layout = QVBoxLayout(nav_panel)
        nav_panel_layout.setContentsMargins(14, 14, 14, 14)
        nav_panel_layout.setSpacing(6)
        nav = QListWidget()
        nav.setObjectName("settingsNav")
        nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        nav.addItems(["运行设置", "任务执行", "OCR 模型", "邮件通知"])
        nav.setFrameShape(QFrame.Shape.NoFrame)
        nav.setSpacing(6)
        nav.setUniformItemSizes(True)
        nav.setCurrentRow(0)
        nav_panel_layout.addWidget(nav, 1)
        stacked = QStackedWidget()
        stacked.setObjectName("settingsStack")
        nav.currentRowChanged.connect(stacked.setCurrentIndex)
        content_row = QHBoxLayout()
        # 导航栏与内容区之间的横向间隙。收窄到与页面外边距同档，
        # 让「导航栏 → 卡片」和「卡片 → 窗口右缘」看起来一样宽。
        content_row.setSpacing(16)
        content_row.addWidget(nav_panel)
        content_row.addWidget(stacked, 1)

        stacked.addWidget(self._build_run_page())
        # 执行次数与今日完成合并为同一页（见 completion_panel）。
        stacked.addWidget(self.completion_panel)
        stacked.addWidget(self.ocr_panel)
        stacked.addWidget(self._build_email_page())

        self.stack = stacked

        root.addLayout(content_row, 1)

        self.setStyleSheet(self._style_sheet())
        self.ocr_panel.relayout()

    def _build_email_page(self) -> QWidget:
        # 页头右侧放「发送测试邮件」，与运行页、OCR 页的页头操作位置一致。
        self.test_button = secondary_button(
            "发送测试邮件",
            object_name=BUTTON_SECONDARY,
            minimum_width=HEADER_ACTION_MIN_WIDTH,
        )
        self.test_button.clicked.connect(self._send_test_email)
        container, page = settings_page("邮件通知", self.test_button)

        self.smtp_host = QLineEdit()
        int_row(self, "smtp_port", "端口", 1, 65535)
        self.smtp_port.textEdited.connect(
            lambda: setattr(self, "_smtp_port_edited", True)
        )
        self.smtp_security = SettingsComboBox()
        self.smtp_security.addItem("SSL", "ssl")
        self.smtp_security.addItem("STARTTLS", "starttls")
        self.smtp_security.currentIndexChanged.connect(self._sync_security_port)

        self.smtp_username = QLineEdit()
        self.smtp_password = QLineEdit()
        self.smtp_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.recipients = QLineEdit()
        self.subject_prefix = QLineEdit()
        int_row(self, "smtp_timeout_seconds", "发送超时", 1, 120)

        page.addWidget(
            option_card(
                None,
                settings_rows(
                    settings_row("服务器地址", self.smtp_host),
                    settings_row("端口", self.smtp_port),
                    settings_row("安全方式", self.smtp_security),
                    settings_row("邮箱地址", self.smtp_username),
                    settings_row("SMTP 授权码", self.smtp_password),
                    settings_row("收件地址", self.recipients),
                    settings_row("邮件主题", self.subject_prefix),
                    settings_row("发送超时", self.smtp_timeout_seconds),
                ),
            )
        )
        page.addStretch(1)
        return container

    def _build_run_page(self) -> QWidget:
        container, page = settings_page("运行设置")

        self.auto_start_mumu = bool_combo(self, "auto_start_mumu")
        self.close_mumu_after_run = bool_combo(self, "close_mumu_after_run")
        self.close_mumu_app_after_run = bool_combo(self, "close_mumu_app_after_run")
        self.email_enabled = bool_combo(self, "email_enabled")

        int_row(
            self,
            "max_log_files_edit",
            "日志最大保存数",
            -1,
            1000,
            "-1 无限制 ; 0 不保存",
        )
        int_row(
            self,
            "max_screenshot_files_edit",
            "截图最大保存数",
            -1,
            1000,
            "-1 无限制 ; 0 不保存",
        )

        self.mumu_directory_edit = QLineEdit()
        self.mumu_browse_button = secondary_button(
            "浏览",
            object_name=BUTTON_SECONDARY,
            minimum_width=ROW_ACTION_MIN_WIDTH,
        )
        self.mumu_browse_button.clicked.connect(self._browse_mumu_directory)

        self.mumu_vm_index_combo = SettingsComboBox()
        self.mumu_refresh_button = secondary_button(
            "刷新",
            object_name=BUTTON_SECONDARY,
            minimum_width=ROW_ACTION_MIN_WIDTH,
        )
        self.mumu_refresh_button.clicked.connect(self._refresh_mumu_instances)

        self.cleanup_mode_combo = SettingsComboBox()
        self.cleanup_mode_combo.addItem("删除至回收站", "recycle")
        self.cleanup_mode_combo.addItem("永久删除", "permanent")

        self.clear_logs_button = danger_button(
            "清理全部日志", minimum_width=OUTPUT_CLEAR_BUTTON_MIN_WIDTH
        )
        self.clear_logs_button.clicked.connect(lambda: self._clear_output_files("logs"))
        self.clear_screenshots_button = danger_button(
            "清理全部截图", minimum_width=OUTPUT_CLEAR_BUTTON_MIN_WIDTH
        )
        self.clear_screenshots_button.clicked.connect(
            lambda: self._clear_output_files("screenshots")
        )

        # 运行设置是一张卡片：所有输入框、下拉框等长，按钮跟在控件右侧。
        page.addWidget(
            option_card(
                None,
                settings_rows(
                    settings_row("任务开始时启动实例", self.auto_start_mumu),
                    settings_row("任务结束后关闭实例", self.close_mumu_after_run),
                    settings_row("任务结束后退出程序", self.close_mumu_app_after_run),
                    settings_row("任务结束后发送通知", self.email_enabled),
                    settings_row("日志最大保存数", self.max_log_files_edit),
                    settings_row("截图最大保存数", self.max_screenshot_files_edit),
                    settings_row(
                        "模拟器文件夹",
                        self.mumu_directory_edit,
                        self.mumu_browse_button,
                    ),
                    settings_row(
                        "模拟器实例编号",
                        self.mumu_vm_index_combo,
                        self.mumu_refresh_button,
                    ),
                    settings_row("删除方式", self.cleanup_mode_combo),
                    settings_row(
                        "清理文件",
                        None,
                        self.clear_logs_button,
                        self.clear_screenshots_button,
                    ),
                ),
            )
        )
        page.addStretch(1)
        return container

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_model_sections_layout"):
            self.ocr_panel.relayout()

    def refresh_values(self) -> None:
        """页面重新打开时重载表单。

        控件跨多次打开复用，因此每次都从当前设置重载全部控件并重新扫描
        模型状态，避免残留上次的编辑。任务也从磁盘重读，
        让「任务执行」页跟随任务的增删与重命名。
        """

        self._reload_tasks()
        self._discard_confirmed = False
        self._page_closed = False
        self._smtp_port_edited = False
        self._load_setting_values()
        self.ocr_panel.refresh_values()
        self.completion_panel.refresh_rows()

    def _reload_tasks(self) -> None:
        """重读任务目录并重建「任务执行」页的任务行。"""

        tasks_directory = self.base_directory / "config" / "tasks"
        raw_tasks, _config_errors = load_task_directory(tasks_directory)
        self.tasks = order_tasks(raw_tasks, self.settings.get("task_order"))
        self.completion_panel.rebuild_rows()
        # 重建会丢掉旧下拉框连同它的信号连接：不重新挂接，改执行次数就既不会
        # 触发自动保存、也不会清掉脏标记，返回时就会误报"设置尚未保存"。
        self._wire_execution_combos()

    def has_unsaved_changes(self) -> bool:
        return self._has_unsaved_changes()

    def shutdown_downloads(self) -> None:
        """模型下载与后台任务的公开停止钩子（应用程序退出时调用）。"""
        self.ocr_panel.shutdown_downloads()
        self.wait_background_tasks(30000)

    def closeEvent(self, event) -> None:
        self.ocr_panel.shutdown_downloads()
        if (
            not self._discard_confirmed
            and self._has_unsaved_changes()
            and not self._confirm_discard()
        ):
            event.ignore()
            return
        # 关窗后同样不能再落盘：与 reject 一致，先掐掉挂起的防抖保存。
        self._page_closed = True
        self._autosave_timer.stop()
        super().closeEvent(event)

    def _load_setting_values(self) -> None:
        self._loading_settings = True
        try:
            configuration = self.settings.get("email_notification", {})
            if not isinstance(configuration, dict):
                configuration = {}
            for field in _EMAIL_FIELDS:
                if field.write is not None:
                    field.write(self, field.stored(configuration))
            for field in _TOP_LEVEL_FIELDS:
                if field.write is not None:
                    field.write(self, field.stored(self.settings))
            stored_execution_counts = self.settings.get("task_execution_counts", {})
            if not isinstance(stored_execution_counts, dict):
                stored_execution_counts = {}
            for task in self.tasks:
                value = stored_execution_counts.get(
                    task.id, _DEFAULT_TASK_EXECUTION_COUNT
                )
                combo = self.completion_panel.execution_combos.get(task.id)
                if combo is not None:
                    combo.setValue(self._clamped_int(value, 1, 0, 10))
            self._refresh_mumu_instances()
        finally:
            self._loading_settings = False

    def _wire_autosave_signals(self) -> None:
        """给所有可编辑控件挂接变动信号，触发防抖自动保存。"""
        combos = [
            self.close_mumu_after_run,
            self.close_mumu_app_after_run,
            self.auto_start_mumu,
            self.cleanup_mode_combo,
            self.mumu_vm_index_combo,
            self.email_enabled,
            self.smtp_security,
        ]
        edits = [
            self.max_log_files_edit,
            self.max_screenshot_files_edit,
            self.mumu_directory_edit,
            self.smtp_host,
            self.smtp_port,
            self.smtp_username,
            self.smtp_password,
            self.recipients,
            self.subject_prefix,
            self.smtp_timeout_seconds,
        ]
        for combo in combos:
            combo.currentIndexChanged.connect(self._on_field_changed)
        for edit in edits:
            edit.textChanged.connect(self._on_field_changed)
        self._wire_execution_combos()
        for radio in self.ocr_panel.model_radios.values():
            radio.toggled.connect(self._on_field_changed)

    def _wire_execution_combos(self) -> None:
        """给「任务执行」页的执行次数下拉框挂接自动保存。

        这些下拉框会随任务列表重建全部换新，因此每次重建后都要重新挂接；
        用控件属性做标记，重复调用不会连出第二条连接。
        """

        for combo in self.completion_panel.execution_combos.values():
            if combo.property("_free_autosave_wired"):
                continue
            combo.currentIndexChanged.connect(self._on_field_changed)
            combo.setProperty("_free_autosave_wired", True)

    def _on_field_changed(self, *_args: Any) -> None:
        if self._loading_settings or self._page_closed:
            return
        self._autosave_timer.start()

    def _autosave(self) -> None:
        """防抖后静默落盘并通知主窗口，不关闭设置页。"""
        if self._page_closed:
            return
        original_warning = QMessageBox.warning
        QMessageBox.warning = staticmethod(lambda *args, **kwargs: None)
        try:
            self._persist()
        finally:
            QMessageBox.warning = original_warning
        self.settings_saved.emit()

    def _sync_security_port(self, _index: int) -> None:
        """切换安全方式且端口未被用户编辑（为空或仍是标准端口）时，填入对应的标准端口。"""

        if self._loading_settings or self._smtp_port_edited:
            return
        security = self.smtp_security.currentData()
        default_port = {"ssl": 465, "starttls": 587}.get(security, 587)
        current = self.smtp_port.text().strip()
        if current in {"", "465", "587"}:
            self.smtp_port.setText(str(default_port))

    def _has_unsaved_changes(self) -> bool:
        """把每一项可编辑设置与已加载的配置逐一比较。"""

        configuration = self.settings.get("email_notification", {})
        if not isinstance(configuration, dict):
            configuration = {}
        for field in _EMAIL_FIELDS:
            if field.read(self) != field.stored(configuration):
                return True
        for field in _TOP_LEVEL_FIELDS:
            if field.read(self) != field.stored(self.settings):
                return True
        stored_execution_counts = self.settings.get("task_execution_counts", {})
        if not isinstance(stored_execution_counts, dict):
            stored_execution_counts = {}
        for task in self.tasks:
            expected = self._clamped_int(
                stored_execution_counts.get(task.id, _DEFAULT_TASK_EXECUTION_COUNT),
                1,
                0,
                10,
            )
            combo = self.completion_panel.execution_combos.get(task.id)
            if combo is not None and combo.value() != expected:
                return True
        try:
            current_vmindex = int(self.mumu_vm_index_combo.currentData())
        except (TypeError, ValueError):
            current_vmindex = 0
        saved_vmindex = int(self.settings.get("mumu_vm_index", 0))
        if self._mumu_index_loaded is None:
            # 保存的实例编号不在当前列表（加载时已回退到 0）：
            # 仅当用户把选中改得不同于回退值时才视为未保存。
            if current_vmindex != 0 and current_vmindex != saved_vmindex:
                return True
        elif current_vmindex != saved_vmindex:
            return True
        det_saved = str(self.settings.get("ocr_det_model", _DEFAULT_DET_MODEL))
        rec_saved = str(self.settings.get("ocr_rec_model", _DEFAULT_REC_MODEL))
        # 每轮只扫描一次磁盘（installed_models 内部做目录探测）。
        installed = installed_models(self._model_root)
        if self.ocr_panel.selected_model("det") != det_saved and det_saved in installed:
            return True
        return (
            self.ocr_panel.selected_model("rec") != rec_saved and rec_saved in installed
        )

    def _confirm_discard(self) -> bool:
        return confirm_dialog(self, "未保存的更改", "设置尚未保存，确定放弃更改吗？")

    def reject(self) -> None:
        if self._has_unsaved_changes() and not self._confirm_discard():
            return
        # 确认「放弃更改」之后不能再把这次编辑落盘：调用 reject 前可能已经
        # 排上了防抖保存（用户在 600ms 内就点了返回），这里必须先取消；并且
        # 页面关闭后后台回调引起的控件变动也不该再触发保存。
        self._page_closed = True
        self._autosave_timer.stop()
        self._discard_confirmed = True
        super().reject()

    @Slot()
    def _browse_mumu_directory(self) -> None:
        # 不猜安装位置：已配置就从上一次选的目录开始，否则用用户主目录。
        initial = (
            self.mumu_directory_edit.text().strip()
            or QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.HomeLocation
            )
        )
        directory = QFileDialog.getExistingDirectory(
            self, "选择 MuMu 安装目录", initial
        )
        if directory:
            self.mumu_directory_edit.setText(directory)
            self._refresh_mumu_instances()

    @Slot()
    def _refresh_mumu_instances(self) -> None:
        """查询当前 MuMu CLI 的播放器实例并重建下拉框选项。

        CLI 查询可能阻塞至命令超时，因此放到后台线程执行，
        下拉框选项经回调重建。
        """

        # 重建选项是程序行为，不是用户改动：不屏蔽信号的话，clear()/addItem()
        # 都会触发 currentIndexChanged，进而排队一次自动保存，把「只是打开
        # 设置页」当成编辑，还会把回落到 0 的实例编号写进磁盘。
        self._rebuild_vm_index_options(lambda: self.mumu_vm_index_combo.clear())

        self.spawn_background(
            lambda: self._query_mumu_instances(),
            self._apply_mumu_instances,
            lambda _message: self._apply_mumu_instances({}),
        )

    def _rebuild_vm_index_options(self, rebuild: Callable[[], None]) -> None:
        """在屏蔽信号的前提下重建实例下拉框，避免程序改动被当成用户编辑。"""

        combo = self.mumu_vm_index_combo
        blocked = combo.blockSignals(True)
        try:
            rebuild()
        finally:
            combo.blockSignals(blocked)

    def _query_mumu_instances(self) -> dict[int, str]:
        """:meth:`_refresh_mumu_instances` 的后台半程。"""

        cli_path = self._cli_path_for_refresh()
        if cli_path is None:
            raise MuMuError("未找到 mumu-cli.exe，请先选择 MuMu 安装目录。")
        controller = MuMuController(cli_path, command_timeout=10)
        return controller.list_instances()

    def _apply_mumu_instances(self, instances: object) -> None:
        """GUI 线程半程：按查询结果重建下拉框选项。"""
        selected_index = self.mumu_vm_index_combo.currentData()
        valid = instances if isinstance(instances, dict) else {}

        def rebuild() -> None:
            if valid:
                for index in sorted(valid):
                    name = valid[index]
                    label = f"#{index} {name}" if name != str(index) else f"#{index}"
                    self.mumu_vm_index_combo.addItem(label, index)
            else:
                for index in range(10):
                    self.mumu_vm_index_combo.addItem(f"默认 #{index}", index)

        self._rebuild_vm_index_options(rebuild)

        preferred = (
            int(self.settings.get("mumu_vm_index", 0))
            if selected_index is None
            else int(selected_index)
        )
        def select() -> None:
            found = self.mumu_vm_index_combo.findData(preferred)
            if found >= 0:
                self._mumu_index_loaded = preferred
                self.mumu_vm_index_combo.setCurrentIndex(found)
            else:
                # 保存的实例编号不在当前列表：控件回退到 0，
                # “未保存检测”以回退值为基准，避免加载即误报。
                self._mumu_index_loaded = None
                self.mumu_vm_index_combo.setCurrentIndex(0)

        self._rebuild_vm_index_options(select)

    def _cli_path_for_refresh(self) -> Path | None:
        """返回用于查询实例的 CLI 路径；无从推导时返回 ``None``。

        查询只是刷新实例下拉框，没有 CLI 时应当退回默认编号列表，
        而不是把"未配置路径"当成错误弹给用户。
        """

        folder_value = self.mumu_directory_edit.text().strip()
        if folder_value:
            existing = next(
                (path for path in cli_candidates(Path(folder_value)) if path.exists()),
                None,
            )
            if existing:
                return existing
        try:
            return mumu_cli_path(self.settings)
        except MuMuError:
            return None

    def _collect_settings(self) -> dict[str, Any]:
        collected: dict[str, Any] = {
            field.key: field.read(self) for field in _TOP_LEVEL_FIELDS
        }
        collected["task_execution_counts"] = {
            task_id: combo.value()
            for task_id, combo in self.completion_panel.execution_combos.items()
        }
        collected["mumu_vm_index"] = int(
            0
            if self.mumu_vm_index_combo.currentData() is None
            else self.mumu_vm_index_combo.currentData()
        )
        collected["ocr_det_model"] = self.ocr_panel.selected_model("det")
        collected["ocr_rec_model"] = self.ocr_panel.selected_model("rec")
        email: dict[str, Any] = {field.key: field.read(self) for field in _EMAIL_FIELDS}
        email["notify_on"] = ["success", "failed", "stopped"]
        collected["email_notification"] = email
        return collected

    @staticmethod
    def _clamped_int(value: object, default: int, low: int, high: int) -> int:
        """把 ``value``（字段文本或标量）解析为整数并截断到 ``[low, high]`` 范围内。"""
        try:
            text = value.strip() if isinstance(value, str) else value
            parsed = int(float(text)) if isinstance(text, (int, float, str)) else 0
        except (TypeError, ValueError):
            return default
        return min(high, max(low, parsed))

    def _clear_output_files(self, output_type: str) -> None:
        """按当前清理方式清理一类输出文件（日志或截图）的全部文件。"""

        mode = str(self.cleanup_mode_combo.currentData())
        mode_label = "删除至回收站" if mode == "recycle" else "永久删除"
        if output_type == "logs":
            directory = resolve_path(
                self.settings.get("log_directory"), self.base_directory
            )
            title = "清理全部日志"
        else:
            directory = resolve_path(
                self.settings.get("screenshot_directory"), self.base_directory
            )
            title = "清理全部截图"
        if not confirm_dialog(
            self,
            title,
            f"将按“{mode_label}”方式清理 {directory} 下的全部文件，是否继续？",
        ):
            return
        removed = clear_output_files(directory, mode)
        QMessageBox.information(self, title, f"已清理 {removed} 个文件。")

    def _send_test_email(self) -> None:
        settings = self.settings.copy()
        settings.update(self._collect_settings())
        # 测试邮件的目的是验证 SMTP 通道本身，不受「任务结束后发送通知」
        # 开关与状态过滤影响——否则用户关着总开关时点测试，只会得到
        # 「邮件配置不完整」这种误导性的结论。
        email = dict(settings.get("email_notification") or {})
        email["enabled"] = True
        email["notify_on"] = ["success", "failed", "stopped"]
        settings["email_notification"] = email
        task = TaskDefinition("smtp_test", "FREE SMTP 测试", "local.test", ())
        result = RunResult("smtp_test", RunStatus.SUCCESS, 1, 1)
        logs: list[str] = []
        self.test_button.setEnabled(False)
        # SMTP 传输最长可按配置阻塞 20s，放后台线程执行。
        self.spawn_background(
            lambda: send_run_notification(settings, result, [task], logs.append),
            lambda sent: self._finish_test_email(bool(sent), logs),
            lambda message: self._finish_test_email(False, logs + [message]),
        )

    def _finish_test_email(self, sent: bool, logs: list[str]) -> None:
        self.test_button.setEnabled(True)
        if sent:
            QMessageBox.information(self, "发送成功", "测试邮件已提交到 SMTP 服务器。")
        else:
            QMessageBox.warning(self, "发送失败", "\n".join(logs) or "邮件配置不完整。")

    def _persist(self) -> None:
        """把当前控件取值落盘；不关闭对话框、不弹成功提示。"""
        collected = self._collect_settings()
        try:
            # 绑定表负责读也负责写：顶层字段直接由表驱动，特殊字段单独补充。
            updates: dict[str, Any] = {
                field.key: collected[field.key] for field in _TOP_LEVEL_FIELDS
            }
            for key in (
                "task_execution_counts",
                "mumu_vm_index",
                "ocr_det_model",
                "ocr_rec_model",
                "email_notification",
            ):
                updates[key] = collected[key]

            folder_value = str(updates.get("mumu_directory") or "")
            if folder_value:
                folder = Path(folder_value)
                found_adb = next(
                    (path for path in adb_candidates(folder) if path.exists()), None
                )
                found_cli = next(
                    (path for path in cli_candidates(folder) if path.exists()), None
                )
                if found_adb or found_cli:
                    if found_adb:
                        updates["adb_path"] = str(found_adb)
                    if found_cli:
                        updates["mumu_cli_path"] = str(found_cli)
                else:
                    QMessageBox.warning(
                        self,
                        "未找到 MuMu 程序",
                        "所选文件夹下未找到 adb.exe / mumu-cli.exe，已保留原有程序路径。",
                    )
            # 读-改-写 + 清洗在 config.update_settings 单点完成。
            self.settings = update_settings(self.settings_path, updates)
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return

    def _save(self) -> None:
        """手动保存入口（测试与兼容用）：落盘后关闭对话框。"""
        self._persist()
        self.accept()

    @staticmethod
    def _style_sheet() -> str:
        return (
            "\n"
            f"            QDialog {{ background: {_t.SURFACE_PAGE}; color: {_t.TEXT}; }}\n"
            "            QFrame#settingsNavPanel {\n"
            f"                background: {_t.SURFACE_SECTION};\n"
            f"                border: 1px solid {_t.BORDER_SOFT};\n"
            f"                border-radius: {_t.RADIUS_LG}px;\n"
            "            }\n"
            "            QListWidget#settingsNav {\n"
            "                background: transparent;\n"
            "                border: none;\n"
            "                outline: none;\n"
            "                padding: 0;\n"
            "            }\n"
            "            QListWidget#settingsNav::item {\n"
            "                min-height: 44px;\n"
            "                border: 1px solid transparent;\n"
            f"                border-radius: {_t.RADIUS_MD}px;\n"
            f"                padding: 0 {_t.GAP_MD}px;\n"
            f"                color: {_t.TEXT_LABEL};\n"
            "            }\n"
            "            QListWidget#settingsNav::item:hover {\n"
            f"                background: {_t.BRAND_TINT_SOFT};\n"
            f"                color: {_t.BRAND_DEEP};\n"
            "            }\n"
            "            QListWidget#settingsNav::item:selected {\n"
            f"                background: {_t.BRAND_TINT};\n"
            f"                color: {_t.BRAND_DEEP};\n"
            "                outline: none;\n"
            "            }\n"
            "            QStackedWidget#settingsStack {\n"
            "                background: transparent;\n"
            "                border: none;\n"
            "            }\n"
            "            QFrame#settingsTabPage { background: transparent; }\n"
            + LIST_QSS
            # 设置页里的列表比任务管理页紧凑，覆盖公共 LIST_QSS 的项内边距。
            + "            QListWidget#settingsTaskList::item {\n"
            f"                padding: 5px {_t.PAD_XS}px;\n"
            f"                border-radius: {_t.RADIUS_SM}px;\n"
            "            }\n"
            "            QFrame#settingsOptionCard {\n"
            f"                background: {_t.SURFACE_CARD};\n"
            f"                border: 1px solid {_t.BORDER_SOFT};\n"
            f"                border-radius: {_t.RADIUS_LG}px;\n"
            "            }\n"
            # 模型行的按钮与大小列宽度固定：按钮文案会在
            # “下载 / 下载中 57% / 删除”之间切换，宽度若跟着文字走，
            # 同一列各行的按钮就会对不齐。QSS 的 min-width 优先于
            # setFixedWidth，所以这里直接用 min/max 夹死。
            '            QPushButton[modelAction="true"] {\n'
            # 按钮比其它次要按钮窄一点；内容盒 = 目标宽度 - 左右内边距 - 边框(1x2)。
            f"                min-width: {MODEL_ACTION_BUTTON_WIDTH - MODEL_ACTION_PADDING * 2 - 2}px;\n"
            f"                max-width: {MODEL_ACTION_BUTTON_WIDTH - MODEL_ACTION_PADDING * 2 - 2}px;\n"
            f"                padding: 0 {MODEL_ACTION_PADDING}px;\n"
            "            }\n"
            '            QLabel[modelSize="true"] {\n'
            "                min-width: 62px;\n"
            "                max-width: 62px;\n"
            "            }\n"
            # 行样式（settingsListRow / settingsTableHeader）见公共 SETTINGS_ROWS_QSS。
            "            QScrollArea#settingsScroll {\n"
            "                background: transparent;\n"
            "                border: none;\n"
            "            }\n"
            + SECTION_QSS
            + CARD_TITLE_QSS
            # 字号与字重统一由 SETTINGS_TYPO_QSS 提供，这里只留颜色。
            + "            QLabel#settingsRunLabel {\n"
            f"                color: {_t.TEXT};\n"
            "            }\n"
            "            QLabel#settingsModelName {\n"
            f"                color: {_t.TEXT};\n"
            "            }\n"
            "            QLabel#settingsRetryId {\n"
            f"                color: {_t.TEXT_MUTED};\n"
            "            }\n"
            # 表头与数据行用同宽的透明边框，内容盒才能逐列对齐。
            "            QFrame#settingsRowHeader {\n"
            "                background: transparent;\n"
            "                border: 1px solid transparent;\n"
            "            }\n"
            "            QLabel#settingsColumnTitle {\n"
            f"                color: {_t.TEXT_MUTED};\n"
            "            }\n"

            # 任务执行行里的下拉框/按钮：全局 QComboBox 与 QPushButton 的
            # 内边距与 min-width 会盖过 setFixedWidth，这里用 min/max 夹死，
            # 保证表头与每一行列宽一致。
            '            QComboBox[executionCount="true"] {\n'
            f"                min-width: {COLUMN_COUNT_WIDTH - 48}px;\n"
            f"                max-width: {COLUMN_COUNT_WIDTH - 48}px;\n"
            "            }\n"
            '            QPushButton[completionReset="true"] {\n'
            f"                min-width: {COLUMN_RESET_WIDTH - 34}px;\n"
            f"                max-width: {COLUMN_RESET_WIDTH - 34}px;\n"
            "            }\n"
            '            QLabel#settingsCompletionState[state="done"] {\n'
            f"                color: {_t.BRAND_DEEP};\n"
            "            }\n"
            '            QLabel#settingsCompletionState[state="stale"] {\n'
            f"                color: {_t.WARN_TEXT};\n"
            "            }\n"
            '            QLabel#settingsCompletionState[state="pending"] {\n'
            f"                color: {_t.TEXT_MUTED};\n"
            "            }\n"
            "            QFormLayout QLabel {\n"
            f"                color: {_t.TEXT_LABEL};\n"
            "            }\n"
            "            QRadioButton#settingsModelRadio {\n"
            f"                color: {_t.TEXT_LABEL};\n"
            f"                spacing: {_t.GAP_SM}px;\n"
            "            }\n"
            "            QRadioButton#settingsModelRadio::indicator {\n"
            "                width: 15px;\n"
            "                height: 15px;\n"
            f"                border: 1px solid {_t.BORDER_STRONG};\n"
            f"                border-radius: {_t.RADIUS_MD}px;\n"
            f"                background: {_t.SURFACE_CARD};\n"
            "            }\n"
            "            QRadioButton#settingsModelRadio::indicator:hover {\n"
            f"                border-color: {_t.BRAND};\n"
            "            }\n"
            "            QRadioButton#settingsModelRadio::indicator:checked {\n"
            f"                border: 1px solid {_t.BRAND};\n"
            f"                border-radius: {_t.RADIUS_MD}px;\n"
            f"                background: {_t.BRAND};\n"
            "            }\n"
            + SETTINGS_ROWS_QSS
            + SETTINGS_TYPO_QSS
            + OCR_FEEDBACK_QSS
            + f"            QLabel#settingsModelSize {{ color: {_t.TEXT_MUTED}; min-width: 62px; }}\n"
            + MESSAGE_BOX_QSS
            + SCROLLBAR_QSS
            + COMMON_CONTROLS_QSS
            + "        "
        )
