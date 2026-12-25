"""Disk usage, pip cache and virtual environment tools."""

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

from pyshelf.services.environments import config_for, mode, set_mode
from pyshelf.services.system import create_env, discover_venvs
from pyshelf.ui.dialogs.new_environment import NewEnvironment
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, box, label, tile
from pyshelf.ui.widgets import Page, action, card, put, table


class Environments(Page):
    def __init__(self, host):
        super().__init__(
            host, "虚拟环境", "为项目创建私有环境，可独立安装依赖或引用基础 Python 的公共包。"
        )
        action(self.heading, "选择解释器", "folder-open-outline", host.pick)
        action(self.heading, "搜索目录", "folder-search-outline", self.find)
        self.create = action(self.heading, "新建私有环境", "plus", self.new, "primary")
        self.overview = card(self.v, False, 14, 12)
        self.overview.addWidget(tile("layers-outline", 0, 43))
        summary = box(vertical=True, gap=4)
        self.mode_title = label("", 14, INK, True)
        self.mode_info = label("", 12, MUTED)
        self.mode_info.setWordWrap(True)
        summary.addWidget(self.mode_title)
        summary.addWidget(self.mode_info)
        self.overview.addLayout(summary, 1)
        self.show_shared = action(
            self.overview, "查看引用包", "package-variant-closed", self.public_packages, "soft"
        )
        host.bind_feature(self.show_shared, "library")
        v = card(self.v, weight=1)
        self.info = label("", 13, MUTED)
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        self.t = table(["环境名称", "类型", "公共包", "解释器路径", "状态"], [136, 104, 105, 0, 72])
        self.t.cellDoubleClicked.connect(lambda *_: self.switch())
        self.t.currentCellChanged.connect(self.selected)
        v.addWidget(self.t, 1)
        bar = box(gap=9)
        self.drop = action(bar, "从列表移除", "close-circle-outline", self.forget, "flat")
        bar.addStretch()
        self.toggle = action(bar, "引用公共包", "link-variant", self.change_mode)
        self.copy = action(bar, "复制路径", "content-copy", self.copy_path)
        self.open = action(bar, "打开目录", "folder-outline", self.folder)
        self.activate = action(bar, "切换环境", "check-circle-outline", self.switch, "primary")
        v.addLayout(bar)
        note = label(
            "搜索选定文件夹下最多 6 层的 venv 环境。移除仅取消本机登记，保留虚拟环境及其文件。",
            12,
            MUTED,
        )
        note.setWordWrap(True)
        self.v.addWidget(note)

    def selected(self, *_):
        key = self.path()
        self.copy.setEnabled(bool(key))
        enabled = mode(key) if key else None
        self.toggle.setEnabled(bool(key and Path(key).is_file() and enabled is not None))
        self.toggle.setText("取消公共引用" if enabled else "引用公共包")
        self.toggle.setToolTip(
            "切换所选私有环境的公共包访问权限"
            if enabled is not None
            else "仅适用于标准 venv 私有环境"
        )
        registered = key in self.host.store.registered()
        self.activate.setEnabled(
            bool(key and Path(key).is_file() and key != self.host.env.currentData())
        )
        self.open.setEnabled(bool(key and Path(key).is_file()))
        self.drop.setEnabled(bool(registered and key != self.host.env.currentData()))

    def path(self):
        idx = self.t.currentRow()
        return self.paths[idx] if 0 <= idx < len(self.paths) else ""

    def refresh(self):
        h = self.host
        self.paths = list(
            dict.fromkeys([h.env.itemData(i) for i in range(h.env.count())] + h.store.registered())
        )
        self.paths.sort(key=lambda x: x != h.env.currentData())
        self.t.setRowCount(0)
        self.t.setRowCount(len(self.paths))
        self.info.setText(
            f"共 {len(self.paths)} 个解释器    ·    当前使用  " + (h.env.currentData() or "无")
        )
        self.create.setEnabled(bool(h.data))
        total = len(h.packages)
        refs = sum(bool(p.get("inherited")) for p in h.packages.values())
        if h.data.get("venv"):
            self.mode_title.setText(
                "当前私有环境  ·  " + ("已引用公共包" if h.data.get("shared") else "完全隔离")
            )
            self.mode_info.setText(
                f"私有安装 {total - refs} 个    ·    引用 {refs} 个    ·    基础解释器  "
                + h.data.get("base_exe", "")
            )
        else:
            self.mode_title.setText("当前公共环境" if h.data else "未选择有效环境")
            self.mode_info.setText(f"当前可见 {total} 个包。新建私有环境时可选择直接复用。")
        self.show_shared.setVisible(bool(h.data.get("venv") and h.data.get("shared")))
        for i, path in enumerate(self.paths):
            p = Path(path)
            virt = config_for(p) is not None
            shared = mode(p)
            active = path == h.env.currentData()
            put(
                self.t,
                i,
                0,
                p.parent.parent.name if virt else p.parent.name,
                BLUE if active else INK,
            )
            put(self.t, i, 1, "私有环境" if virt else "公共环境", MUTED)
            put(
                self.t,
                i,
                2,
                ("已引用" if shared else "隔离" if shared is False else "未知")
                if virt
                else "提供方",
                GREEN if shared else MUTED,
            )
            put(self.t, i, 3, path, MUTED)
            put(
                self.t,
                i,
                4,
                "当前" if active else "可选" if p.is_file() else "失效",
                GREEN if active else MUTED,
            )
        if self.paths:
            self.t.setCurrentCell(0, 0)
        self.selected()

    def register(self, paths):
        for path in paths:
            self.host.store.register(path)
            self.host.add_path(path)
        self.refresh()

    def find(self):
        folder = QFileDialog.getExistingDirectory(self, "选择包含项目或虚拟环境的目录")
        if not folder:
            return

        def ready(res):
            paths, limited = res
            self.register(paths)
            self.host.tell(
                f"找到 {len(paths)} 个虚拟环境"
                + ("，已达扫描上限，请缩小目录范围。" if limited else "")
            )

        self.run(lambda: discover_venvs(folder), ready, "搜索虚拟环境", False)

    def new(self):
        dlg = NewEnvironment(self.host)
        if not dlg.exec():
            return
        exe, folder, shared = dlg.exe, dlg.folder, dlg.shared
        switch = dlg.switch.isChecked()
        self.host.settings.setValue("venvParent", str(folder.parent))
        self.host.prefs.values["venvParent"] = str(folder.parent)

        def ready(path):
            self.register([path])
            if switch:
                self.host.env.setCurrentIndex(self.host.add_path(path))

        self.run(
            lambda: create_env(exe, folder, shared),
            ready,
            "创建私有环境 · " + ("引用公共包" if shared else "完全隔离"),
        )

    def public_packages(self):
        if not self.host.navigate(0):
            return
        self.host.search.clear()
        self.host.filter_mode(0)
        self.host.scope.setCurrentIndex(2)

    def copy_path(self):
        from PySide6.QtWidgets import QApplication

        if self.path():
            QApplication.clipboard().setText(self.path())
            self.host.tell("已复制解释器路径  ·  " + self.path())

    def change_mode(self):
        path = self.path()
        old = mode(path)
        if old is None:
            return
        title = "取消公共引用" if old else "引用公共包"
        impact = (
            "关闭后，依赖公共包的项目可能无法运行。私有安装的包会保留。"
            if old
            else "将引用此环境基础 Python 的可见公共包。私有版本优先，公共包的变化也可能影响项目。"
        )
        if (
            QMessageBox.question(
                self,
                title,
                path
                + "\n\n"
                + impact
                + "\n\n将先备份 pyvenv.cfg。已运行的 Python 程序需要重启才会生效。确认切换？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        active = path == self.host.env.currentData()
        if active:
            self.host.capture(title + "前")

        def ready(backup):
            self.host.log("已备份环境配置：" + backup)
            i = self.host.env.findData(path)
            if i >= 0:
                kind = "私有隔离" if old else "私有共享"
                self.host.env.setItemText(i, " " + Path(path).parent.parent.name + "  ·  " + kind)
            if active:
                self.host.scan(notice=title + "完成")
            else:
                self.refresh()

        self.run(lambda: set_mode(path, not old), ready, title)

    def switch(self):
        if self.path() and Path(self.path()).is_file():
            self.host.env.setCurrentIndex(self.host.add_path(self.path()))

    def folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.path()).parent)))

    def forget(self):
        path = self.path()
        if path == self.host.env.currentData():
            return
        self.host.store.forget(path)
        i = self.host.env.findData(path)
        if i >= 0:
            self.host.env.blockSignals(True)
            self.host.env.removeItem(i)
            self.host.env.blockSignals(False)
        self.refresh()
