"""设置文件的默认值、白名单与清洗规则（配置清洗的唯一实现）。"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from free_app.core.constants import MAX_OUTPUT_FILE_LIMIT, MAX_TASK_EXECUTION_COUNT

SMTP_SECURITY_LEVELS = {"ssl", "starttls"}

OCR_DOWNLOAD_SOURCES = ("auto", "baidu", "modelscope", "huggingface")

# 设置默认值（settings.example.json 与设置页共用同一来源）。
DEFAULT_SMTP_HOST = "smtp.qq.com"

DEFAULT_SMTP_PORT = 465

DEFAULT_SMTP_SECURITY = "ssl"

DEFAULT_SMTP_TIMEOUT_SECONDS = 20

DEFAULT_SUBJECT_PREFIX = "FREE"

DEFAULT_NOTIFY_ON = ["success", "failed", "stopped"]

DEFAULT_CLEANUP_MODE = "recycle"

DEFAULT_MAX_LOG_FILES = -1

DEFAULT_MAX_SCREENSHOT_FILES = -1

NATIVE_SETTING_KEYS = {
    "adb_path",
    "mumu_cli_path",
    "mumu_vm_index",
    "auto_start_mumu",
    "close_mumu_after_run",
    "close_mumu_app_after_run",
    "mumu_start_timeout_seconds",
    "mumu_poll_interval_seconds",
    "mumu_command_timeout_seconds",
    "cleanup_after_task",
    "cleanup_delay_seconds",
    "task_order",
    "qq_group_name",
    "mumu_directory",
    "command_timeout_seconds",
    "log_directory",
    "screenshot_directory",
    "ocr_model_directory",
    "ocr_det_model",
    "ocr_rec_model",
    "email_notification",
    "max_log_files",
    "max_screenshot_files",
    "cleanup_mode",
    "task_execution_counts",
    "ocr_download_source",
    "log_foreground_package",
    "respect_today_completion",
}

NATIVE_EMAIL_KEYS = {
    "enabled",
    "smtp_host",
    "smtp_port",
    "smtp_security",
    "smtp_username",
    "smtp_password",
    "recipients",
    "subject_prefix",
    "notify_on",
    "smtp_timeout_seconds",
}


def _native_bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _native_number(value: Any, default: float, *, integer: bool = False) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if not math.isfinite(value):
        return default
    if integer and isinstance(value, float) and not value.is_integer():
        return default
    return int(value) if integer else float(value)


def _sanitize_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """清洗项目配置文件中的各项取值。"""

    sanitized: dict[str, Any] = {
        key: value for key, value in settings.items() if key in NATIVE_SETTING_KEYS
    }
    string_defaults = {
        "log_directory": "logs",
        "screenshot_directory": "screenshots",
        "ocr_model_directory": "models",
        "cleanup_mode": DEFAULT_CLEANUP_MODE,
    }
    for key, fallback in string_defaults.items():
        value = sanitized.get(key)
        if not isinstance(value, str) or not value.strip():
            sanitized[key] = fallback

    source = sanitized.get("ocr_download_source")
    sanitized["ocr_download_source"] = (
        source if source in OCR_DOWNLOAD_SOURCES else "auto"
    )

    for key in (
        "adb_path",
        "mumu_cli_path",
        "qq_group_name",
    ):
        if not isinstance(sanitized.get(key), str):
            sanitized[key] = ""

    bool_defaults = {
        "auto_start_mumu": True,
        "close_mumu_after_run": False,
        "close_mumu_app_after_run": False,
        "log_foreground_package": False,
        # 「执行全部」是否只跑今日未完成的任务（完成记录见 task_completions.py）。
        "respect_today_completion": False,
    }
    for key, flag_default in bool_defaults.items():
        sanitized[key] = _native_bool(sanitized.get(key), flag_default)

    # 任务结束后是否清理 App 及等待时长尊重配置文件（settings.example.json
    # 默认 true / 5），app_lifecycle 的 False 分支按此生效。
    sanitized["cleanup_after_task"] = _native_bool(
        sanitized.get("cleanup_after_task"), True
    )
    sanitized["cleanup_delay_seconds"] = max(
        0,
        int(_native_number(sanitized.get("cleanup_delay_seconds"), 5, integer=True)),
    )
    # 未配置 MuMu 安装目录时从 adb_path 推导（nx_main/shell 形态取上级目录）。
    mumu_directory = sanitized.get("mumu_directory")
    if not isinstance(mumu_directory, str) or not mumu_directory.strip():
        sanitized["mumu_directory"] = _derive_mumu_directory(sanitized)

    # MuMu 启动/轮询/命令超时与 ADB 命令超时固定写死，界面不提供入口，也不随配置文件变化。
    sanitized["mumu_start_timeout_seconds"] = 30
    sanitized["mumu_poll_interval_seconds"] = 3
    sanitized["mumu_command_timeout_seconds"] = 10
    sanitized["command_timeout_seconds"] = 10

    numeric_defaults = {
        "mumu_vm_index": (0, True),
        "max_log_files": (DEFAULT_MAX_LOG_FILES, True),
        "max_screenshot_files": (DEFAULT_MAX_SCREENSHOT_FILES, True),
    }
    for key, (numeric_default, integer) in numeric_defaults.items():
        sanitized[key] = _native_number(
            sanitized.get(key), numeric_default, integer=integer
        )

    execution_counts = sanitized.get("task_execution_counts")
    if not isinstance(execution_counts, dict):
        execution_counts = {}
    normalized_execution_counts: dict[str, int] = {}
    for task_id, value in execution_counts.items():
        if not isinstance(task_id, str) or not task_id.strip():
            continue
        count = _native_number(value, -1, integer=True)
        if count < 0:
            continue
        normalized_execution_counts[task_id] = int(
            min(MAX_TASK_EXECUTION_COUNT, max(0, count))
        )
    sanitized["task_execution_counts"] = normalized_execution_counts

    # 是否保存截图由 max_screenshot_files 控制：0 = 不保存，负数 = 不限制，正数 = 保留最新 N 个。
    sanitized["max_log_files"] = min(
        MAX_OUTPUT_FILE_LIMIT, max(-1, sanitized["max_log_files"])
    )
    sanitized["max_screenshot_files"] = min(
        MAX_OUTPUT_FILE_LIMIT, max(-1, sanitized["max_screenshot_files"])
    )

    cleanup_mode = sanitized.get("cleanup_mode")
    if cleanup_mode not in {"recycle", "permanent"}:
        sanitized["cleanup_mode"] = "recycle"

    sanitized["email_notification"] = _sanitize_email(sanitized)
    return sanitized


def _sanitize_email(settings: dict[str, Any]) -> dict[str, Any]:
    """清洗设置文件中的 ``email_notification`` 配置块。"""

    email = settings.get("email_notification")
    email = dict(email) if isinstance(email, dict) else {}
    email = {key: value for key, value in email.items() if key in NATIVE_EMAIL_KEYS}
    email["enabled"] = _native_bool(email.get("enabled"), False)

    smtp_host = email.get("smtp_host")
    email["smtp_host"] = (
        smtp_host.strip()
        if isinstance(smtp_host, str) and smtp_host.strip()
        else DEFAULT_SMTP_HOST
    )
    email["smtp_port"] = max(
        1,
        min(
            65535,
            int(
                _native_number(email.get("smtp_port"), DEFAULT_SMTP_PORT, integer=True)
            ),
        ),
    )
    security = email.get("smtp_security")
    security = (
        security.strip().lower()
        if isinstance(security, str)
        and security.strip().lower() in SMTP_SECURITY_LEVELS
        else DEFAULT_SMTP_SECURITY
    )
    email["smtp_security"] = security
    username = email.get("smtp_username", "")
    email["smtp_username"] = username if isinstance(username, str) else ""
    password = email.get("smtp_password", "")
    email["smtp_password"] = password if isinstance(password, str) else ""
    recipients = email.get("recipients", [])
    email["recipients"] = (
        [item.strip() for item in recipients if isinstance(item, str) and item.strip()]
        if isinstance(recipients, list)
        else []
    )
    subject_prefix = email.get("subject_prefix", DEFAULT_SUBJECT_PREFIX)
    email["subject_prefix"] = (
        subject_prefix.strip()
        if isinstance(subject_prefix, str) and subject_prefix.strip()
        else DEFAULT_SUBJECT_PREFIX
    )
    notify_on = email.get("notify_on", DEFAULT_NOTIFY_ON)
    email["notify_on"] = (
        [item for item in notify_on if isinstance(item, str)]
        if isinstance(notify_on, list)
        else DEFAULT_NOTIFY_ON
    )
    email["smtp_timeout_seconds"] = max(
        1,
        int(
            _native_number(
                email.get("smtp_timeout_seconds"),
                DEFAULT_SMTP_TIMEOUT_SECONDS,
                integer=True,
            )
        ),
    )
    return email


def _derive_mumu_directory(settings: dict[str, Any]) -> str:
    """从配置的 adb.exe 路径推导 MuMu 安装目录。"""

    adb_value = settings.get("adb_path")
    if isinstance(adb_value, str) and adb_value.strip():
        path = Path(adb_value.strip())
        if path.name.lower() == "adb.exe" and path.parent.name.lower() in {
            "nx_main",
            "shell",
        }:
            return str(path.parent.parent)
        return str(path.parent)
    return ""
