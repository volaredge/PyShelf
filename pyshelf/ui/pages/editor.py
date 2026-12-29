"""Requirements grid with a synchronized text view and guarded file operations."""

from collections import Counter
from pathlib import Path

from packaging.utils import canonicalize_name
from PySide6.QtCore import QIODevice, QSaveFile, Qt, QTimer
from PySide6.QtGui import QColor, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
)

from pyshelf.services import specs
from pyshelf.ui.pages.projects import send
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, box, label
from pyshelf.ui.widgets import Page, action, card, put, table


class Operator(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        combo = QComboBox(parent)
        combo.addItems((specs.ANY, *specs.OPS))
        combo.activated.connect(lambda *_: self.commitData.emit(combo))
        return combo

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data())

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText())


class Editor(Page):
    def __init__(self, host):
        super().__init__(
            host, "依赖清单", "编辑 requirements.txt，勾选要使用的依赖，取消勾选即可注释。"
        )
        self.path = None
        self.saved = ""
        self.lines = []
        self.rows = []
        self.history = []
        action(self.heading, "新建", "file-plus-outline", lambda: self.replace(""))
        action(self.heading, "打开", "folder-open-outline", self.open_file, "soft")
        action(self.heading, "另存为", None, lambda: self.save(True))
        self.save_button = action(
            self.heading, "保存", "content-save-outline", self.save, "primary"
        )
        for key, fn in [("Ctrl+S", self.save), ("Ctrl+O", self.open_file)]:
            shortcut = QShortcut(key, self, activated=fn)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        body = card(self.v, weight=1, gap=9)
        bar = box(gap=7)
        self.file = label("", 14, INK, True)
        self.file.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar.addWidget(self.file, 1)
        self.count = label("", 13, BLUE, True)
        bar.addWidget(self.count)
        self.view = action(bar, "编辑原文", "code-tags", self.switch, "soft")
        body.addLayout(bar)
        bar = box(gap=7)
        self.search = QLineEdit()
        self.search.setMinimumWidth(100)
        self.search.setPlaceholderText("筛选包名或备注")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        bar.addWidget(self.search, 1)
        self.tools = [self.search]
        for title, glyph, fn in [
            ("导入环境", "package-variant-closed", self.capture),
            ("合并", "file-plus-outline", lambda: self.open_file(True)),
            ("排序", "sort-alphabetical-ascending", lambda: self.batch("sort")),
            ("去重", "filter-outline", lambda: self.batch("dedup")),
            ("固定版本", "lock-outline", lambda: self.batch("pin")),
            ("解除限制", "lock-open-outline", lambda: self.batch("unpin")),
        ]:
            self.tools.append(action(bar, title, glyph, fn, "flat"))
        self.tools[-2].setToolTip("按当前环境固定所有已启用且满足约束的包，跳过缺失和版本不符的包")
        self.tools[-1].setToolTip("移除所有已启用依赖的版本约束，不修改环境版本锁")
        body.addLayout(bar)
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)
        self.t = t = table(
            ["启用  /  包名", "约束", "指定版本", "本地版本", "检查结果", "备注"],
            [0, 85, 150, 116, 108, 160],
        )
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)
        t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        t.setItemDelegateForColumn(1, Operator(t))
        t.itemChanged.connect(self.edited)
        self.stack.addWidget(t)
        self.raw = QPlainTextEdit()
        self.raw.setPlaceholderText("每行一个依赖，支持粘贴完整 requirements.txt")
        self.raw.setStyleSheet("background:#f6f8fc;color:#1d3354;")
        self.timer = QTimer(self, interval=180, singleShot=True)
        self.raw.textChanged.connect(self.timer.start)
        self.timer.timeout.connect(self.raw_summary)
        self.stack.addWidget(self.raw)
        bar = box(gap=7)
        self.input = QLineEdit()
        self.input.setPlaceholderText("输入包名或版本条件，例如 requests>=2.31,<3")
        self.input.returnPressed.connect(self.append)
        bar.addWidget(self.input, 1)
        self.tools.append(self.input)
        self.tools.append(action(bar, "添加", "plus", self.append, "soft"))
        self.tools.append(action(bar, "删除选中", "trash-can-outline", self.remove, "flat"))
        self.undo = action(bar, "撤销", "undo", self.revert, "flat")
        body.addLayout(bar)
        bar = box(gap=7)
        self.note = label("", 12, MUTED)
        self.note.setWordWrap(True)
        bar.addWidget(self.note, 1)
        for title, glyph, op, key, role in [
            ("从仓库获取", "archive-outline", "repository", "repository", "flat"),
            ("预览安装", "plus", "install", "library", ""),
            ("离线下载", "download-outline", "download", "download", "primary"),
        ]:
            host.bind_feature(
                action(bar, title, glyph, lambda op=op: self.forward(op), role),
                key,
                *(("online",) if op == "install" else ()),
            )
        self.v.addLayout(bar)
        self.render()

    def text(self):
        return self.raw.toPlainText() if self.stack.currentIndex() else specs.dump(self.lines)

    def summary(self, rows):
        dirty = self.text() != self.saved
        self.file.setText(("●  " if dirty else "") + (self.path.name if self.path else "新建清单"))
        self.file.setToolTip(str(self.path or "尚未保存"))
        self.undo.setEnabled(
            self.raw.document().isUndoAvailable()
            if self.stack.currentIndex()
            else bool(self.history)
        )
        self.count.setText(
            f"共 {len(rows)} 项    启用 {sum(r.active for r in rows)}    已注释 {sum(not r.active for r in rows)}"
        )

    def raw_summary(self):
        if self.stack.currentIndex():
            self.summary([r for r in specs.parse(self.text()) if isinstance(r, specs.Row)])

    def remember(self):
        self.history = (self.history + [specs.dump(self.lines)])[-30:]

    def revert(self):
        if self.stack.currentIndex():
            self.raw.undo()
        elif self.history:
            self.lines = specs.parse(self.history.pop())
            self.render()

    def switch(self):
        if not self.stack.currentIndex():
            self.raw.setPlainText(self.text())
            self.stack.setCurrentIndex(1)
            self.view.setText("返回表格")
            self.raw.setFocus()
            self.note.setText("保留分组和空行。下载及安装仅支持包名、extras 和版本约束。")
            self.raw_summary()
        else:
            text = self.text()
            if text != specs.dump(self.lines):
                self.remember()
                self.lines = specs.parse(text)
            self.stack.setCurrentIndex(0)
            self.view.setText("编辑原文")
            self.render()
        for widget in self.tools:
            widget.setVisible(not self.stack.currentIndex())

    def refresh(self):
        if not self.stack.currentIndex():
            self.status()

    def render(self):
        self.rows = [x for x in self.lines if isinstance(x, specs.Row)]
        t = self.t
        t.blockSignals(True)
        t.setRowCount(0)
        t.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            first = put(t, i, 0, r.name, INK if r.active else MUTED)
            first.setFlags(first.flags() | Qt.ItemIsUserCheckable)
            first.setCheckState(Qt.Checked if r.active else Qt.Unchecked)
            put(t, i, 1, r.op, BLUE)
            put(t, i, 2, r.version)
            put(t, i, 5, r.note, MUTED)
        t.blockSignals(False)
        self.status()
        self.filter()

    def status(self):
        self.summary(self.rows)
        parsed = [r.requirement() for r in self.rows]
        counts = Counter(
            canonicalize_name(req.name) for r, req in zip(self.rows, parsed) if req and r.active
        )
        invalid = duplicates = 0
        self.t.blockSignals(True)
        for i, (r, req) in enumerate(zip(self.rows, parsed)):
            name = canonicalize_name(req.name) if req else ""
            v = self.host.packages.get(name, {}).get("version", "")
            if not r.active:
                state, color = "已注释", MUTED
            elif not req:
                state, color = "请检查", ORANGE
                invalid += 1
            elif counts[name] > 1:
                state, color = "同名项", ORANGE
                duplicates += 1
            elif not v:
                state, color = "未安装", MUTED
            elif specs.matches(req, v):
                state, color = "满足", GREEN
            else:
                state, color = "版本不符", ORANGE
            for col, value, tint in [(3, v or "—", MUTED), (4, state, color)]:
                put(self.t, i, col, value, tint).setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
        self.t.blockSignals(False)
        self.note.setText(
            f"{invalid} 项格式不支持，请在原文中检查。"
            if invalid
            else f"{duplicates} 行包名重复。去重仅移除相同约束。"
            if duplicates
            else "双击编辑包名、约束、版本或备注。检查结果基于当前环境。"
            if self.rows
            else "打开清单、导入环境，或在上方添加依赖。"
        )

    def filter(self, *_):
        query = self.search.text().lower().strip()
        for i, r in enumerate(self.rows):
            self.t.setRowHidden(i, query not in r.render().lower())

    def edited(self, item):
        i = item.row()
        r = self.rows[i]
        self.remember()
        r.original = None
        r.active = self.t.item(i, 0).checkState() == Qt.Checked
        r.name, r.op, r.version, r.note = [self.t.item(i, k).text().strip() for k in (0, 1, 2, 5)]
        if item.column() == 1 and r.op == specs.ANY:
            r.version = ""
        if item.column() == 2 and r.version and r.op == specs.ANY:
            r.op = "=="
        self.t.blockSignals(True)
        self.t.item(i, 0).setForeground(QColor(INK if r.active else MUTED))
        for col, value in [(0, r.name), (1, r.op), (2, r.version), (5, r.note)]:
            cell = self.t.item(i, col)
            cell.setText(value)
            cell.setToolTip(value)
        self.t.blockSignals(False)
        self.status()

    def append(self):
        text = self.input.text().strip()
        rows = specs.parse(text)
        if len(rows) != 1 or not isinstance(rows[0], specs.Row) or not rows[0].requirement():
            self.note.setText("请填写有效依赖，例如 requests==2.34.2。")
            return
        self.remember()
        self.search.clear()
        self.input.clear()
        if self.lines and self.lines[-1] == "":
            self.lines.insert(-1, rows[0])
        else:
            self.lines.append(rows[0])
        self.render()
        self.t.setCurrentCell(len(self.rows) - 1, 0)
        self.t.scrollToBottom()

    def remove(self):
        chosen = {
            id(self.rows[idx.row()])
            for idx in self.t.selectionModel().selectedRows()
            if not self.t.isRowHidden(idx.row())
        }
        if not chosen:
            self.note.setText("请先选中要删除的行，支持 Ctrl 或 Shift 多选。")
            return
        self.remember()
        self.lines = [line for line in self.lines if id(line) not in chosen]
        self.render()

    def batch(self, mode):
        before = self.text()
        self.remember()
        self.lines = specs.arrange(self.lines, mode, self.host.packages)
        if self.text() == before:
            self.history.pop()
        self.render()
        if self.text() == before:
            self.note.setText("没有可更改的条目。固定版本仅匹配当前环境中满足约束的包。")
        else:
            self.note.setText("已处理整份清单，可点击「撤销」恢复。")

    def commit_cell(self):
        field = self.t.indexWidget(self.t.currentIndex())
        if field is not None:
            self.t.commitData(field)
            self.t.closeEditor(field, QStyledItemDelegate.NoHint)

    def confirm(self):
        self.commit_cell()
        if self.text() == self.saved:
            return True
        choice = QMessageBox.question(
            self.host,
            "清单尚未保存",
            "是否保存对依赖清单的修改？",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        return choice == QMessageBox.Discard or (choice == QMessageBox.Save and self.save())

    def replace(self, text, path=None, *, approved_text=None):
        if self.text() != approved_text and not self.confirm():
            return False
        if self.stack.currentIndex():
            self.switch()
        self.history.clear()
        self.path = path
        self.saved = text if path else ""
        self.input.clear()
        self.search.clear()
        self.lines = specs.parse(text)
        self.render()
        return True

    def open_file(self, merge=False):
        filename, _ = QFileDialog.getOpenFileName(
            self, "合并清单" if merge else "打开清单", "", "依赖清单 (*.txt *.in);;所有文件 (*)"
        )
        if not filename:
            return
        try:
            path = Path(filename)
            text = path.read_text(encoding="utf-8-sig")
            if merge:
                self.remember()
                self.lines = specs.parse(self.text().rstrip("\n") + "\n" + text)
                self.search.clear()
                self.render()
            else:
                self.replace(text, path)
        except (OSError, UnicodeError) as exc:
            QMessageBox.warning(self, "读取失败", str(exc))

    def capture(self):
        text = "\n".join(
            f"{k}=={p['version']}"
            for k, p in sorted(self.host.packages.items())
            if k != "pip" and not p.get("source")
        )
        if text:
            self.replace(text + "\n")
        else:
            self.note.setText("请先选择并扫描有效环境。")

    def save(self, save_as=False):
        self.commit_cell()
        if not self.stack.currentIndex() and any(
            r.active and r.original is None and not r.requirement() for r in self.rows
        ):
            QMessageBox.warning(
                self, "请检查清单", "有修改后的条目格式不正确。请修正后保存，或切换到原文保存草稿。"
            )
            return False
        path = self.path
        if save_as or not path:
            name, _ = QFileDialog.getSaveFileName(
                self.host,
                "保存依赖清单",
                str(path or "requirements.txt"),
                "文本清单 (*.txt);;所有文件 (*)",
            )
            if not name:
                return False
            path = Path(name)
        text = self.text()
        file = QSaveFile(str(path))
        data = text.encode("utf-8")
        if not file.open(QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit():
            QMessageBox.warning(self.host, "保存失败", file.errorString())
            return False
        self.path = path
        self.saved = text
        if self.stack.currentIndex():
            self.raw_summary()
        else:
            self.summary(self.rows)
        self.note.setText("已保存 · " + path.name)
        return True

    def forward(self, op):
        if not self.host.permit("editor"):
            return
        if not self.stack.currentIndex() and any(
            r.active and not r.requirement() for r in self.rows
        ):
            self.note.setText("请先修正标记为「请检查」的条目。")
            return
        send(self, op, self.text())
