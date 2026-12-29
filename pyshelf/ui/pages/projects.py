"""Project source inspection and reusable requirement groups."""

from pathlib import Path

from packaging.utils import canonicalize_name
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
)

from pyshelf.services import offline, projects
from pyshelf.ui.style import BLUE, GREEN, MUTED, ORANGE, box, label, tile
from pyshelf.ui.widgets import Page, action, card, put, table


def write_specs(owner, text):
    path, _ = QFileDialog.getSaveFileName(owner, "导出依赖", "requirements.txt", "清单 (*.txt)")
    if path:
        try:
            Path(path).write_text(text.strip() + "\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(owner, "保存失败", str(exc))


ACTIONS = {
    "editor": "editor",
    "template": "templates",
    "repository": "repository",
    "install": "library",
    "download": "download",
}


def send(page, op, text):
    h = page.host
    if op in ACTIONS and not h.permit(ACTIONS[op]):
        return
    try:
        specs = "\n".join(offline.requirements(text))
        if op == "export":
            write_specs(page, specs)
        elif op == "editor":
            if h.navigate(11):
                h.editor.replace(text)
        elif op == "template":
            if h.navigate(8):
                h.templates.draft(specs)
        elif op == "repository":
            if h.navigate(7):
                h.repository.specs.setPlainText(specs)
        elif h.job or h.background or "pip" not in h.packages:
            raise ValueError("请等待环境就绪，并选择已安装 pip 的解释器。")
        elif op == "install":
            h.manage(initial=specs)
        else:
            h.transfer(False, specs=specs)
    except ValueError as exc:
        QMessageBox.information(page, "检查清单", str(exc))


def links(page, layout, template=False):
    for op, text, glyph in [
        ("editor", "编辑清单", "file-edit-outline"),
        ("export", "导出清单", "tray-arrow-down"),
        ("template", "存为模板", "bookmark-outline"),
        ("repository", "从仓库获取", "archive-outline"),
        ("download", "离线下载", "download-outline"),
        ("install", "预览安装", "plus"),
    ]:
        if op == "template" and template:
            continue
        link = action(
            layout,
            text,
            glyph,
            lambda key=op: send(page, key, page.specs_text()),
            "primary"
            if op == "install"
            else "flat"
            if op in ("export", "template", "editor")
            else "",
        )
        if op in ACTIONS:
            page.host.bind_feature(link, ACTIONS[op], *(("online",) if op == "install" else ()))


class Projects(Page):
    def __init__(self, host):
        super().__init__(
            host, "项目分析", "静态读取 Python 导入语句，不执行源码。可选依赖和动态导入请手动核对。"
        )
        action(self.heading, "选择项目", "folder-open-outline", self.choose)
        self.start = action(self.heading, "分析依赖", "magnify", self.scan, "primary")
        self.root = QLineEdit()
        self.root.setPlaceholderText("项目根目录，自动跳过虚拟环境和构建产物")
        self.root.textChanged.connect(self.reset)
        self.v.addWidget(self.root)
        v = card(self.v, weight=1)
        bar = box(gap=8)
        self.count = label("选择目录后开始分析", 14, BLUE, True)
        bar.addWidget(self.count, 1)
        action(bar, "勾选缺失项", "check-all", lambda: self.select(False), "flat")
        action(bar, "勾选已识别项", "check", lambda: self.select(True), "flat")
        v.addLayout(bar)
        self.t = table(
            ["导入模块", "安装包 · 双击修正", "版本", "状态", "引用文件"], [162, 182, 106, 90, 0]
        )
        self.t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.t.itemChanged.connect(self.edited)
        v.addWidget(self.t, 1)
        self.note = label("待确认的模块不会加入清单。核实包名后双击第二列填写，再勾选。", 12, MUTED)
        v.addWidget(self.note)
        bar = box(gap=6)
        bar.addStretch()
        links(self, bar)
        v.addLayout(bar)
        self.reset()

    def reset(self, *_):
        self.rows = []
        self.t.setRowCount(0)
        self.count.setText("选择目录后开始分析")
        self.scanned = None

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "选择项目", self.root.text())
        if path:
            self.root.setText(path)

    def scan(self):
        root = self.root.text().strip()
        path = Path(root)
        if (
            not root
            or not (path.is_dir() or (path.is_file() and path.suffix.lower() in (".py", ".pyw")))
            or not self.host.data
        ):
            self.count.setText("请选择有效项目目录或 Python 文件，并选择环境")
            return
        data = self.host.data
        self.count.setText(self.host.tasks.submission_note("分析任务"))

        def ready(answer, entry):
            rows, n, errors = answer
            if self.root.text().strip() != root or self.host.data is not data:
                return "目录或环境已切换，请重新分析"
            self.rows = rows
            self.scanned = data
            self.files = n
            self.errors = errors
            self.render()
            return f"分析 {n} 个文件 · 跳过 {len(errors)} 个"

        self.host.tasks.submit(
            "项目分析",
            lambda log, stop: projects.analyse(root, data, log, stop),
            ready,
            "project",
            requires=("projects",),
        )

    def refresh(self):
        if self.scanned is not None and self.scanned is not self.host.data:
            self.reset()

    def render(self):
        self.t.blockSignals(True)
        self.t.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            item = put(self.t, i, 0, r["module"])
            item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            editor = put(self.t, i, 1, r["name"] or "双击填写", BLUE)
            editor.setFlags(editor.flags() | Qt.ItemIsEditable)
            if r["choices"]:
                editor.setToolTip("候选包 · " + ", ".join(r["choices"]))
            put(self.t, i, 4, ", ".join(r["files"]), MUTED)
            self.update_row(i)
        self.t.blockSignals(False)
        self.select(False)
        self.note.setText(
            f"已扫描 {self.files} 个文件，跳过 {len(self.errors)} 个。双击第二列可修正包名，勾选后执行操作。"
        )
        self.note.setToolTip("\n".join(self.errors[:25]))

    def update_row(self, i):
        key = self.rows[i]["name"]
        pkg = self.host.packages.get(key)
        put(self.t, i, 2, pkg["version"] if pkg else "—")
        put(
            self.t,
            i,
            3,
            "已安装" if pkg else "缺失" if key else "待确认",
            GREEN if pkg else ORANGE if key else MUTED,
        )
        for col in (2, 3, 4):
            cell = self.t.item(i, col)
            cell.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)

    def edited(self, item):
        i = item.row()
        self.t.blockSignals(True)
        if item.column() == 1:
            try:
                key = canonicalize_name(item.text().strip(), validate=True)
            except ValueError:
                key = ""
            self.rows[i]["name"] = key
            item.setText(key or "双击填写")
            self.update_row(i)
            self.t.item(i, 0).setCheckState(Qt.Unchecked)
        if not self.rows[i]["name"]:
            self.t.item(i, 0).setCheckState(Qt.Unchecked)
        self.t.blockSignals(False)
        self.summary()

    def select(self, all_rows):
        self.t.blockSignals(True)
        for i, r in enumerate(self.rows):
            check = r["name"] and (all_rows or r["name"] not in self.host.packages)
            self.t.item(i, 0).setCheckState(Qt.Checked if check else Qt.Unchecked)
        self.t.blockSignals(False)
        self.summary()

    def summary(self):
        missing = sum(bool(r["name"]) and r["name"] not in self.host.packages for r in self.rows)
        unknown = sum(not r["name"] for r in self.rows)
        self.count.setText(
            f"{len(self.rows)} 个模块    缺失 {missing}    待确认 {unknown}    已选 {len(self.specs_text().splitlines())} 个包"
        )

    def specs_text(self):
        return "\n".join(
            dict.fromkeys(
                r["name"]
                for i, r in enumerate(self.rows)
                if r["name"] and self.t.item(i, 0).checkState() == Qt.Checked
            )
        )


class Templates(Page):
    def __init__(self, host):
        super().__init__(
            host, "依赖模板", "按用途保存一组包名和版本范围，可直接用于新环境、离线下载或本地仓库。"
        )
        action(self.heading, "从当前环境生成", "package-variant-closed", self.capture)
        action(self.heading, "新建模板", "plus", lambda: self.draft(""), "primary")
        h = box(gap=14)
        self.v.addLayout(h, 1)
        left = card(h, weight=2)
        left.addWidget(label("我的模板", 14, BLUE, True))
        self.list = QListWidget()
        self.list.currentTextChanged.connect(self.load)
        left.addWidget(self.list, 1)
        controls = box(gap=6)
        action(controls, "导入清单", "folder-open-outline", self.import_text, "flat")
        controls.addStretch()
        action(controls, "删除", "trash-can-outline", self.remove, "flat")
        left.addLayout(controls)
        right = card(h, weight=5)
        bar = box(gap=10)
        bar.addWidget(tile("bookmark-outline", 3, 38))
        self.name = QLineEdit()
        self.name.setPlaceholderText("模板名称")
        bar.addWidget(self.name, 1)
        action(bar, "保存模板", "content-save-outline", self.save, "soft")
        right.addLayout(bar)
        self.editor = QPlainTextEdit()
        self.editor.setStyleSheet("background:#f5f8fd;color:#263c5c;border:1px solid #dae3f0;")
        self.editor.setPlaceholderText("每行一个包，可指定版本范围")
        right.addWidget(self.editor, 1)
        self.note = label("", 12, MUTED)
        self.editor.textChanged.connect(self.changed)
        right.addWidget(self.note)
        bar = box(gap=7)
        bar.addStretch()
        links(self, bar, True)
        self.v.addLayout(bar)
        self.items = host.prefs.templates
        self.reload()

    def reload(self, name=""):
        self.list.clear()
        self.list.addItems(list(self.items))
        if self.items:
            self.list.setCurrentRow(list(self.items).index(name) if name in self.items else 0)
        else:
            self.draft("")

    def draft(self, text):
        self.list.setCurrentRow(-1)
        self.name.clear()
        self.editor.setPlainText(text)
        self.name.setFocus()

    def changed(self):
        self.note.setText(
            f"{len(self.specs_text().splitlines())} 行   ·   修改名称后保存可创建副本，切换模板前请保存。"
        )

    def load(self, name):
        self.name.setText(name)
        self.editor.setPlainText(self.host.prefs.templates.get(name, ""))

    def specs_text(self):
        return self.editor.toPlainText().strip()

    def capture(self):
        self.draft(
            "\n".join(
                f"{k}=={p['version']}"
                for k, p in self.host.packages.items()
                if not p["source"] and k != "pip"
            )
        )

    def import_text(self):
        f, _ = QFileDialog.getOpenFileName(self, "导入模板", "", "清单 (*.txt)")
        if f:
            try:
                self.draft(Path(f).read_text(encoding="utf-8-sig"))
            except Exception as exc:
                QMessageBox.warning(self, "读取失败", str(exc))

    def save(self):
        name = self.name.text().strip()
        try:
            if not name:
                raise ValueError("请输入模板名称。")
            text = "\n".join(offline.requirements(self.specs_text()))
            if name in self.items and self.list.currentRow() != list(self.items).index(name):
                if (
                    QMessageBox.question(
                        self,
                        "保存模板",
                        f"覆盖「{name}」？",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    return
            self.items[name] = text
            self.host.prefs.save("templates", "all", self.items)
            self.reload(name)
            self.note.setText("已保存 · " + name)
        except Exception as exc:
            QMessageBox.warning(self, "无法保存", str(exc))

    def remove(self):
        item = self.list.currentItem()
        if (
            item
            and QMessageBox.question(
                self,
                "删除模板",
                "删除「" + item.text() + "」？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            del self.items[item.text()]
            self.host.prefs.save("templates", "all", self.items)
            self.reload()
