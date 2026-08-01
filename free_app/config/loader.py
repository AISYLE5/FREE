"""任务目录、动作库与 ${var} 变量替换的加载逻辑。"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from free_app.core.action_schema import (
    ACTIONS_DIRECTORY_NAME,
    COMPOUND_TYPE,
    validate_action_params,
)
from free_app.core.models import Action, TaskDefinition


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@dataclass(frozen=True)
class TaskFileError:
    """无法加载而被跳过的任务文件。"""

    path: Path
    reason: str


def load_task_directory(
    directory: Path,
    variables: dict[str, Any] | None = None,
    actions_directory: Path | None = None,
) -> tuple[list[TaskDefinition], list[TaskFileError]]:
    """加载 ``directory`` 下所有顶层的 ``*.json`` 任务文件。

    损坏的文件被跳过并报告为 ``TaskFileError``，其余任务继续加载。目录本身
    必须存在，且至少包含一个可用任务，否则抛出异常。

    ``actions_directory``（默认 ``config/actions``）中的复合动作会在加载时
    展开为原子动作。
    """

    tasks, errors, _raw = load_task_directory_raw(
        directory, variables, actions_directory
    )
    return tasks, errors


def load_task_directory_raw(
    directory: Path,
    variables: dict[str, Any] | None = None,
    actions_directory: Path | None = None,
) -> tuple[list[TaskDefinition], list[TaskFileError], dict[str, dict[str, Any]]]:
    """同 :func:`load_task_directory`，并额外返回校验通过任务的原始 JSON。

    返回的 ``raw_by_id`` 以任务 id 为键、保存变量替换前的文件原文，供任务
    管理页做编辑数据源，避免编辑器把任务文件读第二遍。
    """

    if not directory.exists() or not directory.is_dir():
        raise FileNotFoundError(f"任务目录不存在: {directory}")
    files = sorted(directory.glob("*.json"))
    if not files:
        raise ValueError(f"任务目录中没有任务文件: {directory}")
    variables = variables or {}
    actions_path = actions_directory or directory.parent / ACTIONS_DIRECTORY_NAME
    library = load_action_library(actions_path)

    parsed: list[tuple[Path, TaskDefinition | None, str | None, dict[str, Any]]] = []
    for path in files:
        try:
            data = load_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            parsed.append((path, None, str(exc), {}))
            continue
        if not isinstance(data, dict):
            parsed.append((path, None, "任务文件必须是对象", {}))
            continue
        raw = data
        data = _substitute(data, variables)
        try:
            task = TaskDefinition.from_dict(data)
        except ValueError as exc:
            parsed.append((path, None, str(exc), {}))
            continue
        if not task.actions:
            parsed.append((path, None, "任务 actions 不能为空", {}))
            continue
        expanded_actions: list[Action] = []
        expansion_error: str | None = None
        for action in task.actions:
            sub_actions, expansion_error = _expand_action(
                action, library, variables, ()
            )
            if expansion_error is not None:
                break
            expanded_actions.extend(sub_actions)
        if expansion_error is not None:
            parsed.append((path, None, expansion_error, {}))
            continue
        task = replace(task, actions=tuple(expanded_actions))
        parsed.append((path, task, None, raw))

    id_counts: dict[str, int] = {}
    for _path, parsed_task, _reason, _raw in parsed:
        if parsed_task is not None:
            id_counts[parsed_task.id] = id_counts.get(parsed_task.id, 0) + 1

    tasks: list[TaskDefinition] = []
    errors: list[TaskFileError] = []
    raw_by_id: dict[str, dict[str, Any]] = {}
    for path, parsed_task, reason, raw in parsed:
        if parsed_task is None:
            errors.append(TaskFileError(path, reason or "任务文件无效"))
        elif id_counts[parsed_task.id] > 1:
            errors.append(TaskFileError(path, f"任务 id 重复: {parsed_task.id}"))
        elif path.stem != parsed_task.id:
            errors.append(
                TaskFileError(
                    path,
                    f"文件名必须与任务 id 一致: {path.name!r} != {parsed_task.id!r}",
                )
            )
        else:
            tasks.append(parsed_task)
            raw_by_id[parsed_task.id] = raw
    if not tasks:
        details = "；".join(f"{error.path.name}: {error.reason}" for error in errors)
        raise ValueError(f"任务目录中没有可用任务: {details}")
    return tasks, errors, raw_by_id


def load_action_library(directory: Path) -> dict[str, dict[str, Any]]:
    """从 ``directory`` 加载复合动作定义。

    返回“复合动作名 -> 原始定义 dict”的映射（含 ``steps`` 及其他自定义
    字段），任务加载器与任务管理页编辑器共用同一份内存形态。损坏的文件
    仍以文件名（去扩展名）为键记录，让引用它的任务能报告具体原因，而不是
    笼统的“不存在”。
    """

    library: dict[str, dict[str, Any]] = {}
    if not directory.exists():
        return library
    for path in sorted(directory.glob("*.json")):
        try:
            data = load_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            library[path.stem] = {"error": f"{path.name}: {exc}"}
            continue
        if not isinstance(data, dict):
            library[path.stem] = {"error": f"{path.name}: 复合动作文件必须是对象"}
            continue
        name = data.get("name")
        steps = data.get("steps")
        if not isinstance(name, str) or not name.strip():
            library[path.stem] = {"error": f"{path.name}: 缺少 name"}
            continue
        if not isinstance(steps, list) or not steps:
            library[path.stem] = {"error": f"{path.name}: steps 必须是非空列表"}
            continue
        library[name.strip()] = data
    return library


def _expand_action(
    action: Action,
    library: dict[str, dict[str, Any]],
    variables: dict[str, Any],
    stack: tuple[str, ...],
) -> tuple[list[Action], str | None]:
    """把一个动作展开为原子动作。

    复合动作引用递归解析，带循环引用检测与 ``${param}`` 替换。
    返回 ``(actions, error)``。
    """

    if action.type != COMPOUND_TYPE:
        errors = validate_action_params(action.type, action.parameters)
        if errors:
            return [], "；".join(errors)
        return [action], None
    name = str(action.parameters.get("name", "")).strip()
    if not name:
        return [], "复合动作缺少 name"
    definition = library.get(name)
    if definition is None:
        return [], f"复合动作不存在: {name}"
    if "error" in definition:
        return [], f"复合动作 {name} 已损坏: {definition['error']}"
    if name in stack:
        return [], f"复合动作循环引用: {' -> '.join((*stack, name))}"
    merged = dict(variables)
    outer_retries = action.parameters.get("retries")
    expanded: list[Action] = []
    for step in definition["steps"]:
        if not isinstance(step, dict):
            return [], f"复合动作 {name} 的步骤必须是对象"
        step_data = _substitute(step, merged)
        try:
            step_action = Action.from_dict(step_data)
        except ValueError as exc:
            return [], f"复合动作 {name} 步骤无效: {exc}"
        if outer_retries is not None:
            step_params = dict(step_action.parameters)
            step_params.setdefault("retries", outer_retries)
            step_action = replace(step_action, parameters=step_params)
        sub_actions, error = _expand_action(
            step_action, library, merged, (*stack, name)
        )
        if error is not None:
            return [], error
        expanded.extend(sub_actions)
    return expanded, None


def expand_action_for_run(
    action: dict[str, Any],
    library: dict[str, dict[str, Any]],
    variables: dict[str, Any] | None = None,
) -> tuple[list[Action], str | None]:
    """为单次运行解析占位符并递归展开一个动作。

    返回可直接交给引擎的原子动作，或一条错误信息。
    """

    variables = variables or {}
    try:
        # 不做标量强转：_substitute 对整串 ${var} 占位符已保留变量原始类型，
        # 其余字符串（含字面量 "123"/"true"）原样保留，避免误伤文本参数。
        substituted = _substitute(action, variables)
        parsed = Action.from_dict(substituted)
    except ValueError as exc:
        return [], str(exc)
    return _expand_action(parsed, library, variables, ())


def order_tasks(tasks: list[TaskDefinition], task_order: Any) -> list[TaskDefinition]:
    """按已保存的顺序排列任务，新增任务追加到末尾。"""

    by_id = {task.id: task for task in tasks}
    ordered: list[TaskDefinition] = []
    seen: set[str] = set()
    if isinstance(task_order, list):
        for task_id in task_order:
            if not isinstance(task_id, str) or task_id in seen:
                continue
            task = by_id.get(task_id)
            if task is not None:
                ordered.append(task)
                seen.add(task_id)
    ordered.extend(task for task in tasks if task.id not in seen)
    return ordered


def _placeholder_key(stripped: str) -> str | None:
    """整串恰好是一个 ${key} 占位符时返回其中的 key，否则返回 ``None``。"""

    if stripped.startswith("${") and stripped.endswith("}"):
        return stripped[2:-1]
    return None


def _substitute(value: Any, variables: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {key: _substitute(item, variables) for key, item in value.items()}
    if isinstance(value, list):
        result: list[Any] = []
        for item in value:
            stripped = item.strip() if isinstance(item, str) else ""
            key = _placeholder_key(stripped)
            replacement = variables.get(key) if key else None
            if isinstance(replacement, list):
                result.extend(_substitute(part, variables) for part in replacement)
            else:
                result.append(_substitute(item, variables))
        return result
    if isinstance(value, str):
        stripped = value.strip()
        key = _placeholder_key(stripped)
        replacement = variables.get(key) if key is not None else None
        if key is not None and replacement is not None:
            # 整串占位符：直接返回变量的原始类型（数字/布尔原样保留），
            # 避免后续类型强转把原本就是 "123"/"true" 的文本参数误伤。
            if isinstance(replacement, list):
                return [_substitute(part, variables) for part in replacement]
            return replacement
        replaced = value
        for key, replacement in variables.items():
            if replacement is None:
                # None 不是可插入的文本；保留原占位符，避免注入字面量 "None"。
                continue
            if isinstance(replacement, list):
                text = ", ".join(str(item) for item in replacement)
            elif isinstance(replacement, bool):
                text = "true" if replacement else "false"
            else:
                text = str(replacement)
            replaced = replaced.replace("${" + key + "}", text)
        return replaced
    return value
