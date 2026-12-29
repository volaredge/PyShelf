"""Project registration, explicit binding and directory scan review."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QLineEdit

from pyshelf.services import workbench
from pyshelf.services.policy import identity
from pyshelf.ui.style import BLUE, INK, MUTED, ORANGE, box, label
from pyshelf.ui.widgets import action, put, table


class ProjectDialog(QDialog):
    def __init__(self, page, row, editing):
        super().__init__(page)
        self.row = row.copy()
        self.page = page
        self.old_key = identity(row["root"]) if editing else ""
        title = "项目设置" if editing else "添加项目"
        self.setWindowTitle("PyShelf  ·  " + title)
        self.resize(680, 480)
        self.setStyleSheet("QDialog{background:white;}")
        layout = box(self, True, 22, 12)
        layout.addWidget(label(title, 18, INK, True))
        form = QFormLayout()
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(14)
        layout.addLayout(form)
        self.fields = {}
        for name, key, hint in [
            ("项目目录", "root", "项目根目录"),
            ("项目名称", "name", "便于查找的名称"),
            ("解释器", "exe", "可稍后绑定，或点击「当前环境」"),
            ("依赖清单", "manifest", "可选，支持 requirements.txt、.in 或 pyproject.toml"),
            ("离线仓库", "repo", "可选，仅在该项目内使用"),
            ("标签", "tags", "例如 财务、自动化、开发"),
            ("说明", "note", "项目用途或维护备注"),
        ]:
            bar = box(gap=6)
            if key == "exe":
                field = QComboBox()
                field.setEditable(True)
                field.setMinimumContentsLength(18)
                field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                field.addItem("")
                env = page.host.env
                for i in range(env.count()):
                    field.addItem(env.itemData(i))
                if row[key] and field.findText(row[key]) < 0:
                    field.addItem(row[key])
                field.setCurrentText(row[key])
                control = field.lineEdit()
            else:
                field = control = QLineEdit(row[key])
            self.fields[key] = control
            control.setClearButtonEnabled(True)
            control.setPlaceholderText(hint)
            bar.addWidget(field, 1)
            if key in ("exe", "manifest", "root", "repo"):
                if key == "exe":
                    action(bar, "当前环境", None, self.use_current, "soft").setEnabled(
                        bool(env.currentData())
                    )
                action(bar, "浏览", "folder-open-outline", lambda k=key: self.choose(k))
            form.addRow(name, bar)
        foot = box(gap=10)
        self.fav = QCheckBox("收藏项目")
        self.fav.setChecked(row["favorite"])
        foot.addWidget(self.fav)
        foot.addStretch()
        action(foot, "重新识别环境和清单", "refresh", self.autofill, "flat")
        layout.addLayout(foot)
        self.tip = label("保存仅登记路径。首次切换到项目解释器前，请确认该环境可信。", 12, MUTED)
        self.tip.setWordWrap(True)
        layout.addWidget(self.tip)
        layout.addStretch()
        bar = box(gap=8)
        bar.addStretch()
        action(bar, "取消", None, self.reject)
        action(bar, "保存项目", "check", self.save, "primary").setDefault(True)
        layout.addLayout(bar)

    def use_current(self):
        self.fields["exe"].setText(self.page.host.env.currentData() or "")

    def choose(self, key):
        base = self.fields["root"].text()
        if key == "exe":
            path, _ = QFileDialog.getOpenFileName(
                self, "选择可信的 Python 解释器", base, "Python (python.exe python3.exe)"
            )
        elif key == "manifest":
            path, _ = QFileDialog.getOpenFileName(
                self, "选择依赖清单", base, "依赖清单 (*.txt *.in pyproject.toml)"
            )
        else:
            path = QFileDialog.getExistingDirectory(self, "选择目录", base)
        if path:
            self.fields[key].setText(str(Path(path)))
            if key == "root":
                self.autofill()

    def issue(self, text):
        self.tip.setStyleSheet("color:" + ORANGE)
        self.tip.setText(text)

    def autofill(self):
        try:
            root = self.fields["root"].text().strip()
            if not Path(root).is_absolute():
                raise ValueError("请先选择项目目录。")
            found = workbench.detect(root)
            for key in ("exe", "manifest"):
                self.fields[key].setText(found[key])
            self.tip.setStyleSheet("color:" + BLUE)
            self.tip.setText("已更新环境和清单候选，未找到的项目留空。请核对后保存。")
        except (OSError, ValueError, RuntimeError) as exc:
            self.issue(str(exc))

    def save(self):
        values = {k: w.text().strip() for k, w in self.fields.items()}
        try:
            if not values["name"]:
                raise ValueError("请输入项目名称。")
            for key, title in [
                ("root", "项目目录"),
                ("exe", "解释器"),
                ("manifest", "依赖清单"),
                ("repo", "离线仓库"),
            ]:
                value = values[key]
                if not value and key != "root":
                    continue
                p = Path(value)
                if not p.is_absolute() or not (
                    p.is_dir() if key in ("root", "repo") else p.is_file()
                ):
                    raise ValueError(title + "路径无效，请重新选择或清空可选项。")
                if key == "exe" and p.name.lower() not in ("python.exe", "python3.exe"):
                    raise ValueError("请选择 python.exe 或 python3.exe。")
                if (
                    key == "manifest"
                    and p.suffix.lower() not in (".txt", ".in")
                    and p.name.lower() != "pyproject.toml"
                ):
                    raise ValueError("请选择 .txt、.in 或 pyproject.toml 文件。")
                values[key] = str(p.resolve() if key == "root" else p)
            key = identity(values["root"])
            if key != self.old_key and key in self.page.items:
                raise ValueError("该目录已登记，请直接编辑已有项目。")
        except (OSError, ValueError, RuntimeError) as exc:
            self.issue(str(exc))
            return
        self.row.update(values, favorite=self.fav.isChecked())
        self.accept()


class Review(QDialog):
    def __init__(self, page, rows, skipped, limited):
        super().__init__(page)
        self.rows = rows
        self.setWindowTitle("选择要登记的项目")
        self.resize(760, 460)
        self.setStyleSheet("QDialog{background:white;}")
        layout = box(self, True, 18, 10)
        layout.addWidget(label(f"发现 {len(rows)} 个新项目", 17, INK, True))
        note = f"只登记勾选项，不运行项目或解释器。已跳过 {skipped} 个不可读目录。"
        if limited:
            note += " 已达扫描上限，请缩小范围继续。"
        layout.addWidget(label(note, 12, MUTED))
        self.t = t = table(["项目名称", "项目目录", "环境", "依赖清单"], [156, 0, 82, 148])
        t.setRowCount(len(rows))
        for i, row in enumerate(rows):
            c = put(t, i, 0, row["name"])
            c.setFlags(c.flags() | Qt.ItemIsUserCheckable)
            c.setCheckState(Qt.Checked)
            put(t, i, 1, row["root"], MUTED)
            put(t, i, 2, "已识别" if row["exe"] else "未绑定")
            put(t, i, 3, Path(row["manifest"]).name or "—")
        layout.addWidget(t, 1)
        bar = box(gap=8)
        action(bar, "全选", None, lambda: self.select(Qt.Checked), "flat")
        action(bar, "全不选", None, lambda: self.select(Qt.Unchecked), "flat")
        bar.addStretch()
        action(bar, "取消", None, self.reject)
        action(bar, "添加所选", "plus", self.accept, "primary")
        layout.addLayout(bar)

    def select(self, state):
        for i in range(len(self.rows)):
            self.t.item(i, 0).setCheckState(state)

    def chosen(self):
        return [r for i, r in enumerate(self.rows) if self.t.item(i, 0).checkState() == Qt.Checked]
