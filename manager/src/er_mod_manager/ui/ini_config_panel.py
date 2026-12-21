from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.services.ini_config import (
    FieldSpec,
    IniEntry,
    field_spec_for,
    format_field_value,
    parse_ini_entries,
    replace_ini_value,
)
from er_mod_manager.services.plugin_schemas import ConfigFieldMatch, PluginConfigSchema

_TRUE_VALUES = frozenset({"true", "1", "yes", "on"})
_EFFECTIVE_LABELS = {
    "live": "实时生效",
    "next-encounter": "下次遭遇生效",
    "next-launch": "下次启动生效",
}


class IniConfigPanel(QWidget):
    textChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = ""
        self._entries: tuple[IniEntry, ...] = ()
        self._updating = False
        self._setters: dict[int, Callable[[str], None]] = {}
        self._getters: dict[int, Callable[[], str]] = {}
        self._specs: dict[int, FieldSpec] = {}
        self._original_values: dict[int, str] = {}
        self._defaults: dict[int, str | None] = {}
        self._entry_by_line: dict[int, IniEntry] = {}
        self._field_rows: dict[int, QFrame] = {}
        self._modified_badges: dict[int, QLabel] = {}
        self._reset_buttons: dict[int, QPushButton] = {}
        self._groups: list[tuple[QGroupBox, list[int]]] = []
        self._schema: PluginConfigSchema | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.summary = QLabel("该文件没有可识别的 key=value 配置项。")
        self.summary.setObjectName("configSummary")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(9, 6, 9, 6)
        toolbar_layout.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索配置项、键名或分组")
        self.search_input.setClearButtonEnabled(True)
        toolbar_layout.addWidget(self.search_input, 1)
        self.modified_only = QCheckBox("仅看已修改")
        toolbar_layout.addWidget(self.modified_only)
        self.modified_count_label = QLabel("0 项已修改")
        self.modified_count_label.setObjectName("muted")
        self.modified_count_label.setMinimumWidth(78)
        self.modified_count_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        toolbar_layout.addWidget(self.modified_count_label)
        layout.addWidget(toolbar)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("configScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.container = QWidget()
        self.container.setObjectName("configContainer")
        self.container_layout = QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(6, 6, 6, 6)
        self.container_layout.setSpacing(10)
        self.container_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

        self.search_input.textChanged.connect(self._apply_filter)
        self.modified_only.toggled.connect(self._apply_filter)

    @property
    def entry_count(self) -> int:
        return len(self._entries)

    @property
    def modified_count(self) -> int:
        return sum(1 for line_index in self._getters if self._is_modified(line_index))

    def clear(self) -> None:
        self._text = ""
        self._entries = ()
        self._setters.clear()
        self._getters.clear()
        self._specs.clear()
        self._original_values.clear()
        self._defaults.clear()
        self._entry_by_line.clear()
        self._field_rows.clear()
        self._modified_badges.clear()
        self._reset_buttons.clear()
        self._groups.clear()
        self._schema = None
        self._clear_container()
        self.summary.setText("当前文件不可进行可视化配置。")
        self.modified_count_label.setText("0 项已修改")
        self.setEnabled(False)

    def load_text(self, text: str, schema: PluginConfigSchema | None = None) -> None:
        entries = tuple(
            entry for entry in parse_ini_entries(text) if entry.key and entry.value is not None
        )
        if text == self._text and entries == self._entries and schema is self._schema:
            return
        self._text = text
        self._entries = entries
        self._schema = schema
        self._setters.clear()
        self._getters.clear()
        self._specs.clear()
        self._original_values.clear()
        self._defaults.clear()
        self._entry_by_line.clear()
        self._field_rows.clear()
        self._modified_badges.clear()
        self._reset_buttons.clear()
        self._groups.clear()
        self._clear_container()
        self._updating = True
        try:
            self._build_controls()
        finally:
            self._updating = False
        self.setEnabled(bool(entries))
        if entries:
            schema_note = (
                f" · 包内 schema v2（{schema.field_count} 个静态字段 + "
                f"{schema.dynamic_rule_count} 条动态规则）"
                if schema is not None
                else " · 未登记 schema，按注释与值类型自动识别"
            )
            self.summary.setText(
                f"已识别 {len(entries)} 项配置{schema_note}。"
                "控件修改会同步到原始文本，点击“保存”后写入账本与文件。"
            )
        else:
            self.summary.setText("该文件没有可识别的 key=value 配置项。")
        self.modified_only.setChecked(False)
        self.search_input.clear()
        self._apply_filter()
        self._refresh_modified_summary()

    def current_text(self) -> str:
        return self._text

    def control_for(self, line_index: int) -> QWidget | None:
        if line_index not in self._getters:
            return None
        for widget in self.container.findChildren(QWidget):
            if widget.property("iniLineIndex") == line_index and widget.property("iniControl"):
                return widget
        return None

    def reset_button_for(self, line_index: int) -> QPushButton | None:
        return self._reset_buttons.get(line_index)

    def reset_to_default(self, line_index: int) -> bool:
        spec = self._specs.get(line_index)
        setter = self._setters.get(line_index)
        default = self._defaults.get(line_index)
        if spec is None or setter is None or default is None:
            return False
        setter(default)
        self._emit_entry_value(line_index)
        self._refresh_modified_summary()
        return True

    def _clear_container(self) -> None:
        while self.container_layout.count():
            item = self.container_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _build_controls(self) -> None:
        grouped: dict[
            tuple[int, str, bool],
            list[tuple[IniEntry, ConfigFieldMatch | None]],
        ] = defaultdict(list)
        titles: dict[tuple[int, str, bool], str] = {}
        unmatched_order: dict[str, int] = {}
        for entry in self._entries:
            match = self._schema.match(entry) if self._schema is not None else None
            if match is not None:
                key = (match.group_order, match.group_id, match.spec.advanced)
                title = (
                    f"{match.group_label} · 高级"
                    if match.spec.advanced
                    else match.group_label
                )
            else:
                section = entry.section or "未分组"
                if section not in unmatched_order:
                    unmatched_order[section] = len(unmatched_order)
                key = (9000 + unmatched_order[section], f"section:{section}", False)
                suffix = "（未登记）" if self._schema is not None else ""
                title = f"{section}{suffix}"
            titles[key] = title
            grouped[key].append((entry, match))

        for key in sorted(grouped, key=lambda item: (item[0], item[2], item[1])):
            group = QGroupBox(titles[key])
            group.setObjectName("configGroup")
            group_layout = QVBoxLayout(group)
            group_layout.setContentsMargins(12, 12, 12, 12)
            group_layout.setSpacing(8)
            line_indices: list[int] = []
            for entry, match in grouped[key]:
                group_layout.addWidget(self._build_entry_widget(entry, match))
                line_indices.append(entry.line_index)
            self.container_layout.addWidget(group)
            self._groups.append((group, line_indices))

    def _build_entry_widget(
        self,
        entry: IniEntry,
        match: ConfigFieldMatch | None,
    ) -> QFrame:
        spec = match.spec if match is not None else field_spec_for(entry)
        default_value = (
            format_field_value(spec, spec.default) if spec.default is not None else None
        )
        self._specs[entry.line_index] = spec
        self._original_values[entry.line_index] = entry.value
        self._defaults[entry.line_index] = default_value
        self._entry_by_line[entry.line_index] = entry

        row = QFrame()
        row.setObjectName("configField")
        row_layout = QVBoxLayout(row)
        row_layout.setContentsMargins(2, 7, 2, 8)
        row_layout.setSpacing(5)
        heading = QHBoxLayout()
        heading.setSpacing(7)
        label_text = f"{spec.label}（{spec.unit}）" if spec.unit else spec.label
        label = QLabel(label_text)
        label.setObjectName("configFieldLabel")
        label.setWordWrap(True)
        heading.addWidget(label, 1)

        badge = QLabel("已修改")
        badge.setObjectName("modifiedBadge")
        badge.hide()
        heading.addWidget(badge)
        self._modified_badges[entry.line_index] = badge

        reset_button = QPushButton("恢复默认")
        reset_button.setObjectName("flatButton")
        reset_button.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_button.setEnabled(False)
        if default_value is None:
            reset_button.setToolTip("此字段没有登记默认值")
        else:
            reset_button.setToolTip(f"恢复为 {self._format_default(spec)}")
        reset_button.clicked.connect(
            lambda _checked=False, line=entry.line_index: self.reset_to_default(line)
        )
        self._reset_buttons[entry.line_index] = reset_button
        heading.addWidget(reset_button)
        row_layout.addLayout(heading)

        control, setter, getter = self._create_control(entry, spec)
        control.setToolTip(spec.help_text)
        control.setProperty("iniLineIndex", entry.line_index)
        control.setProperty("iniControl", True)
        self._setters[entry.line_index] = setter
        self._getters[entry.line_index] = getter
        row_layout.addWidget(control)

        help_label = QLabel(self._metadata_text(spec))
        help_label.setObjectName("configHelp")
        help_label.setWordWrap(True)
        help_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row_layout.addWidget(help_label)
        self._field_rows[entry.line_index] = row
        self._refresh_entry_state(entry.line_index)
        return row

    @staticmethod
    def _metadata_text(spec: FieldSpec) -> str:
        lines = [spec.help_text]
        if spec.default is not None:
            lines.append(f"默认：{IniConfigPanel._format_default(spec)}")
        if spec.difficulty:
            lines.append(f"难度：{spec.difficulty}")
        effective = _EFFECTIVE_LABELS.get(spec.effective)
        if effective:
            lines.append(f"生效：{effective}")
        return "\n".join(lines)

    @staticmethod
    def _format_default(spec: FieldSpec) -> str:
        value = spec.default
        if spec.kind == "bool":
            return "开启" if bool(value) else "关闭"
        if spec.kind == "choice":
            raw = str(value)
            return next(
                (label for candidate, label in spec.choices if candidate == raw),
                raw,
            )
        return format_field_value(spec, value)

    def _create_control(
        self,
        entry: IniEntry,
        spec: FieldSpec,
    ) -> tuple[QWidget, Callable[[str], None], Callable[[], str]]:
        if spec.kind == "bool":
            return self._create_bool_control(entry, spec)
        if spec.kind == "choice":
            return self._create_choice_control(entry, spec)
        if (
            spec.kind in {"int", "float"}
            and spec.minimum is not None
            and spec.maximum is not None
        ):
            return self._create_numeric_control(entry, spec)
        return self._create_text_control(entry, spec)

    def _create_bool_control(
        self,
        entry: IniEntry,
        spec: FieldSpec,
    ) -> tuple[QWidget, Callable[[str], None], Callable[[], str]]:
        widget = QCheckBox("已启用")
        widget.setChecked(entry.value.strip().casefold() in _TRUE_VALUES)

        def set_value(raw: str) -> None:
            blocker = QSignalBlocker(widget)
            widget.setChecked(raw.strip().casefold() in _TRUE_VALUES)
            del blocker

        def get_value() -> str:
            return format_field_value(spec, widget.isChecked())

        widget.toggled.connect(lambda _checked: self._emit_entry_value(entry.line_index))
        return widget, set_value, get_value

    def _create_choice_control(
        self,
        entry: IniEntry,
        spec: FieldSpec,
    ) -> tuple[QWidget, Callable[[str], None], Callable[[], str]]:
        widget = QComboBox()
        current_index = 0
        for index, (raw_value, display_value) in enumerate(spec.choices):
            widget.addItem(display_value, raw_value)
            if raw_value.casefold() == entry.value.strip().casefold():
                current_index = index
        widget.setCurrentIndex(current_index)

        def set_value(raw: str) -> None:
            blocker = QSignalBlocker(widget)
            index = widget.findData(raw)
            if index < 0:
                index = widget.findText(raw)
            if index >= 0:
                widget.setCurrentIndex(index)
            del blocker

        def get_value() -> str:
            return str(widget.currentData())

        widget.currentIndexChanged.connect(
            lambda _index: self._emit_entry_value(entry.line_index)
        )
        return widget, set_value, get_value

    def _create_numeric_control(
        self,
        entry: IniEntry,
        spec: FieldSpec,
    ) -> tuple[QWidget, Callable[[str], None], Callable[[], str]]:
        if spec.kind == "int":
            return self._create_int_control(entry, spec)
        return self._create_float_control(entry, spec)

    def _create_int_control(
        self,
        entry: IniEntry,
        spec: FieldSpec,
    ) -> tuple[QWidget, Callable[[str], None], Callable[[], str]]:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        spin = QSpinBox()
        spin.setRange(int(spec.minimum), int(spec.maximum))
        spin.setSingleStep(max(int(spec.step), 1))
        try:
            initial = int(float(entry.value.strip()))
        except ValueError:
            initial = int(spec.minimum)
        spin.setValue(
            max(int(spec.minimum), min(int(spec.maximum), initial))
        )
        spin.setMinimumWidth(110)
        layout.addWidget(spin)

        slider: QSlider | None = None
        if spec.use_slider:
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(int(spec.minimum), int(spec.maximum))
            slider.setPageStep(max(int(spec.step) * 5, 1))
            slider.setValue(spin.value())
            slider.setMinimumWidth(160)
            spin.valueChanged.connect(slider.setValue)
            slider.valueChanged.connect(spin.setValue)
            layout.addWidget(slider, 1)
        else:
            layout.addStretch(1)

        def set_value(raw: str) -> None:
            try:
                parsed = int(float(raw.strip()))
            except ValueError:
                parsed = int(spec.minimum)
            parsed = max(int(spec.minimum), min(int(spec.maximum), parsed))
            blockers = [QSignalBlocker(spin)]
            if slider is not None:
                blockers.append(QSignalBlocker(slider))
            spin.setValue(parsed)
            if slider is not None:
                slider.setValue(parsed)
            del blockers

        def get_value() -> str:
            return format_field_value(spec, spin.value())

        spin.valueChanged.connect(
            lambda _value: self._emit_entry_value(entry.line_index)
        )
        if slider is not None:
            slider.valueChanged.connect(
                lambda _value: self._emit_entry_value(entry.line_index)
            )
        return container, set_value, get_value

    def _create_float_control(
        self,
        entry: IniEntry,
        spec: FieldSpec,
    ) -> tuple[QWidget, Callable[[str], None], Callable[[], str]]:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        spin = QDoubleSpinBox()
        spin.setDecimals(max(spec.decimals, 0))
        spin.setRange(float(spec.minimum), float(spec.maximum))
        spin.setSingleStep(max(float(spec.step), 0.01))
        try:
            initial = float(entry.value.strip())
        except ValueError:
            initial = float(spec.minimum)
        spin.setValue(
            max(float(spec.minimum), min(float(spec.maximum), initial))
        )
        spin.setMinimumWidth(110)
        layout.addWidget(spin)

        slider: QSlider | None = None
        slider_scale = max(round(1 / max(float(spec.step), 0.01)), 1)
        if spec.use_slider:
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(
                round(float(spec.minimum) * slider_scale),
                round(float(spec.maximum) * slider_scale),
            )
            slider.setValue(round(spin.value() * slider_scale))
            slider.setMinimumWidth(160)
            spin.valueChanged.connect(
                lambda value: self._set_slider_value(
                    slider,
                    round(value * slider_scale),
                )
            )
            slider.valueChanged.connect(
                lambda value: self._set_spin_value(spin, value / slider_scale)
            )
            layout.addWidget(slider, 1)
        else:
            layout.addStretch(1)

        def set_value(raw: str) -> None:
            try:
                parsed = float(raw.strip())
            except ValueError:
                parsed = float(spec.minimum)
            parsed = max(float(spec.minimum), min(float(spec.maximum), parsed))
            blockers = [QSignalBlocker(spin)]
            if slider is not None:
                blockers.append(QSignalBlocker(slider))
            spin.setValue(parsed)
            if slider is not None:
                slider.setValue(round(parsed * slider_scale))
            del blockers

        def get_value() -> str:
            return format_field_value(spec, spin.value())

        spin.valueChanged.connect(
            lambda _value: self._emit_entry_value(entry.line_index)
        )
        if slider is not None:
            slider.valueChanged.connect(
                lambda _value: self._emit_entry_value(entry.line_index)
            )
        return container, set_value, get_value

    def _create_text_control(
        self,
        entry: IniEntry,
        spec: FieldSpec,
    ) -> tuple[QWidget, Callable[[str], None], Callable[[], str]]:
        widget = QLineEdit(entry.value)
        widget.setClearButtonEnabled(True)

        def set_value(raw: str) -> None:
            blocker = QSignalBlocker(widget)
            widget.setText(raw)
            del blocker

        def get_value() -> str:
            return widget.text().strip()

        widget.textChanged.connect(
            lambda _text: self._emit_entry_value(entry.line_index)
        )
        return widget, set_value, get_value

    @staticmethod
    def _set_slider_value(slider: QSlider, value: int) -> None:
        blocker = QSignalBlocker(slider)
        slider.setValue(value)
        del blocker

    @staticmethod
    def _set_spin_value(spin: QDoubleSpinBox, value: float) -> None:
        blocker = QSignalBlocker(spin)
        spin.setValue(value)
        del blocker

    def _emit_entry_value(self, line_index: int) -> None:
        if self._updating:
            return
        getter = self._getters.get(line_index)
        if getter is None:
            return
        new_value = getter()
        updated = replace_ini_value(self._text, line_index, new_value)
        if updated != self._text:
            self._text = updated
            self.textChanged.emit(updated)
        self._refresh_entry_state(line_index)
        self._refresh_modified_summary()
        self._apply_filter()

    def _is_modified(self, line_index: int) -> bool:
        getter = self._getters.get(line_index)
        spec = self._specs.get(line_index)
        original = self._original_values.get(line_index)
        if getter is None or spec is None or original is None:
            return False
        return not self._values_equivalent(spec, original, getter())

    @staticmethod
    def _values_equivalent(spec: FieldSpec, left: str, right: str) -> bool:
        left = left.strip()
        right = right.strip()
        if spec.kind == "bool":
            return (left.casefold() in _TRUE_VALUES) == (
                right.casefold() in _TRUE_VALUES
            )
        if spec.kind == "int":
            try:
                return int(float(left)) == int(float(right))
            except ValueError:
                return left == right
        if spec.kind == "float":
            try:
                return float(left) == float(right)
            except ValueError:
                return left == right
        if spec.kind == "choice":
            return left.casefold() == right.casefold()
        return left == right

    def _refresh_entry_state(self, line_index: int) -> None:
        modified = self._is_modified(line_index)
        badge = self._modified_badges.get(line_index)
        if badge is not None:
            badge.setVisible(modified)
        reset_button = self._reset_buttons.get(line_index)
        default = self._defaults.get(line_index)
        spec = self._specs.get(line_index)
        getter = self._getters.get(line_index)
        if reset_button is not None and spec is not None and getter is not None:
            reset_button.setEnabled(
                default is not None
                and not self._values_equivalent(spec, default, getter())
            )

    def _refresh_modified_summary(self) -> None:
        for line_index in self._getters:
            self._refresh_entry_state(line_index)
        count = self.modified_count
        self.modified_count_label.setText(f"{count} 项已修改")

    def _apply_filter(self, *_args) -> None:
        needle = self.search_input.text().strip().casefold()
        modified_only = self.modified_only.isChecked()
        for group, line_indices in self._groups:
            group_has_visible = False
            for line_index in line_indices:
                entry = self._entry_by_line.get(line_index)
                spec = self._specs.get(line_index)
                row = self._field_rows.get(line_index)
                if entry is None or spec is None or row is None:
                    continue
                haystack = (
                    f"{entry.section}\n{entry.key}\n{spec.label}\n{spec.help_text}"
                ).casefold()
                search_matches = not needle or needle in haystack
                modified_matches = not modified_only or self._is_modified(line_index)
                visible = search_matches and modified_matches
                row.setVisible(visible)
                group_has_visible = group_has_visible or visible
            group.setVisible(group_has_visible)
