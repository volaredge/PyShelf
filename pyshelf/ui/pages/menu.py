"""Edit menu visibility and availability independently, then apply in one save."""

import sqlite3

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QComboBox, QWidget

from pyshelf.ui.features import FEATURES, GROUPS, normalize
from pyshelf.ui.style import BLUE, GREEN, MUTED, ORANGE, box, icon, label
from pyshelf.ui.widgets import action, card, put, table


class Switch(QCheckBox):
    """Keep native keyboard and accessibility behaviour with a compact track."""

    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFixedSize(46, 30)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        color = BLUE if self.isChecked() else "#afbccf"
        if not self.isEnabled():
            color = "#c9d4e7"
        if self.hasFocus():
            painter.setBrush(QColor("#cedefe"))
            painter.drawRoundedRect(QRectF(1, 2, 44, 26), 13, 13)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(4, 5, 38, 20), 10, 10)
        painter.setBrush(QColor("white"))
        painter.drawEllipse(QRectF(24 if self.isChecked() else 6, 7, 16, 16))
        painter.end()


class MenuSettings(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.controls = {}
        outer = box(self, True, gap=9)
        body = card(outer, pad=14, gap=9, weight=1)
        top = box(gap=10)
        self.summary = label("", 14, BLUE, True)
        top.addWidget(self.summary, 1)
        action(top, "全部显示", "eye-outline", lambda: self.all_on("visible"), "flat")
        action(top, "全部启用", "check-all", lambda: self.all_on("enabled"), "flat")
        body.addLayout(top)
        hint = label(
            "关闭「显示」收起菜单，其他页面仍可调用。关闭「启用」会同时停用关联入口。右上角齿轮始终可用。",
            12,
            MUTED,
        )
        hint.setWordWrap(True)
        body.addWidget(hint)
        group_bar = box(gap=8)
        group_bar.addWidget(label("批量设置", 13, MUTED))
        self.group = QComboBox()
        self.group.addItems(GROUPS)
        self.group.setFixedWidth(152)
        group_bar.addWidget(self.group)
        for text, field, state in [
            ("显示整组", "visible", True),
            ("隐藏整组", "visible", False),
            ("启用整组", "enabled", True),
            ("停用整组", "enabled", False),
        ]:
            action(group_bar, text, None, lambda f=field, s=state: self.change_group(f, s), "flat")
        group_bar.addStretch()
        body.addLayout(group_bar)
        self.table = t = table(
            ["功能", "位置", "显示", "启用", "保存后状态"], [0, 168, 104, 104, 162]
        )
        t.setSelectionMode(QAbstractItemView.NoSelection)
        t.setFocusPolicy(Qt.NoFocus)
        t.verticalHeader().setDefaultSectionSize(41)
        t.setRowCount(len(FEATURES))
        for col in (2, 3):
            t.horizontalHeaderItem(col).setTextAlignment(Qt.AlignCenter)
        for i, feature in enumerate(FEATURES):
            cell = put(t, i, 0, "  " + feature.title)
            cell.setIcon(icon(feature.icon, BLUE))
            font = cell.font()
            font.setWeight(QFont.DemiBold)
            cell.setFont(font)
            put(t, i, 1, feature.group, MUTED)
            self.controls[feature.key] = {}
            for col, (field, title) in enumerate([("visible", "显示"), ("enabled", "启用")], 2):
                switch = Switch(feature.title + " · " + title)
                if feature.key == "settings" and field == "enabled":
                    switch.setEnabled(False)
                    switch.setToolTip("保留设置中心，以便随时恢复菜单")
                    switch.setCursor(Qt.ArrowCursor)
                wrapper = QWidget()
                box(wrapper).addWidget(switch, 0, Qt.AlignCenter)
                t.setCellWidget(i, col, wrapper)
                self.controls[feature.key][field] = switch
                switch.toggled.connect(self.changed)
            put(t, i, 4, "")
        body.addWidget(t, 1)
        bar = box(gap=8)
        self.note = label("", 12, MUTED)
        self.note.setWordWrap(True)
        bar.addWidget(self.note, 1)
        action(bar, "恢复默认", "restore", lambda: self.load(normalize()), "flat")
        self.undo = action(bar, "撤销更改", None, lambda: self.load(host.features))
        self.apply = action(bar, "保存设置", "content-save-outline", self.save, "primary")
        outer.addLayout(bar)
        self.load(host.features)

    def load(self, items):
        for key, switches in self.controls.items():
            for field, switch in switches.items():
                switch.blockSignals(True)
                switch.setChecked(items[key][field])
                switch.blockSignals(False)
        self.changed()

    def change_group(self, field, state):
        group = self.group.currentText()
        for i, f in enumerate(FEATURES):
            if f.group == group:
                control = self.controls[f.key][field]
                control.blockSignals(True)
                control.setChecked(state)
                control.blockSignals(False)
        self.changed()
        first = next(i for i, f in enumerate(FEATURES) if f.group == group)
        self.table.scrollToItem(self.table.item(first, 0), QAbstractItemView.PositionAtTop)

    def all_on(self, field):
        for switches in self.controls.values():
            switches[field].setChecked(True)

    def selected(self):
        return {
            key: {f: w.isChecked() for f, w in controls.items()}
            for key, controls in self.controls.items()
        }

    def changed(self):
        values = self.selected()
        visible = enabled = 0
        for i, f in enumerate(FEATURES):
            show = values[f.key]["visible"]
            use = values[f.key]["enabled"]
            visible += show
            enabled += use
            text, color = (
                ("正常", GREEN)
                if show and use
                else ("仅隐藏入口", MUTED)
                if use
                else ("显示但停用", ORANGE)
                if show
                else ("隐藏并停用", ORANGE)
            )
            cell = self.table.item(i, 4)
            cell.setText(text)
            cell.setForeground(QColor(color))
            cell.setToolTip(text)
        self.summary.setText(f"共 {len(values)} 项     显示 {visible}     启用 {enabled}")
        dirty = values != self.host.features
        self.undo.setEnabled(dirty)
        self.apply.setEnabled(dirty)
        self.note.setText(
            "修改尚未保存，保存后立即生效。"
            if dirty
            else "设置仅作用于本机当前用户的所有 Python 环境。"
        )

    def save(self):
        h = self.host
        values = normalize(self.selected())
        if h.tasks.paused and not all(values["tasks"].values()):
            self.note.setText("请先在任务中心点击「继续队列」，再隐藏或停用任务中心。")
            return
        try:
            h.prefs.save("menu", "features", values)
        except sqlite3.Error as exc:
            self.note.setText(f"未能保存菜单设置，原设置不变。{exc}")
            return
        h.features = values
        h.apply_features()
        self.changed()
        self.note.setText(
            "已应用，仅本次会话有效，本地数据库不可写。"
            if h.store.error
            else "菜单设置已保存并生效。"
        )
