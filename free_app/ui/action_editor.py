"""任务管理页的动作编辑控件：参数表单与步骤列表。"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import (
    Qt,
    Signal,
)
from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import free_app.ui.theme as _t
import free_app.ui.theme_qss as _theme_qss
from free_app.core.action_schema import (
    ATOMIC_TYPES,
    CLICK_LOCATES,
    CLICK_UI_TARGETS,
    COMPOUND_TYPE,
    DETECT_LOCATES,
    DETECT_TARGETS,
    ParamSpec,
    specs_for,
)
from free_app.core.helpers import deep_copy
from free_app.ui.common import (
    QMessageBox,
    SettingsComboBox,
    card_title,
    secondary_button,
)

# 参数表单：分组卡片 + 顶部标签。标签与控件上下排列，列宽由控件
# 决定，中文长标签（如“启动后等待(秒)”）不会再把行挤到重叠。

_ACTION_FORM_QSS = (
    "            QWidget#actionEditorHeader {\n"
    f"                background: {_t.SURFACE_CARD};\n"
    "            }\n"

    "            QScrollArea#actionEditorScroll {\n"
    "                background: transparent;\n"
    "                border: none;\n"
    "            }\n"
    "            QWidget#actionEditorContent {\n"
    "                background: transparent;\n"
    "            }\n"
    "            QFrame#actionFormGroup {\n"
    f"                background: {_t.SURFACE_CARD};\n"
    f"                border: 1px solid {_t.BORDER_SOFT};\n"
    f"                border-radius: {_t.RADIUS_MD}px;\n"
    "            }\n"
    "            QLabel#actionFormGroupTitle {\n"
    f"                color: {_t.TEXT_LABEL};\n"
    f"                font-size: {_t.FONT_SM}px;\n"
    f"                font-weight: {_t.WEIGHT_BOLD};\n"
    "            }\n"
    "            QLabel#actionFieldLabel {\n"
    f"                color: {_t.TEXT_LABEL};\n"
    f"                font-size: {_t.FONT_SM}px;\n"
    "            }\n"
    "            QLabel#actionFieldRequired {\n"
    f"                color: {_t.DANGER_TEXT};\n"
    f"                font-size: {_t.FONT_SM}px;\n"
    f"                font-weight: {_t.WEIGHT_BOLD};\n"
    "            }\n"
    "            QLabel#actionFormHint {\n"
    f"                color: {_t.TEXT_MUTED};\n"
    f"                font-size: {_t.FONT_XS}px;\n"
    "            }\n"
    "            QPushButton#actionInlineButton {\n"
    f"                background: {_t.SURFACE_PAGE};\n"
    f"                border: 1px solid {_t.BORDER};\n"
    f"                border-radius: {_t.RADIUS_SM}px;\n"
    f"                color: {_t.TEXT_LABEL};\n"
    f"                font-size: {_t.FONT_XS}px;\n"
    "                min-height: 28px;\n"
    "                padding: 0 10px;\n"
    "            }\n"
    "            QPushButton#actionInlineButton:hover {\n"
    f"                background: {_t.BRAND_TINT_SOFT};\n"
    f"                border-color: {_t.BRAND_LINE};\n"
    f"                color: {_t.BRAND_DEEP};\n"
    "            }\n")
ACTION_TYPE_LABELS: dict[str, str] = {
    "stop": "退出应用",
    "launch": "启动应用",
    "wait": "等待",
    "back": "返回",
    "click": "点击",
    "swipe": "滑动",
    "swipe_until": "滑动直到",
    "branch": "分支",
    "capture_screenshot": "截图",
    "compound": "复合动作",
}


# 只对「表单本身看不出用途」的动作补一行说明：写在表单最后，
# 用次要色，避免和字段标签抢注意力。
FORM_HINTS: dict[str, str] = {
    "capture_screenshot": (
        "图片会保存到 ./screenshots 目录；"
        "若开启了邮箱通知，任务结束后会把图片一并发送。"
    ),
}


OPTION_LABELS: dict[str, str] = {
    "text": "文本",
    "ui": "UI",
    "resource_id": "ID",
    "coordinate": "坐标",
    "ocr": "OCR",
    "exact": "精确",
    "fuzzy": "模糊",
}


class _BranchCasesField(QWidget):
    """branch 的分支表：每行一个「命中文本 → 复合动作」。

    分支是一组等价的映射，用表格比一行行散落的下拉框更好读；
    新增/删除行只动这一个控件，不触发整个表单重建。
    """

    changed = Signal()

    def __init__(
        self,
        library: dict[str, dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._rows: list[tuple[QLineEdit, SettingsComboBox]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._rows_box = QVBoxLayout()
        self._rows_box.setContentsMargins(0, 0, 0, 0)
        self._rows_box.setSpacing(8)
        layout.addLayout(self._rows_box)
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)
        footer.addStretch(1)
        add_button = secondary_button(
            "添加分支", object_name="actionInlineButton", width=None
        )
        add_button.clicked.connect(lambda: self._append_row("", ""))
        footer.addWidget(add_button)
        layout.addLayout(footer)
        # 新建分支时先给一行空输入，否则「分支」下面什么都没有。
        self._append_row("", "")

    def _append_row(self, equals: str, name: str) -> None:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)
        equals_edit = QLineEdit()
        equals_edit.setPlaceholderText("命中的文本，如：领取")
        equals_edit.setText(equals)
        equals_edit.textChanged.connect(self.changed.emit)
        name_combo = _BranchRefCombo(self._library)
        name_combo.set_value(name)
        name_combo.currentIndexChanged.connect(self.changed.emit)
        remove = secondary_button(
            "删除", object_name="actionInlineButton", width=None
        )
        remove.clicked.connect(lambda: self._remove_row(row))
        row_layout.addWidget(equals_edit, 1)
        row_layout.addWidget(name_combo, 1)
        row_layout.addWidget(remove)
        self._rows.append((equals_edit, name_combo))
        self._rows_box.addWidget(row)
        self.changed.emit()

    def _remove_row(self, row: QWidget) -> None:
        for index, (equals_edit, _name_combo) in enumerate(self._rows):
            if equals_edit.parent() is not row:
                continue
            del self._rows[index]
            break
        row.hide()
        row.setParent(None)
        row.deleteLater()
        self.changed.emit()

    def set_cases(self, cases: Any) -> None:
        while self._rows_box.count():
            item = self._rows_box.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._rows.clear()
        entries = [case for case in cases if isinstance(case, dict)] if isinstance(
            cases, list
        ) else []
        if not entries:
            # 没有分支时留一行空白输入，否则「分支」标题下面什么都没有。
            self._append_row("", "")
            return
        for case in entries:
            then = case.get("then")
            name = then if isinstance(then, str) else ""
            self._append_row(str(case.get("equals", "")), name)

    def get_cases(self) -> list[dict[str, Any]]:
        cases: list[dict[str, Any]] = []
        for equals_edit, name_combo in self._rows:
            equals = equals_edit.text().strip()
            name = name_combo.current_name()
            if not equals or not name:
                continue
            cases.append({"equals": equals, "then": name})
        return cases

class _BranchRefCombo(SettingsComboBox):
    """分支参数：从复合动作库里挑一个名字。"""

    def __init__(
        self,
        library: dict[str, dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.addItem("（未选择）", "")
        for name in sorted(library):
            if "error" in library[name]:
                continue
            self.addItem(name, name)

    def set_value(self, value: Any) -> None:
        name = value.strip() if isinstance(value, str) else ""
        index = self.findData(name)
        self.setCurrentIndex(max(index, 0))

    def current_name(self) -> str:
        data = self.currentData()
        return data if isinstance(data, str) else ""



def _required_mark() -> QLabel:
    """必填星号：独立控件，不拼进标签文本。"""

    mark = QLabel("*")
    mark.setObjectName("actionFieldRequired")
    return mark


class _FieldCell(QWidget):
    """标签在上、控件在下的表单单元格。

    参数表单改用 QGridLayout 的两列网格：中文标签长短不一，左对齐的
    标签列在窄容器里会被压到列宽以下，并与相邻行重叠。标签移到字段
    上方后，列宽由最宽的控件决定，长标签也不会挤行。
    """

    def __init__(
        self,
        label: str,
        field: QWidget,
        *,
        required: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(2)
        title = QLabel(label)
        title.setObjectName("actionFieldLabel")
        header.addWidget(title)
        if required:
            header.addWidget(_required_mark())
        header.addStretch(1)
        layout.addLayout(header)
        layout.addWidget(field)
        self.field = field
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


class _ActionFormMixin:
    """动作表单构建与取值的共享逻辑（mixin；不是控件）。

    具体类必须提供：``type_combo``、``_params_form``、``_field_widgets``、
    ``_active_specs``、``_initial``、``_compound_library`` 与
    ``_allow_compound``。
    """

    # 参数按语义分组，让十来个平铺字段变成两三组可扫读的区块。
    # 同一批 key 在不同动作里语义不同：x/y 在滑动里是轨迹，在点击里是
    # 落点，因此分组标题由动作类型决定，而不是只看 key。
    _GROUP_BASIC = "基本"
    _GROUP_COORDINATE = "点击坐标"
    _GROUP_TRAJECTORY = "滑动轨迹"
    _GROUP_MATCH = "匹配与轮询"
    # 卡片自上而下的固定顺序。
    _GROUP_ORDER: tuple[str, ...] = (
        _GROUP_BASIC,
        _GROUP_COORDINATE,
        _GROUP_TRAJECTORY,
        _GROUP_MATCH,
    )
    # 滑动起终点与时长：只有 swipe / swipe_until 才有。
    _SWIPE_TRAJECTORY_KEYS = frozenset({"x1", "y1", "x2", "y2", "duration_ms"})
    # 单个落点：click 的坐标定位，或旧配置里滑动之外的 x/y。
    _POINT_KEYS = frozenset({"x", "y"})
    _MATCH_KEYS = frozenset(
        {
            "texts",
            "skip_if_texts",
            "resource_id",
            "match_mode",
            "timeout_seconds",
            "interval_seconds",
        }
    )
    # 两列网格：字段在每列内横向拉伸，标签在上、控件在下。
    _FIELD_COLUMNS = 2

    def _build_type_section(self) -> None:
        """创建动作类型下拉框（置于编辑区顶部固定栏）。"""
        self.type_combo = SettingsComboBox()
        for action_type in ATOMIC_TYPES:
            self.type_combo.addItem(
                ACTION_TYPE_LABELS.get(action_type, action_type), action_type
            )
        if self._allow_compound:
            self.type_combo.addItem(
                ACTION_TYPE_LABELS.get(COMPOUND_TYPE, COMPOUND_TYPE), COMPOUND_TYPE
            )
        self.type_combo.currentIndexChanged.connect(self._rebuild_form)

    def _build_type_section_container(self) -> QWidget:
        """创建参数表单容器（动作类型已移到顶部固定栏）。"""
        container = QWidget()
        self._params_form = QVBoxLayout(container)
        self._params_form.setContentsMargins(0, 0, 0, 0)
        self._params_form.setSpacing(14)
        return container

    @staticmethod
    def _field_cell(
        label: str,
        field: QWidget,
        *,
        required: bool = False,
    ) -> _FieldCell:
        return _FieldCell(label, field, required=required)

    @classmethod
    def _group_for(cls, key: str, action_type: str = "") -> str:
        # branch 的字段本来就少（来源、分支表、匹配轮询），拆成两张卡片
        # 只会让「分支」标题孤零零地挂在空行上；全部并进「基本」。
        if action_type == "branch":
            return cls._GROUP_BASIC
        if key in cls._SWIPE_TRAJECTORY_KEYS:
            return cls._GROUP_TRAJECTORY
        if key in cls._POINT_KEYS:
            # 点击的 x/y 是"点哪里"，不是"从哪滑到哪"。
            return (
                cls._GROUP_COORDINATE
                if action_type == "click"
                else cls._GROUP_TRAJECTORY
            )
        # 只有 swipe_until 才有 max_iterations（"最大滑动次数"），归轨迹组。
        if key == "max_iterations":
            return (
                cls._GROUP_TRAJECTORY
                if action_type == "swipe_until"
                else cls._GROUP_BASIC
            )
        if key in cls._MATCH_KEYS:
            return cls._GROUP_MATCH
        return cls._GROUP_BASIC

    def _create_group(self, title: str) -> tuple[QFrame, QGridLayout]:
        """创建一个分组卡片，返回卡片与其两列网格。"""
        frame = QFrame()
        frame.setObjectName("actionFormGroup")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("actionFormGroupTitle")
        layout.addWidget(heading)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        self._params_form.addWidget(frame)
        return frame, grid

    def _append_field(
        self,
        grid: QGridLayout,
        index: int,
        cell: _FieldCell,
        key: str | None = None,
    ) -> None:
        """把单元格放进两列网格，位置由每张网格自己的游标推进。"""
        if key is not None:
            self._field_cells[key] = cell
        columns = self._FIELD_COLUMNS
        row, column = self._grid_cursors.get(id(grid), (0, 0))
        if isinstance(cell.field, _BranchCasesField):
            # 分支表是等宽的行列表，独占整行才排得开。
            if column:
                row, column = row + 1, 0
            grid.addWidget(cell, row, 0, 1, columns)
            self._grid_cursors[id(grid)] = (row + 1, 0)
            return
        grid.addWidget(cell, row, column)
        column += 1
        self._grid_cursors[id(grid)] = (row, column) if column < columns else (row + 1, 0)

    def _load_initial(self) -> None:
        action_type = str(self._initial.get("type", "click"))
        index = self.type_combo.findData(action_type)
        if index >= 0:
            self.type_combo.setCurrentIndex(index)
        self._rebuild_form()
        if action_type == COMPOUND_TYPE:
            name = str(self._initial.get("name", ""))
            name_combo = self._field_widgets.get("name")
            if isinstance(name_combo, QComboBox) and name:
                name_index = name_combo.findData(name)
                if name_index >= 0:
                    name_combo.setCurrentIndex(name_index)
            self._rebuild_form()
            return
        for key in ("locate", "mode", "target"):
            if key not in self._initial:
                continue
            widget = self._field_widgets.get(key)
            if isinstance(widget, QComboBox):
                self._set_widget_value(widget, self._initial[key])
        self._rebuild_form()
        for key, widget in list(self._field_widgets.items()):
            if key in ("locate", "mode", "target") or key not in self._initial:
                continue
            self._set_widget_value(widget, self._initial[key])

    def _rebuild_form(self) -> None:
        form = self._params_form
        if form is None:
            return
        old_widgets = dict(self._field_widgets)
        locate = (
            old_widgets["locate"].currentData()
            if isinstance(old_widgets.get("locate"), QComboBox)
            else None
        )
        target = (
            old_widgets["target"].currentData()
            if isinstance(old_widgets.get("target"), QComboBox)
            else None
        )
        compound_name = (
            old_widgets["name"].currentData()
            if isinstance(old_widgets.get("name"), QComboBox)
            else None
        )
        # 分组卡片整块重建。deleteLater 要等事件循环才真正销毁，而切换
        # locate/target 会连续重建多次，残留的卡片会在左上角叠成乱线；
        # 因此先 hide + 脱离父级，让它们立刻退出绘制。
        while form.count():
            item = form.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._field_widgets.clear()
        self._field_cells.clear()
        self._grid_cursors.clear()
        self._active_specs.clear()
        action_type = self.type_combo.currentData()
        if action_type == COMPOUND_TYPE:
            self._build_compound_fields(compound_name)
            return
        pending: list[tuple[str, str, QWidget]] = []
        params: dict[str, Any] = {}
        if action_type == "click":
            locate = locate if locate in CLICK_LOCATES else "ui"
            locate_combo = SettingsComboBox()
            for option in CLICK_LOCATES:
                locate_combo.addItem(OPTION_LABELS.get(option, option), option)
            locate_combo.setCurrentIndex(locate_combo.findData(locate))
            locate_combo.currentIndexChanged.connect(self._rebuild_form)
            self._field_widgets["locate"] = locate_combo
            pending.append(("locate", "点击目标", locate_combo))
            params["locate"] = locate
            if locate == "ui":
                target = target if target in CLICK_UI_TARGETS else "text"
                target_combo = SettingsComboBox()
                for option in CLICK_UI_TARGETS:
                    target_combo.addItem(OPTION_LABELS.get(option, option), option)
                target_combo.setCurrentIndex(target_combo.findData(target))
                target_combo.currentIndexChanged.connect(self._rebuild_form)
                self._field_widgets["target"] = target_combo
                pending.append(("target", "UI 目标", target_combo))
                params["target"] = target
        elif action_type in {"branch", "swipe_until"}:
            locate = locate if locate in DETECT_LOCATES else "ocr"
            locate_combo = SettingsComboBox()
            for option in DETECT_LOCATES:
                locate_combo.addItem(OPTION_LABELS.get(option, option), option)
            locate_combo.setCurrentIndex(locate_combo.findData(locate))
            locate_combo.currentIndexChanged.connect(self._rebuild_form)
            self._field_widgets["locate"] = locate_combo
            pending.append(("locate", "检测来源", locate_combo))
            params["locate"] = locate
            if locate == "ui":
                target = target if target in DETECT_TARGETS else "text"
                target_combo = SettingsComboBox()
                for option in DETECT_TARGETS:
                    target_combo.addItem(OPTION_LABELS.get(option, option), option)
                target_combo.setCurrentIndex(target_combo.findData(target))
                target_combo.currentIndexChanged.connect(self._rebuild_form)
                self._field_widgets["target"] = target_combo
                pending.append(("target", "UI 目标", target_combo))
                params["target"] = target
        # 先按分组收集单元格，再按固定顺序建卡片，"基本" 永远排在最前。
        grouped: dict[str, list[tuple[str, _FieldCell]]] = {}
        grouped[self._GROUP_BASIC] = []
        for key, label, widget in pending:
            grouped[self._GROUP_BASIC].append(
                (key, self._field_cell(label, widget, required=True))
            )
        for spec in specs_for(action_type, params):
            widget = self._create_field_widget(spec)
            self._field_widgets[spec.key] = widget
            self._active_specs[spec.key] = spec
            cell = self._field_cell(spec.label, widget, required=spec.required)
            group = self._group_for(spec.key, str(action_type or ""))
            grouped.setdefault(group, []).append((spec.key, cell))
        for title in self._GROUP_ORDER:
            entries = grouped.get(title)
            if not entries:
                continue
            frame, grid = self._create_group(title)
            for index, (key, cell) in enumerate(entries):
                self._append_field(grid, index, cell, key)
            hint = FORM_HINTS.get(str(action_type or ""))
            if hint and title == self._GROUP_BASIC:
                label = QLabel(hint)
                label.setObjectName("actionFormHint")
                label.setWordWrap(True)
                frame.layout().addWidget(label)

    def _build_compound_fields(self, selected_name: str | None) -> None:
        combo = SettingsComboBox()
        for name in sorted(self._compound_library):
            combo.addItem(name, name)
        if selected_name:
            index = combo.findData(selected_name)
            combo.setCurrentIndex(index if index >= 0 else -1)
        self._field_widgets["name"] = combo
        _frame, grid = self._create_group(self._GROUP_BASIC)
        self._append_field(
            grid, 0, self._field_cell("复合动作", combo, required=True), "name"
        )

    def _create_field_widget(self, spec: ParamSpec) -> QWidget:
        widget: QWidget
        if spec.kind == "number":
            widget = QLineEdit()
            widget.setValidator(
                QDoubleValidator(-1_000_000_000, 1_000_000_000, 3, widget)
            )
            if spec.default is not None:
                widget.setPlaceholderText(str(spec.default))
            elif spec.placeholder:
                # 无 default 的数字字段（如启动后等待）直接把占位值写成数值。
                widget.setPlaceholderText(spec.placeholder)
        elif spec.kind == "select":
            widget = SettingsComboBox()
            for option in spec.options:
                widget.addItem(OPTION_LABELS.get(option, option), option)
            if spec.default is not None:
                index = widget.findData(spec.default)
                if index >= 0:
                    widget.setCurrentIndex(index)
        elif spec.kind == "cases":
            widget = _BranchCasesField(self._compound_library)
        elif spec.kind == "list":
            widget = QLineEdit()
            widget.setPlaceholderText(spec.placeholder or "例如：A,B")
        else:
            widget = QLineEdit()
            widget.setPlaceholderText(spec.placeholder)
        return widget

    def _set_widget_value(self, widget: QWidget, value: Any) -> None:
        if isinstance(widget, _BranchCasesField):
            widget.set_cases(value)
            return
        if isinstance(widget, QComboBox):
            index = widget.findData(value)
            if index >= 0:
                widget.setCurrentIndex(index)
            return
        if isinstance(widget, QLineEdit):
            if isinstance(value, list):
                widget.setText(", ".join(str(item) for item in value))
            else:
                widget.setText(str(value))

    def _widget_value(self, widget: QWidget, spec: ParamSpec) -> tuple[Any, str | None]:
        kind = spec.kind
        if isinstance(widget, _BranchCasesField):
            cases = widget.get_cases()
            if not cases:
                if spec.required:
                    return None, f"{spec.label}不能为空"
                return None, None
            return cases, None
        if kind == "text":
            text = widget.text().strip()
            if not text:
                if spec.required:
                    return None, f"{spec.label}不能为空"
                return None, None
            return text, None
        if kind == "number":
            text = widget.text().strip()
            if not text:
                if spec.required:
                    return None, f"{spec.label}不能为空"
                return None, None
            try:
                number = float(text)
            except ValueError:
                return None, f"{spec.label}必须是数字"
            return (int(number) if number.is_integer() else number), None
        if kind == "list":
            items = [
                item.strip()
                for item in widget.text().replace("，", ",").split(",")
                if item.strip()
            ]
            if not items:
                if spec.required:
                    return None, f"{spec.label}不能为空"
                return None, None
            return items, None
        if kind == "select":
            return widget.currentData(), None
        return None, None

    def _apply_locate_target(self, data: dict[str, Any]) -> None:
        """把 locate/target 下拉框取值写入 click/branch/swipe_until 动作数据。"""
        locate_combo = self._field_widgets.get("locate")
        if isinstance(locate_combo, QComboBox):
            data["locate"] = locate_combo.currentData()
        target_combo = self._field_widgets.get("target")
        if isinstance(target_combo, QComboBox):
            data["target"] = target_combo.currentData()

    def collect(self) -> dict[str, Any] | None:
        action_type = self.type_combo.currentData()
        if action_type == COMPOUND_TYPE:
            name_combo = self._field_widgets.get("name")
            name = (
                name_combo.currentData() if isinstance(name_combo, QComboBox) else None
            )
            if not name:
                QMessageBox.warning(self, "无法保存", "请选择复合动作。")
                return None
            data: dict[str, Any] = {
                key: deep_copy(value)
                for key, value in self._initial.items()
                if key in {"description"}
            }
            data.update({"type": COMPOUND_TYPE, "name": str(name)})
            return data
        managed_keys = {"type", "description"}
        managed_keys.update(self._active_specs)
        data = {
            key: deep_copy(value)
            for key, value in self._initial.items()
            if key in managed_keys
        }
        data["type"] = str(action_type)
        if action_type in {"click", "branch", "swipe_until"}:
            self._apply_locate_target(data)
        errors: list[str] = []
        for key, spec in self._active_specs.items():
            widget = self._field_widgets.get(key)
            if widget is None:
                continue
            value, error = self._widget_value(widget, spec)
            if error is not None:
                errors.append(error)
                continue
            if value is not None:
                data[key] = value
        if errors:
            QMessageBox.warning(self, "无法保存", "\n".join(errors))
            return None
        return data

    def snapshot_data(self) -> dict[str, Any]:
        """返回当前表单取值，不校验、不弹窗。"""
        action_type = self.type_combo.currentData()
        if action_type == COMPOUND_TYPE:
            name_combo = self._field_widgets.get("name")
            name = name_combo.currentData() if isinstance(name_combo, QComboBox) else ""
            data: dict[str, Any] = {
                key: deep_copy(value)
                for key, value in self._initial.items()
                if key in {"description"}
            }
            data.update({"type": COMPOUND_TYPE, "name": str(name)})
            return data
        managed_keys = {"type", "description"}
        managed_keys.update(self._active_specs)
        data = {
            key: deep_copy(value)
            for key, value in self._initial.items()
            if key in managed_keys
        }
        data["type"] = str(action_type)
        if action_type in {"click", "branch", "swipe_until"}:
            self._apply_locate_target(data)
        for key, spec in self._active_specs.items():
            widget = self._field_widgets.get(key)
            if widget is None:
                continue
            value = self._snapshot_widget_value(widget, spec)
            if value is not None:
                data[key] = value
        return data

    def _snapshot_widget_value(self, widget: QWidget, spec: ParamSpec) -> Any:
        value, error = self._widget_value(widget, spec)
        if value is not None or error is None:
            return value
        if isinstance(widget, QLineEdit):
            text = widget.text()
            return text if text.strip() else None
        return None


class ActionEditorWidget(QWidget, _ActionFormMixin):
    """单个动作（原始或复合）的可内嵌表单编辑器。"""

    changed = Signal()

    def __init__(
        self,
        parent: QWidget | None,
        initial: dict[str, Any],
        compound_library: dict[str, dict[str, Any]] | None = None,
        allow_compound: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setStyleSheet(self._style_sheet())
        self._initial = dict(initial)
        self._compound_library = dict(compound_library or {})
        self._allow_compound = allow_compound
        self._field_widgets: dict[str, QWidget] = {}
        self._field_cells: dict[str, _FieldCell] = {}
        self._grid_cursors: dict[int, tuple[int, int]] = {}
        self._active_specs: dict[str, ParamSpec] = {}
        self._build_ui()
        self._load_initial()
        self._wire_form_changes()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # 标题与动作类型固定在顶部：切换类型是最高频的操作，不该跟着
        # 表单一起滚走。
        header = QWidget()
        header.setObjectName("actionEditorHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(24, 20, 24, 16)
        header_layout.setSpacing(14)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(16)
        title_row.addWidget(card_title("编辑动作"), 0)
        self._build_type_section()
        title_row.addWidget(self.type_combo, 1)
        header_layout.addLayout(title_row)
        layout.addWidget(header)
        # 参数多的动作（如 swipe_until 有 14 个字段）在固定高度里会
        # 挤成一团、行与行互相覆盖；套滚动区后字段再多也只是滚动。
        scroll = QScrollArea()
        scroll.setObjectName("actionEditorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("actionEditorContent")
        inner = QVBoxLayout(content)
        inner.setContentsMargins(24, 16, 24, 20)
        inner.setSpacing(14)
        container = self._build_type_section_container()
        inner.addWidget(container)
        inner.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

    @staticmethod
    def _style_sheet() -> str:
        # QLabel 的颜色已由 PANEL_BASE_QSS 统一给出（同色），此处原本的
        # 重复规则已删除；若将来需要区分，请从 ui_tokens 取值。
        return (
            "\n"
            + _theme_qss.PANEL_BASE_QSS
            + _theme_qss.CARD_TITLE_QSS
            + _theme_qss.MESSAGE_BOX_QSS
            + _theme_qss.COMMON_CONTROLS_QSS
            + _theme_qss.SCROLLBAR_QSS
            + _ACTION_FORM_QSS
            + "        "
        )


    def _on_form_changed(self, *_args: Any) -> None:
        self._wire_form_changes()
        self.changed.emit()

    def _wire_form_changes(self) -> None:
        for widget in [self.type_combo, *self._field_widgets.values()]:
            if widget.property("_free_form_change_wired"):
                continue
            if isinstance(widget, QLineEdit):
                widget.textChanged.connect(self._on_form_changed)
            elif isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self._on_form_changed)
            elif isinstance(widget, _BranchCasesField):
                widget.changed.connect(self._on_form_changed)
            else:
                continue
            widget.setProperty("_free_form_change_wired", True)

    def load_data(self, data: dict[str, Any]) -> None:
        self._initial = dict(data)
        self._load_initial()
        self._wire_form_changes()



