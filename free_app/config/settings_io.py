"""设置文件的读写：加载、模板生成、保存与单点读-改-写。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from free_app.core.helpers import write_json_file

from .loader import load_json
from .settings_schema import _sanitize_settings


def load_settings(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"配置文件不存在: {path}")
    loaded = load_json(path)
    if not isinstance(loaded, dict):
        raise ValueError(f"配置文件必须是对象: {path}")

    return _sanitize_settings(dict(loaded))


def ensure_settings_file(path: Path, template_path: Path | None = None) -> bool:
    """缺失设置文件时，用随附的示例配置创建用户的设置文件。

    成功新建时返回 ``True``；已存在的用户配置绝不覆盖。
    """

    if path.exists():
        return False
    template = template_path or path.with_name("settings.example.json")
    if not template.exists():
        raise FileNotFoundError(
            f"配置文件不存在，且找不到默认配置模板: {path} / {template}"
        )
    loaded = load_json(template)
    if not isinstance(loaded, dict):
        raise ValueError(f"默认配置模板必须是对象: {template}")
    save_settings(path, loaded)
    return True


def save_settings(path: Path, settings: dict[str, Any]) -> None:
    """原子写入设置文件，崩溃也不会留下被截断的文件。"""
    write_json_file(path, settings)


def update_settings(path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    """把 ``updates`` 合并进磁盘上的设置文件（读取-修改-写入）。

    以磁盘内容为基准合并，避免覆盖其他页面刚写入的键；写入前做一次完整
    清洗，返回清洗后的完整设置，可直接作为调用方内存中的新快照。
    """

    persisted = load_json(path) if path.exists() else {}
    if not isinstance(persisted, dict):
        raise ValueError(f"配置文件必须是对象: {path}")
    persisted.update(updates)
    sanitized = _sanitize_settings(persisted)
    save_settings(path, sanitized)
    return sanitized


def resolve_path(value: str | None, base_directory: Path) -> Path:
    if not value:
        return base_directory
    path = Path(value)
    return path if path.is_absolute() else base_directory / path
