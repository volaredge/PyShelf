"""Verified, local wheel storage and offline resolution."""

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QFileDialog, QLineEdit, QMessageBox, QPlainTextEdit

from pyshelf.services import offline, repository, system
from pyshelf.ui.style import BLUE, GREEN, MUTED, ORANGE, box, label
from pyshelf.ui.widgets import Page, action, card, put, table


class Repository(Page):
    def __init__(self, host):
        super().__init__(
            host, "离线仓库", "登记可信 wheel，按版本和平台复用。仅在勾选联网选项后访问软件源。"
        )
        action(self.heading, "选择仓库", "folder-open-outline", self.choose)
        action(self.heading, "导入目录", "folder-plus-outline", self.ingest, "primary")
        self.project_path = ""
        self.project_key = ""
        self.drafts = {}
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.path.setPlaceholderText("先选择本地或共享目录，再导入已有 wheel 文件")
        bar = box(gap=8)
        bar.addWidget(self.path, 1)
        action(bar, "打开", "folder-outline", self.open, "flat")
        action(bar, "重新校验", "refresh", self.scan)
        self.v.addLayout(bar)
        v = card(self.v, weight=1)
        bar = box(gap=8)
        self.count = label("尚未选择仓库", 14, BLUE, True)
        bar.addWidget(self.count, 1)
        self.search = QLineEdit()
        self.search.setMinimumWidth(212)
        self.search.setPlaceholderText("按包名、版本或平台筛选")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        bar.addWidget(self.search)
        action(bar, "加入清单", "plus", self.append, "soft")
        v.addLayout(bar)
        self.t = table(
            ["依赖包", "版本", "Python / ABI / 平台", "大小", "校验状态"], [0, 115, 235, 105, 112]
        )
        self.t.cellDoubleClicked.connect(lambda *_: self.append())
        v.addWidget(self.t, 1)
        h = card(self.v, False, 12, 14)
        self.specs = QPlainTextEdit()
        self.specs.setStyleSheet("background:#f5f8fd;color:#243a59;border:1px solid #dbe3ef;")
        self.specs.setFixedHeight(88)
        self.specs.setPlaceholderText(
            "双击仓库中的包或输入清单，每行一个包。\n自动解析当前环境所需的关联依赖。"
        )
        h.addWidget(self.specs, 1)
        col = box(vertical=True, gap=7)
        self.online = QCheckBox("允许使用当前软件源补齐依赖")
        self.online.setToolTip("允许 pip 合并本地和在线候选，未固定版本可能选择更新的在线版本。")
        col.addWidget(host.bind_feature(self.online, "download"))
        bar = box(gap=7)
        action(bar, "导出离线包", "tray-arrow-down", lambda: self.resolve(False))
        host.bind_feature(
            action(
                bar, "校验并安装", "check-circle-outline", lambda: self.resolve(True), "primary"
            ),
            "import",
        )
        col.addLayout(bar)
        h.addLayout(col)
        self.rows = []
        self.temp = []

    def use_project(self, key, folder):
        if key != self.project_key:
            self.drafts[self.project_key] = self.specs.toPlainText()
            self.specs.setPlainText(self.drafts.get(key, ""))
            self.project_key = key
        self.project_path = folder
        self.online.setChecked(False)

    def refresh(self):
        current = self.project_path or self.host.prefs.values["repository"]
        if current != self.path.text():
            self.path.setText(current)
            self.render([])
            if current:
                self.scan()

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "选择仓库目录", self.path.text())
        if folder:
            self.project_path = ""
            self.host.prefs.values["repository"] = folder
            self.host.settings.setValue("repository", folder)
            self.refresh()

    def open(self):
        if self.path.text():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.path.text()))

    def ingest(self, src=None):
        dest = self.path.text()
        if not dest:
            self.choose()
            dest = self.path.text()
        if not dest:
            return
        if src is None:
            src = QFileDialog.getExistingDirectory(
                self, "选择可信 wheel 来源目录（递归读取，可选仓库自身）", dest
            )
        if not src:
            return
        known = self.host.prefs.catalog(dest)

        def ready(answer, e):
            found, skipped = answer
            self.host.prefs.save("wheels", dest_key(dest), self.host.prefs.catalog(dest) | found)
            if self.path.text() == dest:
                self.scan()
            return f"已登记 {len(found)} 个 · 跳过 {skipped} 个，详见任务日志"

        self.host.tasks.submit(
            "导入仓库",
            lambda log, stop: repository.ingest(src, dest, known, log, stop),
            ready,
            "repo",
            requires=("repository",),
        )

    def scan(self):
        dest = self.path.text()
        if not dest:
            return
        known = self.host.prefs.catalog(dest)
        self.count.setText(self.host.tasks.submission_note("校验"))

        def ready(rows, e):
            if self.path.text() == dest:
                self.render(rows)
            return f"共 {len(rows)} 项"

        self.host.tasks.submit(
            "校验仓库",
            lambda log, stop: repository.catalog(dest, known, log, stop),
            ready,
            "repo",
            requires=("repository",),
        )

    def render(self, rows):
        self.rows = rows
        self.t.setRowCount(len(rows))
        valid = [r for r in rows if r["state"] == "已校验"]
        for i, r in enumerate(rows):
            put(self.t, i, 0, r["name"]).setToolTip(r["file"] + "\n" + r.get("sha256", ""))
            put(self.t, i, 1, r["version"], BLUE)
            put(self.t, i, 2, r["tags"], MUTED)
            put(self.t, i, 3, system.display(r["size"]), MUTED)
            put(self.t, i, 4, r["state"], GREEN if r["state"] == "已校验" else ORANGE)
        self.count.setText(
            f"{len(valid)} 个已校验  ·  {system.display(sum(r['size'] for r in valid))}  ·  {len(rows) - len(valid)} 个待处理"
        )
        self.filter()

    def filter(self, *_):
        for i, r in enumerate(self.rows):
            self.t.setRowHidden(
                i, self.search.text().lower() not in (r["file"] + r["tags"]).lower()
            )

    def append(self):
        i = self.t.currentRow()
        if i < 0:
            return
        r = self.rows[i]
        if r["state"] != "已校验":
            QMessageBox.information(
                self, "尚未校验", "请先导入可信原件。已有文件可选择仓库目录本身进行登记。"
            )
            return
        self.specs.appendPlainText(f"{r['name']}=={r['version']}")

    def resolve(self, install):
        h = self.host
        if not h.permit("repository") or (install and not h.permit("import")):
            return
        if "pip" not in h.packages or h.job or h.background:
            h.tell("请等待环境准备完成并选择有 pip 的解释器。")
            return
        dest = self.path.text()
        known = h.prefs.catalog(dest)
        try:
            if not dest or not known:
                raise ValueError("请选择仓库并导入可信 wheel。")
            text = "\n".join(offline.requirements(self.specs.toPlainText()))
        except ValueError as exc:
            QMessageBox.information(self, "仓库清单", str(exc))
            return
        import tempfile

        if install:
            temp = tempfile.TemporaryDirectory(prefix="pyshelf-install-")
            self.temp.append(temp)
            parent = temp.name
        else:
            parent = QFileDialog.getExistingDirectory(
                self, "保存完整离线包", h.settings.value("downloadDir", "")
            )
            if not parent:
                return
        online = self.online.isChecked() and h.enabled("download")
        data = h.data.copy()
        exe = h.env.currentData()

        def ready(answer, entry):
            folder, plan = answer
            entry.folder = folder
            if (
                install
                and h.enabled("import")
                and h.enabled("repository")
                and h.env.currentData() == exe
                and not (h.job or h.background or getattr(h, "transfer_dialog", None))
                and self.isVisible()
            ):
                QTimer.singleShot(
                    0,
                    lambda: (
                        h.transfer(True, folder=folder)
                        if h.env.currentData() == exe and not getattr(h, "transfer_dialog", None)
                        else None
                    ),
                )
            return f"已生成 {len(plan['files'])} 个包" + (
                "，临时目录可在本次会话的任务中心打开"
                if install and h.enabled("tasks") and h.shown("tasks")
                else ""
            )

        h.tasks.submit(
            "仓库安装预检" if install else "导出离线包",
            lambda log, stop: repository.bundle(
                exe, data, dest, known, parent, text, log, stop, online
            ),
            ready,
            "repo",
            requires=("repository",)
            + (("import",) if install else ())
            + (("download",) if online else ()),
        )


def dest_key(folder):
    from pyshelf.services.policy import identity

    return identity(folder)
