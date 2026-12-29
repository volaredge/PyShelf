"""Environment management view."""

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
    QSizePolicy,
)

from pyshelf.data import workspace
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, box, icon, label
from pyshelf.ui.widgets import Page, action, card, put, table


class Snapshots(Page):
    def __init__(self, host):
        super().__init__(host, "环境快照", "将参考环境与目标环境对比，按需下载差异或恢复版本。")
        action(self.heading, "导入快照", "tray-arrow-up", self.load)
        self.export_btn = action(self.heading, "导出当前", "tray-arrow-down", self.export)
        self.save_btn = action(self.heading, "保存快照", "camera-outline", self.save, "primary")
        row = card(self.v, False)
        self.selectors = []
        for i, title in enumerate(["参考环境  ·  需要的版本", "目标环境  ·  已有的版本"]):
            if i:
                action(row, "", "swap-horizontal", self.swap, "flat").setToolTip("交换对比方向")
            v = box(vertical=True, gap=5)
            v.addWidget(label(title, 12, MUTED, True))
            combo = QComboBox()
            arrow = QLabel(combo)
            arrow.setPixmap(icon("chevron-down").pixmap(17, 17))
            arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
            arrow.setFixedSize(19, 19)
            box(combo, pad=(0, 0, 7, 0)).addWidget(arrow, 0, Qt.AlignRight | Qt.AlignVCenter)
            combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            combo.currentIndexChanged.connect(self.compare)
            v.addWidget(combo)
            row.addLayout(v, 1)
            self.selectors.append(combo)
        self.want, self.have = self.selectors
        v = card(self.v, pad=(14, 11, 14, 10), weight=1)
        bar = box(gap=8)
        self.summary = label("", 13, INK, True)
        bar.addWidget(self.summary, 1)
        self.same = QCheckBox("显示相同项")
        self.same.toggled.connect(self.compare)
        bar.addWidget(self.same)
        action(bar, "选择全部差异", "checkbox-marked-outline", self.select, "flat")
        action(bar, "清空", None, lambda: self.select(False), "flat")
        v.addLayout(bar)
        self.table = table(["包名称", "参考版本", "目标版本", "变更类型"], [0, 145, 145, 130])
        self.table.itemChanged.connect(self.count)
        v.addWidget(self.table, 1)
        self.tip = label("", 12, MUTED)
        self.tip.setWordWrap(True)
        v.addWidget(self.tip)
        row = box(gap=9)
        self.n = label("", 13, BLUE, True)
        row.addWidget(self.n, 1)
        self.restore = action(row, "恢复到当前环境", "restore", self.revert)
        self.delta = action(row, "下载差异包", "download-outline", self.download, "primary")
        v.addLayout(row)
        self.reference = self.baseline = None

    def refresh(self, left=None, right=None):
        self.save_btn.setEnabled(bool(self.host.data))
        self.export_btn.setEnabled(bool(self.host.data))
        names = self.host.store.options()
        for c, preferred in zip(self.selectors, (left, right)):
            old = c.currentData() if preferred is None else preferred
            c.blockSignals(True)
            c.clear()
            if self.host.data:
                c.addItem("当前环境  ·  " + self.host.data["env"]["python_full_version"], 0)
                c.setItemData(0, self.host.env.currentData(), Qt.ToolTipRole)
            for key, stamp, title, exe in names:
                c.addItem(f"{title}  ·  {stamp}", key)
                c.setItemData(c.count() - 1, exe or title, Qt.ToolTipRole)
            c.setCurrentIndex(max(0, c.findData(old)))
            c.blockSignals(False)
        if (
            left is None
            and right is None
            and self.want.currentData() == self.have.currentData()
            and self.want.count() > 1
        ):
            self.want.setCurrentIndex(1)
        self.compare()

    def doc(self, c):
        if c.currentData():
            return self.host.store.get(c.currentData())
        return workspace.snapshot(self.host.data) if self.host.data else None

    def compare(self, *_):
        self.reference = a = self.doc(self.want)
        self.baseline = b = self.doc(self.have)
        changes = list(workspace.changes(a, b)) if a and b else []
        counts = {
            s: sum(row[3] == s for row in changes)
            for s in ["缺少", "升级", "降级", "仅目标有", "相同"]
        }
        visible = [r for r in changes if self.same.isChecked() or r[3] != "相同"]
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(visible))
        for i, (key, want, have, state) in enumerate(visible):
            local = key in a["local"] or key in b["local"]
            cell = put(self.table, i, 0, key)
            put(self.table, i, 1, want)
            put(self.table, i, 2, have)
            put(
                self.table,
                i,
                3,
                "原来源安装" if local else state,
                {"缺少": BLUE, "升级": GREEN, "降级": ORANGE}.get(state, MUTED),
            )
            if not local and state not in ("相同", "仅目标有"):
                cell.setCheckState(Qt.Checked)
        self.table.blockSignals(False)
        self.summary.setText("    ".join(f"{k} {v}" for k, v in counts.items()))
        note = "仅目标已有的包不会被卸载。原来源安装的包需另行处理。"
        if a and b and a["target"] != b["target"]:
            note = "两端平台或版本不同，将按目标环境下载。部分参考版本可能没有适用的 wheel。"
        if not visible:
            note = "未发现版本差异。可导入内网快照作为目标，或勾选「显示相同项」。"
        self.tip.setText(note)
        self.count()

    def swap(self):
        self.refresh(self.have.currentData(), self.want.currentData())

    def select(self, on=True):
        self.table.blockSignals(True)
        for i in range(self.table.rowCount()):
            item = self.table.item(i, 0)
            if item.data(Qt.CheckStateRole) is not None:
                item.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.table.blockSignals(False)
        self.count()

    def specs(self):
        return [
            self.table.item(i, 0).text() + "==" + self.table.item(i, 1).text()
            for i in range(self.table.rowCount())
            if self.table.item(i, 0).checkState() == Qt.Checked
        ]

    def count(self, *_):
        n = len(self.specs())
        self.n.setText(f"已选择 {n} 项")
        self.restore.setEnabled(
            self.host.enabled("online")
            and self.host.enabled("library")
            and n > 0
            and self.have.currentData() == 0
            and "pip" in self.host.packages
        )
        self.delta.setEnabled(
            self.host.enabled("download") and n > 0 and "pip" in self.host.packages
        )

    def save(self):
        if not self.host.data:
            return
        name, ok = QInputDialog.getText(self, "保存环境快照", "快照名称", text="手动快照")
        if ok:
            key = self.host.capture(name.strip()[:64] or "手动快照")
            if key:
                self.refresh(key, 0)
                self.same.setChecked(True)
                self.host.tell("快照已保存，可从参考环境中选择。")

    def load(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "导入内网环境快照", "", "PyShelf 快照 (*.json)"
            )
        if path:
            try:
                doc = workspace.read_snapshot(path)
                key = self.host.store.add(doc, Path(path).stem)
                self.refresh(0, key)
                self.host.record("导入快照", "成功", Path(path).name)
            except Exception as exc:
                QMessageBox.warning(self, "无法导入快照", str(exc))

    def export(self):
        if not self.host.data:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出当前环境快照", "PyShelf-snapshot.json", "JSON (*.json)"
        )
        if path:
            try:
                Path(path).write_text(
                    json.dumps(workspace.snapshot(self.host.data), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                self.host.tell("快照已导出  ·  " + path)
                self.host.record("导出快照", "成功", path)
            except OSError as exc:
                QMessageBox.warning(self, "导出失败", str(exc))

    def download(self):
        self.host.transfer(False, self.baseline, "\n".join(self.specs()))

    def revert(self):
        if self.have.currentData() == 0:
            self.host.manage(initial="\n".join(self.specs()))
