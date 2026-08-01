"""配置层：设置、任务与动作库的读写。

本模块提供配置层的公开接口，实现位于同一子包：

- ``settings_schema``：默认值、白名单与清洗规则（清洗的唯一实现）；
- ``settings_io``：设置文件加载、模板生成、原子保存与读-改-写；
- ``loader``：任务目录、动作库加载与 ``${var}`` 变量替换。

外部代码继续从 ``free_app.config`` 导入，导入路径保持稳定；
新增代码建议直接引用具体子模块。
"""

from __future__ import annotations

from free_app.config.loader import (
    TaskFileError,
    _expand_action,
    _substitute,
    expand_action_for_run,
    load_action_library,
    load_json,
    load_task_directory,
    load_task_directory_raw,
    order_tasks,
)
from free_app.config.settings_io import (
    ensure_settings_file,
    load_settings,
    resolve_path,
    save_settings,
    update_settings,
)
from free_app.config.settings_schema import (
    DEFAULT_CLEANUP_MODE,
    DEFAULT_MAX_LOG_FILES,
    DEFAULT_MAX_SCREENSHOT_FILES,
    DEFAULT_NOTIFY_ON,
    DEFAULT_SMTP_HOST,
    DEFAULT_SMTP_PORT,
    DEFAULT_SMTP_SECURITY,
    DEFAULT_SMTP_TIMEOUT_SECONDS,
    DEFAULT_SUBJECT_PREFIX,
    NATIVE_EMAIL_KEYS,
    NATIVE_SETTING_KEYS,
    OCR_DOWNLOAD_SOURCES,
    SMTP_SECURITY_LEVELS,
    _native_bool,
    _native_number,
    _sanitize_settings,
)

__all__ = [
    "DEFAULT_CLEANUP_MODE",
    "DEFAULT_MAX_LOG_FILES",
    "DEFAULT_MAX_SCREENSHOT_FILES",
    "DEFAULT_NOTIFY_ON",
    "DEFAULT_SMTP_HOST",
    "DEFAULT_SMTP_PORT",
    "DEFAULT_SMTP_SECURITY",
    "DEFAULT_SMTP_TIMEOUT_SECONDS",
    "DEFAULT_SUBJECT_PREFIX",
    "NATIVE_EMAIL_KEYS",
    "NATIVE_SETTING_KEYS",
    "OCR_DOWNLOAD_SOURCES",
    "SMTP_SECURITY_LEVELS",
    "TaskFileError",
    "_expand_action",
    "_native_bool",
    "_native_number",
    "_sanitize_settings",
    "_substitute",
    "ensure_settings_file",
    "expand_action_for_run",
    "load_action_library",
    "load_json",
    "load_settings",
    "load_task_directory",
    "load_task_directory_raw",
    "order_tasks",
    "resolve_path",
    "save_settings",
    "update_settings",
]
