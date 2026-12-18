from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# 复合动作库目录名（相对 config/）
ACTIONS_DIRECTORY_NAME = "actions"

# 原子动作类型（引擎直接执行的最小动作；复合动作在加载期展开为它们）
ATOMIC_TYPES = (
    "launch",
    "stop",
    "wait",
    "back",
    "click",
    "swipe",
    "swipe_until",
    "branch",
    "capture_screenshot",
)
ATOMIC_TYPE_SET = set(ATOMIC_TYPES)

# 「重试次数」只挂在「发一条 ADB 命令」就能收尾的动作上：这类动作失败
# 只会是命令/设备层面掉了，重连后再发一次是干净的，重复执行也没有副作用。
# 凡是自带等待或次数上限的动作都不配这个旋钮：
# - click 的失败是「超时内没找到目标」，重试等于把 timeout_seconds 乘 (retries+1)；
# - swipe_until 的失败是「滑动 max_iterations 次仍没找到」，重试会把用户设定的
#   上限乘掉（max_iterations=2 + retries=2 实际滑了 6 次）；
# - branch 的失败来自内部子步骤，重试会把已经跑成功的子步骤再跑一遍
#   （实测 retries=2 时成功的子步骤被执行 3 次）；
# - wait 只会被停止请求打断，永远走不到重试分支。
# capture_screenshot 也带这个字段，但它在处理器内部重试、耗尽后不抛错，
# 见 SCREENSHOT_SPECS 的说明。
# 同一个效果只留一个旋钮，否则界面上的数字与实际行为对不上。
RETRYABLE_TYPES = (
    "stop",
    "back",
    "swipe",
    "launch",
    "capture_screenshot",
)

COMPOUND_TYPE = "compound"

TEXT_MATCH_MODES = ("exact", "fuzzy")
DETECT_LOCATES = ("ocr", "ui")
DETECT_TARGETS = ("text", "resource_id")
CLICK_LOCATES = ("ui", "ocr", "coordinate")
CLICK_UI_TARGETS = ("text", "resource_id")


@dataclass(frozen=True)
class ParamSpec:
    key: str
    label: str
    kind: str = "text"  # 取值类型：文本 | 数字 | 布尔 | 列表 | 选项
    required: bool = False
    default: Any = None
    options: tuple[str, ...] = ()
    placeholder: str = ""
    minimum: float | None = None  # number 类型的最小值（含）


# 默认重试 2 次：ADB 通道偶发掉线是常态，重连后重发一条命令几乎没有代价；
# 单次尝试则意味着一次抖动就让整个任务失败，得从头再跑一遍。
# 标签写成「失败后重试(次)」而不是「重试次数」：后者看不出这个数字是「总共几次」
# 还是「额外再试几次」，而重试的实际语义是只有失败才会发生。
RETRIES_SPEC = ParamSpec("retries", "失败后重试(次)", "number", default=2, minimum=0)


def _with_retries(specs: tuple[ParamSpec, ...]) -> tuple[ParamSpec, ...]:
    return (*specs, RETRIES_SPEC)


def _polling_specs(timeout: int, interval: float) -> tuple[ParamSpec, ...]:
    """返回 click/branch/swipe_until 共用的 timeout/interval 轮询参数规格。"""
    return (
        ParamSpec("timeout_seconds", "超时(秒)", "number", default=timeout, minimum=0),
        ParamSpec(
            "interval_seconds", "轮询间隔(秒)", "number", default=interval, minimum=0
        ),
    )


_NUMBER_TYPES = (int, float)


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: Any, minimum: float | None = None) -> bool:
    """数字（bool 不算）、必须有限，且可选地不低于 ``minimum``。

    非有限的 ``inf``/``nan`` 在此被拒绝，保证它们不会进入引擎的
    deadline/休眠计算（与 ``helpers.number_setting`` 一致）。
    """

    if isinstance(value, bool) or not isinstance(value, _NUMBER_TYPES):
        return False
    if not math.isfinite(value):
        return False
    return minimum is None or value >= minimum


def _list_of_text(value: Any, *, allow_empty: bool = False) -> bool:
    return (
        isinstance(value, list)
        and (allow_empty or bool(value))
        and all(isinstance(item, str) and item.strip() for item in value)
    )


def _compound_ref(value: Any) -> bool:
    """分支参数：复合动作名。"""

    return _text(value)


def _branch_cases(value: Any) -> bool:
    """branch 的 cases：非空列表，每项含 equals 与 then。"""

    if not isinstance(value, list) or not value:
        return False
    return all(
        isinstance(case, dict)
        and "equals" in case
        and _compound_ref(case.get("then"))
        for case in value
    )


# 各类型参数的必填/可选校验分发表。每个校验器接收
# ``(item, spec)``；``spec`` 仅对 ``select`` 类型有意义。
_REQUIRED_VALIDATORS: dict[str, Callable[[Any, ParamSpec], bool]] = {
    "text": lambda item, spec: _text(item),
    "number": lambda item, spec: _number(item, spec.minimum),
    "list": lambda item, spec: _list_of_text(item),
    "cases": lambda item, spec: _branch_cases(item),
    "select": lambda item, spec: _text(item) and str(item) in spec.options,
}

_OPTIONAL_VALIDATORS: dict[str, Callable[[Any, ParamSpec], bool]] = {
    "text": lambda item, spec: isinstance(item, str),
    "number": lambda item, spec: _number(item, spec.minimum),
    "list": lambda item, spec: _list_of_text(item, allow_empty=True),
    "cases": lambda item, spec: _branch_cases(item),
    "select": lambda item, spec: isinstance(item, str) and item in spec.options,
}


CLICK_SPECS: dict[str, tuple[ParamSpec, ...]] = {
    "ui_text": (
        ParamSpec(
            "texts",
            "目标文本",
            "list",
            required=True,
            placeholder="例如：签到,领取",
        ),
        ParamSpec(
            "skip_if_texts", "跳过条件", "list", placeholder="例如：已签到,已领取"
        ),
        ParamSpec(
            "match_mode",
            "匹配方式",
            "select",
            default="exact",
            options=TEXT_MATCH_MODES,
        ),
        *_polling_specs(15, 0.5),
    ),
    "ui_resource_id": (
        ParamSpec("resource_id", "Resource ID", "text", required=True),
        *_polling_specs(15, 0.5),
    ),
    "ocr": (
        ParamSpec(
            "texts",
            "需要 OCR 确认的文本",
            "list",
            required=True,
            placeholder="例如：签到,领取",
        ),
        ParamSpec(
            "skip_if_texts", "跳过条件", "list", placeholder="例如：已签到,已领取"
        ),
        ParamSpec(
            "match_mode",
            "匹配方式",
            "select",
            default="exact",
            options=TEXT_MATCH_MODES,
        ),
        *_polling_specs(15, 0.5),
    ),
    # 坐标点击没有可失败之处，也不带重试。
    "coordinate": (
        ParamSpec("x", "X 坐标", "number", required=True, minimum=0),
        ParamSpec("y", "Y 坐标", "number", required=True, minimum=0),
    ),
}


def _branch_text_specs() -> tuple[ParamSpec, ...]:
    """branch 的 ocr / ui_text 定位规格。

    branch 把「检测」和「按命中的文本分派」合成一步：一次扫描，
    命中哪条文本就跑哪个分支，不必再单独写 detect + 多个 if。
    """

    return (
        ParamSpec(
            "texts", "目标文本", "list", required=True, placeholder="例如：签到,领取"
        ),
        ParamSpec(
            "match_mode",
            "匹配方式",
            "select",
            default="exact",
            options=TEXT_MATCH_MODES,
        ),
        ParamSpec("cases", "分支", "cases", required=True),
        *_polling_specs(30, 1),
    )


BRANCH_SPECS: dict[str, tuple[ParamSpec, ...]] = {
    "ocr": _branch_text_specs(),
    "ui_text": _branch_text_specs(),
    "ui_resource_id": (
        ParamSpec("resource_id", "Resource ID", "text", required=True),
        ParamSpec("cases", "分支", "cases", required=True),
        *_polling_specs(30, 1),
    ),
}

# 退出/启动的目标应用永远是任务顶层 package：TaskDefinition 已强制动作里的
# package 必须与之一致，所以「目标应用包名」这个输入框只有两种取值——留空，
# 或者填一个必须等于任务包名的字符串。两种等价，等于没有这个参数。
# 启动与退出是对称的一对：各发一条 ADB 命令，用通用的「重试次数」
# （与返回/滑动同一套语义），命令之后再等一段时间让系统缓过来。
# 等待是必要的：拉起/杀掉进程后包名或界面不会立刻稳定，紧接着的动作
# （尤其是读前台包名、抓 UI 树）会撞到中间状态。
LIFECYCLE_SPECS: dict[str, tuple[ParamSpec, ...]] = {
    "stop": _with_retries(
        (
            ParamSpec(
                "wait_seconds", "退出后等待(秒)", "number", default=5, minimum=0
            ),
        )
    ),
    "launch": _with_retries(
        (
            ParamSpec(
                "wait_seconds", "启动后等待(秒)", "number", default=5, minimum=0
            ),
        )
    ),
    "wait": (ParamSpec("seconds", "等待秒数", "number", default=1, minimum=0),),
    "back": _with_retries(()),
}

# 滑动起点/终点/时长参数：swipe 与 swipe_until 共用一份。
_SWIPE_COMMON_PARAMS = (
    ParamSpec("x1", "起点 X", "number", required=True, minimum=0),
    ParamSpec("y1", "起点 Y", "number", required=True, minimum=0),
    ParamSpec("x2", "终点 X", "number", required=True, minimum=0),
    ParamSpec("y2", "终点 Y", "number", required=True, minimum=0),
    ParamSpec("duration_ms", "时长(毫秒)", "number", default=300, minimum=0),
)

SWIPE_SPECS = _with_retries(_SWIPE_COMMON_PARAMS)

# swipe_until 的 ocr / ui_text 定位规格完全相同。
_SWIPE_UNTIL_TEXT_SPECS = _SWIPE_COMMON_PARAMS + (
    ParamSpec(
        "texts", "目标文本", "list", required=True, placeholder="例如：签到,领取"
    ),
    ParamSpec(
        "match_mode", "匹配方式", "select", default="exact", options=TEXT_MATCH_MODES
    ),
    *_polling_specs(10, 1),
    ParamSpec("max_iterations", "最大滑动次数", "number", default=5, minimum=1),
)

SWIPE_UNTIL_SPECS: dict[str, tuple[ParamSpec, ...]] = {
    "ocr": _SWIPE_UNTIL_TEXT_SPECS,
    "ui_text": _SWIPE_UNTIL_TEXT_SPECS,
    "ui_resource_id": _SWIPE_COMMON_PARAMS
    + (
        ParamSpec("resource_id", "Resource ID", "text", required=True),
        *_polling_specs(10, 1),
        ParamSpec("max_iterations", "最大滑动次数", "number", default=5, minimum=1),
    ),
}

# 截图只留「失败后重试(次)」：它没有别的可配项，而截屏偶发失败（设备忙、
# ADB 抖动）重发一次往往就好了。重试在处理器内部完成，耗尽后只记日志、
# 不抛错——截图只是留证据，不该因为没截到就让整个任务失败。
SCREENSHOT_SPECS = _with_retries(())


# 静态动作类型到参数规格的查表。click/branch/swipe_until 是动态解析的，
# 因为它们的规格依赖 locate/target 参数；其余类型均为固定规格。
_TYPE_SPECS: dict[str, tuple[ParamSpec, ...]] = {
    "swipe": SWIPE_SPECS,
    "capture_screenshot": SCREENSHOT_SPECS,
    **LIFECYCLE_SPECS,
}


# 动态解析规格的动作类型：规格依赖 locate/target 参数。
_LOCATE_ACTION_SPECS: dict[str, dict[str, tuple[ParamSpec, ...]]] = {
    "click": CLICK_SPECS,
    "branch": BRANCH_SPECS,
    "swipe_until": SWIPE_UNTIL_SPECS,
}


def _locatespecs_for(action_type: str, params: dict[str, Any]) -> tuple[ParamSpec, ...]:
    specs = _LOCATE_ACTION_SPECS[action_type]
    locate, target = resolve_locate_target(action_type, params)
    if locate == "ui":
        return specs.get(f"ui_{target}", specs["ui_text"])
    return specs.get(locate, specs["ocr"])


def specs_for(action_type: str, params: dict[str, Any]) -> tuple[ParamSpec, ...]:
    if action_type in _LOCATE_ACTION_SPECS:
        return _locatespecs_for(action_type, params)
    return _TYPE_SPECS.get(action_type, ())


def action_uses_ocr(action_type: str, params: dict[str, Any]) -> bool:
    """检查动作及其已展开的分支步骤是否可能需要 OCR。"""

    if action_type not in _LOCATE_ACTION_SPECS:
        return False
    locate, _target = resolve_locate_target(action_type, params)
    if locate == "ocr":
        return True
    if action_type == "branch":
        for case in params.get("cases") or []:
            steps = case.get("then") if isinstance(case, dict) else None
            if isinstance(steps, list) and any(
                isinstance(step, dict) and action_uses_ocr(step.get("type", ""), step)
                for step in steps
            ):
                return True
    return False


def _allowed_parameter_keys(action_type: str, params: dict[str, Any]) -> set[str]:
    """该动作在当前参数组合下真正接受的键。

    定位类动作的规格随 locate/target 变化：坐标点击只有 x/y，OCR 点击才有
    texts/match_mode。若按所有变体的并集放行，就能存下「locate=coordinate
    却带 texts」这种永远不会被读取的参数。这里按同样的解析结果收窄。
    """

    if action_type in _LOCATE_ACTION_SPECS:
        keys = {"locate"} | {spec.key for spec in specs_for(action_type, params)}
        # target 只在 UI 定位下有含义：OCR / 坐标会把它解析成空串。
        locate, _target = resolve_locate_target(action_type, params)
        if locate == "ui":
            keys.add("target")
        return keys
    return {spec.key for spec in specs_for(action_type, params)}


def resolve_locate_target(action_type: str, params: dict[str, Any]) -> tuple[str, str]:
    """解析 click/branch/swipe_until 使用的 locate（及 ui target）默认值。

    返回 ``(locate, target)``。``locate`` 解析为 ``"ui"`` 时 target 默认
    ``"text"``；否则 target 保持原始字符串（默认 ``""``），因为对非 ui
    定位而言它没有意义。
    """
    if action_type not in _LOCATE_ACTION_SPECS:
        return "", ""
    default_locate = "ui" if action_type == "click" else "ocr"
    # 显式 null 与缺失同义（回退默认）；非字符串值仍会经校验报错，不静默吞掉。
    raw_locate = params.get("locate")
    locate = default_locate if raw_locate is None else str(raw_locate)
    if locate == "ui":
        raw_target = params.get("target")
        target = "text" if raw_target is None else str(raw_target)
    else:
        raw_target = params.get("target")
        target = "" if raw_target is None else str(raw_target)
    return locate, target


def _validate_locate_target(
    action_type: str, params: dict[str, Any], errors: list[str]
) -> None:
    """校验 click/branch/swipe_until 的 locate/target 组合。"""

    if action_type not in _LOCATE_ACTION_SPECS:
        return
    locate, target = resolve_locate_target(action_type, params)
    locates, ui_targets = (
        (CLICK_LOCATES, CLICK_UI_TARGETS)
        if action_type == "click"
        else (DETECT_LOCATES, DETECT_TARGETS)
    )
    if locate not in locates:
        errors.append(f"{action_type} 的 locate 必须是 {'/'.join(locates)} 之一")
    elif locate == "ui" and target not in ui_targets:
        errors.append(f"{action_type} ui 的 target 必须是 {'/'.join(ui_targets)} 之一")


def validate_action_params(action_type: str, params: dict[str, Any]) -> list[str]:
    """返回一个动作的校验错误列表（合法时为空）。"""

    if action_type == "compound":
        errors = []
        name = params.get("name")
        if not _text(name):
            errors.append("复合动作缺少 name")
        # 复合动作本身不执行，也没有自己的重试：重试由内部每个步骤各自的
        # 「失败后重试(次)」负责。曾经在这里提供一个下放值，但它在界面上不显示，
        # 语义还与步骤自己的值叠加，容易两头都配却只生效一个。
        unknown = [
            key for key in params if key not in {"name", "description"}
        ]
        if unknown:
            errors.append(
                f"compound 不支持参数: {', '.join(str(key) for key in sorted(unknown))}"
            )
        return errors
    if action_type not in ATOMIC_TYPE_SET:
        return [f"未知动作类型: {action_type}"]

    errors = []
    _validate_locate_target(action_type, params, errors)
    for spec in specs_for(action_type, params):
        value = params.get(spec.key)
        if spec.required:
            # 缺失 → 必填项；存在但类型/取值非法 → 格式不正确（避免误导）。
            if value is None:
                errors.append(f"{spec.label}（{spec.key}）为必填项")
            elif not _REQUIRED_VALIDATORS[spec.kind](value, spec):
                errors.append(f"{spec.label}（{spec.key}）格式不正确")
            continue
        if value is None:
            continue
        valid = _OPTIONAL_VALIDATORS[spec.kind](value, spec)
        if not valid:
            errors.append(f"{spec.label}（{spec.key}）格式不正确")
    if action_type == "branch":
        for index, case in enumerate(params.get("cases") or []):
            if not isinstance(case, dict):
                errors.append(f"branch cases[{index}] 必须是对象")
                continue
            if not _text(case.get("equals")) and not isinstance(
                case.get("equals"), bool
            ):
                errors.append(f"branch cases[{index}] 缺少 equals")
            if not _text(case.get("then")):
                errors.append(f"branch cases[{index}].then 不能为空")
    allowed = _allowed_parameter_keys(action_type, params) | {"description"}
    unknown = [key for key in params if key not in allowed]
    if unknown:
        errors.append(
            f"{action_type} 不支持参数: {', '.join(str(key) for key in sorted(unknown))}"
        )
    return errors


def effective_parameters(action_type: str, params: dict[str, Any]) -> dict[str, Any]:
    """把文档声明的默认值填入参数，不覆盖用户已设置的值（显式 null 视同未设置）。"""

    effective = dict(params)
    if action_type in ("click", "branch", "swipe_until"):
        locate, target = resolve_locate_target(action_type, effective)
        # 显式 null 也覆盖为解析出的默认值，保证校验与执行读到同一形态。
        if effective.get("locate") is None:
            effective["locate"] = locate
        if effective.get("locate") == "ui" and effective.get("target") is None:
            effective["target"] = target
    for spec in specs_for(action_type, effective):
        if spec.default is not None and effective.get(spec.key) is None:
            effective[spec.key] = spec.default
    return effective


def _join_text_values(value: Any) -> str:
    """把文本目标（单个字符串或列表）渲染成便于阅读的文本。"""

    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value) or "-"
    text = str(value).strip()
    return text or "-"


def describe_action(action_type: str, params: dict[str, Any]) -> str:
    """生成用于日志和编辑器的简短可读描述。"""

    effective = effective_parameters(action_type, params)
    if action_type == "click":
        locate = str(effective.get("locate", "ui"))
        if locate == "ui":
            target = str(effective.get("target", "text"))
            if target == "text":
                suffix = "（模糊）" if effective.get("match_mode") == "fuzzy" else ""
                return (
                    f"UI 点击文本: {_join_text_values(effective.get('texts', ''))}{suffix}"
                )
            return f"UI 点击控件: {effective.get('resource_id', '')}"
        if locate == "ocr":
            suffix = "（模糊）" if effective.get("match_mode") == "fuzzy" else ""
            return (
                f"OCR 点击文本: {_join_text_values(effective.get('texts', ''))}{suffix}"
            )
        return f"点击坐标: ({effective.get('x', '')}, {effective.get('y', '')})"
    if action_type == "swipe":
        return "滑动"
    if action_type == "swipe_until":
        locate = str(effective.get("locate", "ocr"))
        if locate == "ui":
            target = str(effective.get("target", "text"))
            if target == "resource_id":
                return f"滑动直到 UI 控件: {effective.get('resource_id', '')}"
            suffix = "（模糊）" if effective.get("match_mode") == "fuzzy" else ""
            return f"滑动直到 UI 文本: {_join_text_values(effective.get('texts', ''))}{suffix}"
        suffix = "（模糊）" if effective.get("match_mode") == "fuzzy" else ""
        return f"滑动直到 OCR 文本: {_join_text_values(effective.get('texts', ''))}{suffix}"
    if action_type == "branch":
        locate = str(effective.get("locate", "ocr"))
        source = "UI" if locate == "ui" else "OCR"
        texts = _join_text_values(effective.get("texts", ""))
        cases = effective.get("cases")
        count = len(cases) if isinstance(cases, list) else 0
        return f"{source} 分支: {texts}（{count} 路）"
    if action_type == "stop":
        return "退出应用"
    if action_type == "launch":
        return "启动应用"
    if action_type == "wait":
        return f"等待 {effective.get('seconds', 1)} 秒"
    if action_type == "back":
        return "返回"
    if action_type == "capture_screenshot":
        return "截图"
    if action_type == "compound":
        return f"复合动作: {effective.get('name', '')}"
    return action_type
