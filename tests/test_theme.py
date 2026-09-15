"""设计令牌的约束：配色清单的长度、对比度与可分辨性。

这些断言把"配色收敛"变成可执行的门槛：令牌数量只能减少不能增加，
每个前景/背景组合都必须满足 WCAG AA，任何两个令牌都不能近似到
肉眼分辨不出——否则它们就该合并成一个。
"""

from __future__ import annotations

import re
from itertools import combinations
from pathlib import Path

import free_app.ui.theme as theme

THEME_PATH = Path(theme.__file__)

# 允许的最大令牌数。收敛配色时下调这个数字，新增令牌必须先说明理由。
MAX_COLOR_TOKENS = 30
# 两个令牌之间的最小感知距离（CIELAB ΔE）。低于此值说明它们指同一个颜色。
MIN_TOKEN_DELTA_E = 3.5
# 正文与说明文字的最小对比度（WCAG AA）。
MIN_TEXT_CONTRAST = 4.5


def _color_tokens() -> dict[str, str]:
    source = THEME_PATH.read_text(encoding="utf-8")
    return {
        name: value.lower()
        for name, value in re.findall(r'^([A-Z][A-Z0-9_]*)\s*=\s*"(#[0-9a-fA-F]{6})"', source, re.M)
    }


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _luminance(value: str) -> float:
    def channel(raw: int) -> float:
        ratio = raw / 255
        return ratio / 12.92 if ratio <= 0.03928 else ((ratio + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(raw) for raw in _rgb(value))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(foreground: str, background: str) -> float:
    high, low = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _lab(value: str) -> tuple[float, float, float]:
    def channel(raw: int) -> float:
        ratio = raw / 255
        return ratio / 12.92 if ratio <= 0.04045 else ((ratio + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(raw) for raw in _rgb(value))
    x = (red * 0.4124 + green * 0.3576 + blue * 0.1805) / 0.95047
    y = red * 0.2126 + green * 0.7152 + blue * 0.0722
    z = (red * 0.0193 + green * 0.1192 + blue * 0.9505) / 1.08883

    def curve(raw: float) -> float:
        return raw ** (1 / 3) if raw > 0.008856 else 7.787 * raw + 16 / 116

    return 116 * curve(y) - 16, 500 * (curve(x) - curve(y)), 200 * (curve(y) - curve(z))


def _delta_e(first: str, second: str) -> float:
    return sum((a - b) ** 2 for a, b in zip(_lab(first), _lab(second))) ** 0.5


def test_color_token_count_stays_small() -> None:
    tokens = _color_tokens()
    assert len(tokens) <= MAX_COLOR_TOKENS, (
        f"配色令牌已增至 {len(tokens)} 个（上限 {MAX_COLOR_TOKENS}）。"
        "新增颜色前先确认现有色阶无法表达该语义。"
    )


# 同角色内不允许出现两个肉眼分不清的令牌。跨角色的近似是设计意图：
# 分隔线本来就该贴近它所在的底色，纯白也同时是卡片底与按钮文字。
_ROLE_GROUPS = (
    ("TEXT", "TEXT_LABEL", "TEXT_MUTED"),
    ("SURFACE_PAGE", "SURFACE_SECTION", "SURFACE_CARD"),
    ("BORDER_SOFT", "BORDER", "BORDER_STRONG"),
    ("BRAND_TINT_SOFT", "BRAND_TINT", "BRAND_TINT_STRONG"),
    ("BRAND", "BRAND_DARK", "BRAND_DEEP"),
    ("DANGER_SOLID", "DANGER_SOLID_HOVER", "DANGER_SOLID_PRESSED"),
)


def test_no_two_tokens_are_indistinguishable() -> None:
    """同一角色内的令牌必须互相看得出来，否则它们就该合并成一个。"""
    tokens = _color_tokens()
    duplicates = [
        (first, second, round(_delta_e(tokens[first], tokens[second]), 1))
        for group in _ROLE_GROUPS
        for first, second in combinations(group, 2)
        if _delta_e(tokens[first], tokens[second]) < MIN_TOKEN_DELTA_E
    ]
    assert not duplicates, f"同一角色内有两个令牌肉眼不可分辨，应合并：{duplicates}"


def test_text_contrast_meets_wcag_aa() -> None:
    """正文、标签、说明与语义色在每一种底色上都必须达到 4.5:1。"""
    tokens = _color_tokens()
    # 说明文字只出现在这几个底色上；BRAND_TINT_STRONG 是按钮按下态，
    # 上面只有按钮标签，没有正文，单独在下面的用例里校验。
    backgrounds = (
        "SURFACE_PAGE",
        "SURFACE_SECTION",
        "SURFACE_CARD",
        "BRAND_TINT_SOFT",
        "BRAND_TINT",
    )
    foregrounds = ("TEXT", "TEXT_LABEL", "TEXT_MUTED", "BRAND_DEEP")
    failures = [
        (foreground, background, round(_contrast(tokens[foreground], tokens[background]), 2))
        for foreground in foregrounds
        for background in backgrounds
        if _contrast(tokens[foreground], tokens[background]) < MIN_TEXT_CONTRAST
    ]
    assert not failures, f"对比度不足 4.5:1 的组合：{failures}"


def test_pressed_state_labels_stay_readable() -> None:
    """按下态底色只承载按钮标签，标签同样要读得清。"""
    tokens = _color_tokens()
    failures = [
        (foreground, "BRAND_TINT_STRONG", round(_contrast(tokens[foreground], tokens["BRAND_TINT_STRONG"]), 2))
        for foreground in ("TEXT", "TEXT_LABEL", "BRAND_DEEP")
        if _contrast(tokens[foreground], tokens["BRAND_TINT_STRONG"]) < MIN_TEXT_CONTRAST
    ]
    assert not failures, f"按下态标签对比度不足 4.5:1：{failures}"


def test_semantic_colors_stay_readable() -> None:
    """语义色只在各自配对的浅底上使用，因此单独校验那一组组合。"""
    tokens = _color_tokens()
    pairs = (
        ("DANGER_TEXT", "DANGER_FILL"),
        ("DANGER_TEXT", "DANGER_FILL_HOVER"),
        ("WARN_TEXT", "WARN_FILL"),
        ("TEXT_ON_BRAND", "BRAND"),
        ("TEXT_ON_BRAND", "BRAND_DARK"),
        ("TEXT_ON_BRAND", "BRAND_DEEP"),
        ("TEXT_ON_BRAND", "DANGER_SOLID"),
        ("TEXT_ON_BRAND", "DANGER_SOLID_HOVER"),
    )
    failures = [
        (foreground, background, round(_contrast(tokens[foreground], tokens[background]), 2))
        for foreground, background in pairs
        if _contrast(tokens[foreground], tokens[background]) < MIN_TEXT_CONTRAST
    ]
    assert not failures, f"语义色对比度不足 4.5:1：{failures}"


def test_no_gradient_tokens() -> None:
    """按钮用纯色三态，不再用渐变——渐变会额外制造只有它才用到的颜色。"""
    source = THEME_PATH.read_text(encoding="utf-8")
    assert "qlineargradient" not in source


# ---------------------------------------------------------------- 排版

# 字号台阶只允许这几档。新增字号先确认现有台阶表达不了该层级。
ALLOWED_FONT_SIZES = frozenset({12, 14, 16, 20, 24})
# 相邻两档的最小间距：差 1px 的两档读不出层级，等于没有层级。
MIN_SIZE_STEP = 2
# Microsoft YaHei 只有 Regular(400) 与 Bold(700) 两个字面，
# 其它字重会被 Qt 合成成这两档之一，写出来是假的层级。
ALLOWED_WEIGHTS = frozenset({400, 700})


def _int_tokens(prefix: str) -> dict[str, int]:
    source = THEME_PATH.read_text(encoding="utf-8")
    return {
        name: int(value)
        for name, value in re.findall(rf"^({prefix}[A-Z_]*)\s*=\s*(\d+)", source, re.M)
    }


def test_font_scale_is_sparse_and_snapped() -> None:
    """字号台阶必须落在允许的档位上，且相邻两档至少差 2px。"""
    sizes = _int_tokens("FONT_")
    off_scale = {name: size for name, size in sizes.items() if size not in ALLOWED_FONT_SIZES}
    assert not off_scale, f"字号不在允许的台阶上：{off_scale}"

    ordered = sorted(sizes.items(), key=lambda item: item[1])
    too_close = [
        (first, second)
        for (first, first_size), (second, second_size) in zip(ordered, ordered[1:])
        if second_size - first_size < MIN_SIZE_STEP
    ]
    assert not too_close, f"相邻两档字号只差 1px，读不出层级：{too_close}"


def test_weights_are_real() -> None:
    """字重只能取字体真实提供的两档，避免写出渲染不出来的层级。"""
    weights = _int_tokens("WEIGHT_")
    fake = {name: weight for name, weight in weights.items() if weight not in ALLOWED_WEIGHTS}
    assert not fake, f"这些字重 YaHei 不提供，渲染时会退化成 400 或 700：{fake}"


# ---------------------------------------------------------------- 控件几何


def test_buttons_fit_their_labels() -> None:
    """按钮必须容得下自己的文案，否则文字会被裁掉。

    这条约束对应 `secondary_button` 的一个坑：它默认锁死宽度，
    而 `setFixedWidth` 会盖过 `setMinimumWidth`，所以传了
    `minimum_width` 的长文案按钮（「发送测试邮件」）会被裁。
    """

    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QApplication

    from free_app.ui.layout import (
        danger_button,
        primary_button,
        secondary_button,
        stop_button,
    )

    app = QApplication.instance() or QApplication([])
    del app

    labels = (
        "任务管理",
        "执行全部",
        "刷新",
        "发送测试邮件",
        "清理全部截图",
        "下载",
        "保存",
        "删除",
    )
    builders = (
        lambda text: secondary_button(text, minimum_width=128),
        lambda text: secondary_button(text),
        lambda text: primary_button(text),
        lambda text: danger_button(text),
        lambda text: stop_button(text),
    )

    clipped = []
    for build in builders:
        for label in labels:
            button = build(label)
            needed = QFontMetrics(button.font()).horizontalAdvance(label) + 32
            hint = max(button.sizeHint().width(), button.minimumWidth())
            if button.maximumWidth() < needed and hint < needed:
                clipped.append((label, hint, needed))
    assert not clipped, f"按钮宽度容不下文案：{clipped}"
