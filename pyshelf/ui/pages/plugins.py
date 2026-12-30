"""Local plugin management. Inspect manifests without executing their code."""

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QLineEdit, QMessageBox, QPlainTextEdit, QWidget

from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, box, icon, label
from pyshelf.ui.widgets import action, card, put, table

LABELS = {
    "environment.read": "读取环境",
    "history.read": "读取操作历史",
    "logs.view": "查看日志",
    "task.submit": "后台任务",
    "cache.manage": "管理缓存",
    "network": "联网",
}


def permissions(s):
    return "、".join(LABELS[p] for p in s.permissions) or "未声明"


class PluginCenter(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.manager = host.plugins
        self.rows = []
        outer = box(self, True, gap=10)
        head = box(gap=8)
        self.count = label("", 14, BLUE, True)
        head.addWidget(self.count, 1)
        self.enable_all = action(
            head,
            "启用全部内置",
            "check-all",
            lambda: self.perform(self.manager.enable_builtins),
            "soft",
        )
        action(head, "插件目录", "folder-open-outline", self.folder, "flat")
        self.scan = action(head, "重新扫描", "refresh", lambda: self.perform(self.manager.rescan))
        self.add = action(head, "安装本地插件", "plus", self.install, "primary")
        outer.addLayout(head)
        body = box(gap=12)
        outer.addLayout(body, 1)
        left = card(body, pad=12, gap=8, weight=6)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("搜索名称、功能说明、ID 或状态")
        self.search.textChanged.connect(lambda *_: self.refresh())
        left.addWidget(self.search)
        self.t = t = table(["插件名称", "版本", "来源", "状态"], [0, 78, 80, 98])
        t.verticalHeader().setDefaultSectionSize(45)
        t.currentCellChanged.connect(self.details)
        t.cellDoubleClicked.connect(lambda *_: self.open_page())
        left.addWidget(t, 1)
        self.empty = label("没有符合条件的插件", 13, MUTED)
        self.empty.setAlignment(Qt.AlignCenter)
        left.addWidget(self.empty, 1)
        right = card(body, pad=15, weight=4)
        self.title = label("插件详情", 16, INK, True)
        self.title.setWordWrap(True)
        right.addWidget(self.title)
        self.info = QPlainTextEdit(readOnly=True)
        self.info.setStyleSheet(
            "QPlainTextEdit{background:white;color:#415772;padding:0;font-family:'Microsoft YaHei UI';}"
        )
        right.addWidget(self.info, 1)
        actions = box(gap=6)
        self.remove = action(actions, "移除", None, self.uninstall, "flat")
        actions.addStretch()
        self.open = action(actions, "打开", None, self.open_page, "soft")
        self.toggle = action(actions, "停用", None, self.switch, "primary")
        right.addLayout(actions)
        note = label(
            "仅安装可信的本地插件。插件与主程序在同一进程运行，权限声明不提供系统隔离。", 12, MUTED
        )
        note.setWordWrap(True)
        outer.addWidget(note)

    def selected(self):
        i = self.t.currentRow()
        return self.rows[i][0] if 0 <= i < len(self.rows) else None

    def refresh(self, focus=None):
        mgr = self.manager
        selected = self.selected()
        target = focus or (selected.id if selected else None)
        rows = []
        active = 0
        for s in mgr.specs.values():
            state, detail = mgr.status(s)
            active += mgr.available(s)
            rows.append((s, s.name, state, detail))
        rows.extend(
            (None, path.name, "文件异常", str(path) + "\n" + error) for path, error in mgr.errors
        )
        self.count.setText(
            "安全模式 · 已跳过插件加载"
            if mgr.safe
            else f"共 {len(rows)} 项    ·    可用 {active}    ·    已加载 {len(mgr.loaded)}"
        )
        text = self.search.text().strip().casefold()
        self.rows = [
            r
            for r in rows
            if text
            in (
                r[1] + " " + r[2] + " " + (r[0].id + " " + r[0].description if r[0] else "")
            ).casefold()
        ]
        t = self.t
        t.blockSignals(True)
        t.setRowCount(0)
        t.setRowCount(len(self.rows))
        chosen = 0
        for i, (s, name, status, detail) in enumerate(self.rows):
            if s and s.id == target:
                chosen = i
            cell = put(t, i, 0, "  " + name)
            cell.setToolTip(s.description if s else detail)
            cell.setIcon(icon(s.icon if s else "alert-circle-outline", BLUE if s else ORANGE))
            put(t, i, 1, s.version if s else "—", MUTED)
            put(t, i, 2, ("内置" if s.builtin else "本地") if s else "—", MUTED)
            put(t, i, 3, status, GREEN if not detail else ORANGE).setToolTip(detail or status)
        if self.rows:
            t.setCurrentCell(chosen, 0)
        t.blockSignals(False)
        t.setVisible(bool(self.rows))
        self.empty.setVisible(not self.rows)
        self.add.setEnabled(not mgr.safe)
        self.scan.setEnabled(not mgr.safe)
        self.enable_all.setEnabled(
            not mgr.safe and any(s.builtin and s.id in mgr.disabled for s in mgr.specs.values())
        )
        self.details()

    def details(self, *_):
        s = self.selected()
        i = self.t.currentRow()
        mgr = self.manager
        state, reason = self.rows[i][2:] if 0 <= i < len(self.rows) else ("", "")
        self.title.setText(s.name if s else "插件详情")
        if s:
            deps = "、".join(k + v for k, v in s.dependencies.items()) or "无"
            info = f"功能说明\n{s.description}\n\n{s.id}\n\n{state}    ·    {s.group}\nSDK {s.api}    ·    PyShelf {s.requires}\n插件依赖    {deps}\n声明权限    {permissions(s)}"
            if reason:
                info += "\n\n" + reason
            elif s.id not in mgr.loaded:
                info += "\n\n首次打开时加载。"
            if not s.builtin:
                info += f"\n\n{s.path}\nSHA-256  {s.digest}"
        else:
            info = reason or "选择插件查看详情。"
        self.info.setPlainText(info)
        self.remove.setVisible(bool(s and not s.builtin))
        self.remove.setEnabled(not mgr.safe)
        self.open.setEnabled(bool(s and mgr.available(s)))
        enable = bool(s and (s.id in mgr.disabled or not mgr.trusted(s) or s.id in mgr.failures))
        self.toggle.setText(
            "信任并启用"
            if s and not mgr.trusted(s)
            else "重试"
            if s and s.id in mgr.failures
            else "启用"
            if enable
            else "停用"
        )
        if state == "功能停用":
            self.toggle.setText("功能控制")
        self.toggle.setEnabled(bool(s and not mgr.safe and not s.compatibility()))

    def perform(self, fn):
        try:
            focus = fn()
            self.refresh(focus)
        except Exception as exc:
            QMessageBox.warning(self, "插件操作未完成", str(exc))

    def folder(self):
        def show():
            self.manager.folder.mkdir(exist_ok=True, parents=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.manager.folder))):
                raise OSError(str(self.manager.folder))

        self.perform(show)

    def confirm(self, s):
        msg = QMessageBox(self)
        msg.setWindowTitle("确认插件来源")
        msg.setTextFormat(Qt.PlainText)
        msg.setText(
            f"{s.name}    {s.version}\n{s.id}\n{s.path}\n\n{s.description}\n声明权限    {permissions(s)}\n\n此插件可使用当前用户权限运行 Python 代码，包括访问文件和网络。只应启用已审核的可信插件。是否信任并启用？"
        )
        msg.setDetailedText("内容 SHA-256\n" + s.digest)
        msg.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        msg.setDefaultButton(QMessageBox.No)
        return msg.exec() == QMessageBox.Yes

    def install(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择本地插件", "", "PyShelf 插件 (*.pysplugin)"
            )
        if path:

            def run():
                pid = self.manager.install(path, self.confirm)
                if pid:
                    self.search.clear()
                    self.host.tell("已安装插件 · " + pid)
                return pid

            self.perform(run)

    def switch(self):
        s = self.selected()
        if not s:
            return
        mgr = self.manager
        if mgr.status(s)[0] == "功能停用":
            menu = self.host.preferences.menu
            self.host.preferences.tabs.setCurrentWidget(menu)
            menu.table.scrollToItem(
                menu.table.item(self.host.catalog.index(self.host.by_key[s.key]), 0)
            )
            return
        enable = s.id in mgr.disabled or not mgr.trusted(s) or s.id in mgr.failures
        if enable and not mgr.trusted(s) and not self.confirm(s):
            return
        self.perform(lambda: mgr.toggle(s, enable))

    def open_page(self):
        s = self.selected()
        if s and self.manager.available(s):
            self.host.open_feature(s.id)
            self.refresh()

    def uninstall(self):
        s = self.selected()
        if (
            s
            and not s.builtin
            and QMessageBox.question(
                self,
                "移除本地插件",
                "将插件移到插件目录内的 .removed- 备份，保留设置。继续移除 " + s.id + " ？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):

            def run():
                backup = self.manager.remove(s)
                self.host.tell("插件已移除，备份保存在 " + str(backup))

            self.perform(run)
