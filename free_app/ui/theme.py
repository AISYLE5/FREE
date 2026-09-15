"""界面设计令牌（Design Tokens）。

全项目**唯一**的颜色、圆角、字号、字重与间距取值来源。所有 QSS 都应
引用这里的常量，而不再写裸值——这样"界面用了多少种颜色"是一个可以一眼
读完的清单，而不是散落在各模块里的上百个字面量。

分层规则（见 ARCHITECTURE.md「样式体系」）：

- `theme.py`（本模块）：只放**取值**，不含选择器，不导入 Qt。
- `theme_qss.py`：把 token 组装成 QSS 片段。
- 各页面模块：只写自己的例外规则，取值同样取自 token。

命名约定：`角色_强度`，例如 `BRAND_TINT_STRONG`、`BORDER_SOFT`。
"""

from __future__ import annotations

# ============================================================ 颜色 · 基础
#
# 界面只有**三组色相**：品牌绿、危险红、警告琥珀，外加一条中性灰阶。
# 每组内部按「文字 / 浅底 / 边框 / 实心」四类取值，同族里肉眼分辨不出的
# 差异不再单独建令牌——那只会让清单变长，不会让界面更有层次。
#
# 每个取值都经过 WCAG AA（正文 4.5:1）与 ΔE 校验，见 tests/test_theme.py。

# ------------------------------------------------------------ 品牌绿
# 界面唯一的强调色：选中、悬停、主按钮、可用状态全部取自这一条色阶。
BRAND = "#12786c"  # 主色：实心按钮 / 选中 / 强调边框
BRAND_DARK = "#0f6a61"  # 悬停加深
BRAND_DEEP = "#0b5d55"  # 按下最深；也是品牌色文字（页面底 7.15）
BRAND_LINE = "#a9cfc6"  # 浅绿控件的常态边框
BRAND_TINT_SOFT = "#eef6f3"  # 悬停底
BRAND_TINT = "#dcebe6"  # 选中底 / 次要点缀填充
BRAND_TINT_STRONG = "#c6ddd6"  # 按下底

# ------------------------------------------------------------ 危险红
# 不可逆操作与失败态。
DANGER_TEXT = "#a34a42"  # 文字 / 徽标 / Toast 标题（浅红底 4.99）
DANGER_FILL = "#fbeae8"  # 浅红按钮常态
DANGER_FILL_HOVER = "#f7ded9"  # 浅红按钮悬停
DANGER_LINE = "#e5b9b3"  # 浅红按钮边框
DANGER_SOLID = "#c4453f"  # 停止按钮 / 实心红（白字 4.92）
DANGER_SOLID_HOVER = "#b83c37"
DANGER_SOLID_PRESSED = "#9e332f"

# ------------------------------------------------------------ 警告琥珀
# 检查中 / 停止中 / 未保存 / 过期记录。
WARN_TEXT = "#8a5e15"  # 文字（琥珀底 5.17，页面底 5.25）
WARN_FILL = "#fff3d9"
WARN_LINE = "#e8c98a"

# ------------------------------------------------------------ 中性
# 文字三级：正文 → 标签 → 说明。相邻两档的 ΔE 都在 7 以上，层级读得出来。
TEXT = "#1f2933"  # 标题与正文（页面底 13.6）
TEXT_LABEL = "#4a5866"  # 表单标签 / 按钮文字（最差 5.11）
TEXT_MUTED = "#5c6a76"  # 说明文字 / 次要信息（最差 4.64）
TEXT_DISABLED = "#9aa6b0"  # 仅禁用态，不用于可读正文
TEXT_ON_BRAND = "#ffffff"

# 底色三级：页面 → 分区 → 卡片。相邻两级的 ΔE ≥ 3.6，边界看得出。
SURFACE_PAGE = "#f4f6f9"  # 主窗口 / 对话框 / 卡片内浅底
SURFACE_SECTION = "#e6ebf1"  # 导航面板 / 状态栏等分区底
SURFACE_CARD = "#ffffff"  # 卡片 / 输入框 / 内容区底

# 边框三级：弱分隔线 → 标准边框 → 强调边框（强调边框 ≥3:1，满足非文字对比度）。
BORDER_SOFT = "#dce3ea"  # 分隔线 / 行分隔
BORDER = "#ccd6de"  # 标准边框 / 输入框
BORDER_STRONG = "#8492a0"  # 复选框 / 单选框等需要明确轮廓的控件

# 滚动条滑柄：比标准边框深一档，避免与边框混淆。
SCROLL_HANDLE = "#b4c0ca"
SCROLL_HANDLE_HOVER = "#919eae"

# ============================================================ 圆角 / 字号

# 圆角台阶：小（指示器/滑柄）→ 中（按钮/输入框/列表项）→ 大（卡片/弹层）
RADIUS_SM = 4
RADIUS_MD = 8
RADIUS_LG = 10

# 字号台阶：说明 → 次要 → 正文 → 小标题 → 区块标题 → 页面标题
FONT_XS = 11
FONT_SM = 12
FONT_MD = 13
FONT_LG = 14
FONT_XL = 18
FONT_TITLE = 22

# 字重台阶：常规强调 → 按钮 → 小标题 → 大标题
WEIGHT_MEDIUM = 600
WEIGHT_SEMIBOLD = 700
WEIGHT_BOLD = 750

# ---------------------------------------------------------- 设置页排版
# 设置页单独一套字号/字重台阶。原来的 FONT_XS..FONT_LG（11/12/13/14）相邻
# 两档只差 1px，层级读不出来；这里拉开到 12/13/14/17 四档，并用 400/500/600
# 三级字重（原来最低就是 600，导致整页都是粗体、没有主次）。
SETTINGS_FONT_TITLE = 17  # 分页标题（「运行设置」「OCR 模型」）
SETTINGS_FONT_HEADING = 14  # 卡片标题 / 模型名等强调行
SETTINGS_FONT_BODY = 13  # 正文：表单标签、输入框、下拉框、按钮
SETTINGS_FONT_META = 12  # 次要信息：表头、说明、id、文件大小

WEIGHT_UI_REGULAR = 400  # 正文与表单标签
WEIGHT_UI_MEDIUM = 500  # 按钮、可点条目、强调正文
WEIGHT_UI_STRONG = 600  # 标题

# ============================================================ 间距 / 尺寸

# 内边距台阶
PAD_XS = 8
PAD_SM = 12
PAD_MD = 16
PAD_LG = 20

# 间距台阶
GAP_SM = 6
GAP_MD = 10
GAP_LG = 14

# 控件高度（统一后只保留两档：常规控件与紧凑控件）
CONTROL_HEIGHT = 40
CONTROL_HEIGHT_COMPACT = 32

# ============================================================ 按钮角色

# 按钮的**语义角色**。QSS 用这些常量拼属性选择器，控件用它们设 objectName，
# 两侧不会再各写一遍字符串字面量。
#
# 五个角色，每个含常态 / 悬停 / 按下三态；配色只用品牌绿、中性灰与危险红，
# 不再引入第二组强调色相：
BUTTON_PRIMARY = "primaryButton"  # 主操作（保存/确定）：品牌绿实心
BUTTON_SECONDARY = "secondaryButton"  # 次要操作：浅绿
BUTTON_NEUTRAL = "neutralButton"  # 中性/取消/返回：浅灰
BUTTON_DANGER = "dangerButton"  # 不可逆操作：浅红
BUTTON_STOP = "stopButton"  # 停止：危险红实心
BUTTON_DIALOG = "messageBoxAction"  # 消息框按钮（由 QMessageBox 样式表收口）

# 可切换按钮的选中态见 QSS 里的 :checked。
# 所有按钮统一尺寸常量（去掉主页与二级页的高度差异）。
BUTTON_WIDTH = 128  # 常规按钮宽度
BUTTON_WIDTH_NARROW = 108  # 较窄的页头工具按钮
BUTTON_WIDTH_BACK = 74  # 返回
BUTTON_WIDTH_ICON = 48  # 图标按钮
BUTTON_MIN_WIDTH_WIDE = 120  # 较长中文兜底
COMBO_WIDTH_NARROW = 130  # 表单小号下拉框
