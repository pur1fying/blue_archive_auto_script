from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qfluentwidgets import ComboBox, SpinBox, SwitchButton

from gui.util import notification


class Layout(QWidget):
    def __init__(self, parent=None, config=None):
        super().__init__(parent=parent)
        self.config = config
        self.mode_items = [
            ("manual_only", self.tr("纯手动（仅领奖励）")),
            ("auto", self.tr("全自动")),
            ("manual_high", self.tr("高难手动（留票冲分）")),
        ]
        self.mode_keys = [k for k, _ in self.mode_items]
        self.mode_labels = [v for _, v in self.mode_items]

        difficulties = list(config.static_config.total_assault_difficulties[config.server_mode])
        self.vBoxLayout = QVBoxLayout(self)
        self.vBoxLayout.setContentsMargins(20, 16, 20, 20)
        self.vBoxLayout.setSpacing(12)

        # 1. 运行模式
        cur_mode = str(self.config.get("totalForceFightMode") or "manual_only")
        if cur_mode not in self.mode_keys:
            cur_mode = "manual_only"
        self.mode_combo = ComboBox(self)
        self.mode_combo.addItems(self.mode_labels)
        self.mode_combo.setCurrentIndex(self.mode_keys.index(cur_mode))
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self._add_row(self.tr("运行模式"), self.mode_combo)

        # 2. 自动通关难度（全自动 / 高难手动生效）
        self.auto_diff_combo = self._make_diff_combo(
            difficulties, "totalForceFightDifficulty", self.tr("自动通关难度")
        )
        self._add_row(self.tr("自动通关难度（全自动 / 高难手动）"), self.auto_diff_combo)

        # 3. 高难目标难度（高难手动生效，过此关后自动清票）
        self.manual_diff_combo = self._make_diff_combo(
            difficulties, "totalForceFightManualDifficulty", self.tr("高难目标难度")
        )
        self._add_row(self.tr("高难目标难度（通关后自动清票）"), self.manual_diff_combo)

        # 4. 未过目标高难保留票数（-1 表示全留，0~6 表示至少留 n 张）
        self.reserve_spin = SpinBox(self)
        self.reserve_spin.setMinimum(-1)
        self.reserve_spin.setMaximum(6)
        raw_reserve = self.config.get("totalForceFightReserveTickets")
        try:
            reserve_val = int(raw_reserve)
        except (TypeError, ValueError):
            reserve_val = 1
        self.reserve_spin.setValue(max(-1, min(6, reserve_val)))
        self.reserve_spin.valueChanged.connect(
            lambda v: self._save("totalForceFightReserveTickets", int(v), self.tr("未过目标高难保留票数"))
        )
        self._add_row(self.tr("未过目标高难保留票数（-1 全留）"), self.reserve_spin)

        # 5. 首选起始编队（游戏内 1~4 编队）
        self.formation_combo = ComboBox(self)
        formations = ["1", "2", "3", "4"]
        self.formation_combo.addItems(formations)
        cur_form = str(self.config.get("totalForceFightFormation") or "1")
        self.formation_combo.setCurrentIndex(formations.index(cur_form) if cur_form in formations else 0)
        self.formation_combo.currentTextChanged.connect(
            lambda v: self._save("totalForceFightFormation", str(v), self.tr("首选起始编队"))
        )
        self._add_row(self.tr("首选起始编队（游戏内编队）"), self.formation_combo)

        # 6. 自动进行本战 / 本战后自动快速战斗
        self.auto_fight_switch = SwitchButton(self)
        self.auto_fight_switch.setChecked(bool(self.config.get("totalForceFightAutoFight")))
        self.auto_fight_switch.checkedChanged.connect(
            lambda v: self._save("totalForceFightAutoFight", bool(v), self.tr("自动进行本战"))
        )
        self._add_row(self.tr("自动进行本战"), self.auto_fight_switch)

        self.enable_sweep_switch = SwitchButton(self)
        self.enable_sweep_switch.setChecked(bool(self.config.get("totalForceFightEnableSweep")))
        self.enable_sweep_switch.checkedChanged.connect(
            lambda v: self._save("totalForceFightEnableSweep", bool(v), self.tr("本战后自动快速战斗"))
        )
        self._add_row(self.tr("本战后自动快速战斗"), self.enable_sweep_switch)

        self._apply_mode_enabled_state(cur_mode)

    def _add_row(self, label_text: str, widget: QWidget):
        row = QHBoxLayout()
        row.addWidget(QLabel(label_text, self), 0, Qt.AlignLeft)
        row.addStretch(1)
        row.addWidget(widget, 0, Qt.AlignRight)
        self.vBoxLayout.addLayout(row)

    def _make_diff_combo(self, difficulties: list, key: str, label: str) -> ComboBox:
        combo = ComboBox(self)
        cur = str(self.config.get(key) or (difficulties[0] if difficulties else "NORMAL"))
        items = list(difficulties)
        if cur and cur not in items:
            items.append(cur)
        combo.addItems(items)
        if cur in items:
            combo.setCurrentIndex(items.index(cur))
        combo.currentTextChanged.connect(lambda v: self._save(key, str(v), label))
        return combo

    def _apply_mode_enabled_state(self, mode: str):
        is_auto_enabled = mode in ("auto", "manual_high")
        is_manual_high = mode == "manual_high"
        self.auto_diff_combo.setEnabled(is_auto_enabled)
        self.formation_combo.setEnabled(is_auto_enabled)
        self.auto_fight_switch.setEnabled(is_auto_enabled)
        self.enable_sweep_switch.setEnabled(is_auto_enabled)
        self.manual_diff_combo.setEnabled(is_manual_high)
        self.reserve_spin.setEnabled(is_manual_high)

    def _on_mode_changed(self, index: int):
        mode = self.mode_keys[index]
        self._apply_mode_enabled_state(mode)
        self._save("totalForceFightMode", mode, self.tr("运行模式"))

    def _save(self, key: str, value, label: str):
        self.config.update(key, value)
        if not getattr(self.config, "is_draft", False):
            notification.success(
                self.tr("设置成功"),
                f"{label}{self.tr('已经被设置为：')}{value}",
                self.config,
            )
