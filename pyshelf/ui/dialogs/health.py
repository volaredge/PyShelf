"""Display the project results separately from the environment-wide pip diagnosis."""

from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QPlainTextEdit, QTabWidget, QWidget

from pyshelf.services.health import repair_text
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, box, label
from pyshelf.ui.widgets import action, put, table


class HealthDialog(QDialog):
    def __init__(self, page, row, result, repair=False):
        super().__init__(page)
        self.host = page.host
        self.row = row
        self.text = repair_text(result)
        self.setWindowTitle("项目健康检查 · " + row["name"])
        self.resize(846, 555)
        self.setStyleSheet(
            "QDialog{background:white;} QTabWidget::pane{border:1px solid #dce6f5;} QTabBar::tab{padding:10px 16px;background:#f4f7fc;} QTabBar::tab:selected{background:#e8f0ff;color:#254ed4;}"
        )
        body = box(self, True, 20, 10)
        bar = box(gap=8)
        bar.addWidget(label("项目健康检查", 18, INK, True))
        bar.addStretch()
        bar.addWidget(label(f"Python {result['python']}   ·   pip {result['pip']}", 13, MUTED))
        body.addLayout(bar)
        sub = label(
            row["name"]
            + "   ·   "
            + (Path(row["manifest"]).name or "按源码推测")
            + "   ·   "
            + row["exe"],
            12,
            MUTED,
        )
        sub.setWordWrap(True)
        sub.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(sub)
        rows = result["rows"]
        statuses = [r["status"] for r in rows]
        counts = "      ".join(
            f"{name} {statuses.count(name)}" for name in ("满足", "缺失", "版本不符", "需确认")
        )
        body.addWidget(label(f"共 {len(rows)} 项      " + counts, 14, BLUE, True))
        self.tabs = tabs = QTabWidget()
        body.addWidget(tabs, 1)
        view = QWidget()
        layout = box(view, True, 8, 6)
        self.t = t = table(
            ["依赖", "版本要求", "已安装", "检查结果", "声明来源"], [0, 180, 100, 100, 180]
        )
        t.setWordWrap(False)
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            put(t, i, 0, r["name"])
            put(t, i, 1, r["spec"], BLUE)
            put(t, i, 2, r["version"], MUTED)
            put(t, i, 3, r["status"], GREEN if r["status"] == "满足" else ORANGE)
            put(t, i, 4, r["source"], MUTED)
        layout.addWidget(t, 1)
        details = result["notes"]
        if details or not rows:
            hint = label(details[0] if details else "没有适用于当前环境的依赖声明。", 12, ORANGE)
            hint.setWordWrap(True)
            layout.addWidget(hint)
        tabs.addTab(view, "项目依赖")
        for title, text in [
            (
                "pip check · " + ("通过" if result["ok"] else "请检查"),
                "检查范围为整个解释器环境，其他项目也可能影响结果。\n\n" + result["pip_log"],
            ),
            (
                f"检查提示 · {len(details)}",
                "\n".join(details or ["无额外提示。"])
                + f"\n\n按环境标记跳过 {result['skipped']} 条声明。",
            ),
            (
                f"修复清单 · {len(result['fixes'])}",
                self.text or "没有可直接列入修复清单的条目。请查看检查提示和需确认项。",
            ),
        ]:
            field = QPlainTextEdit(readOnly=True)
            field.setStyleSheet("background:#f6f8fc;color:#213452;border:none;")
            field.setPlainText(text)
            tabs.addTab(field, title)
        if repair:
            tabs.setCurrentIndex(3)
        note = label(
            "清单仅列出项目缺失或版本不符的依赖。需确认项请单独处理。生成清单不会安装或改动环境。",
            12,
            MUTED,
        )
        note.setWordWrap(True)
        body.addWidget(note)
        bar = box(gap=8)
        action(bar, "关闭", None, self.reject)
        bar.addStretch()
        self.edit = action(bar, "送到编辑器", "file-edit-outline", self.forward, "soft")
        self.edit.setEnabled(bool(self.text) and self.host.enabled("editor"))
        self.save_button = action(bar, "生成修复清单", "content-save-outline", self.save, "primary")
        self.save_button.setEnabled(bool(self.text))
        body.addLayout(bar)

    def forward(self):
        if self.text and self.host.permit("editor") and self.host.editor.replace(self.text):
            self.accept()
            self.host.navigate(11)

    def save(self):
        if not self.text:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "保存修复清单",
            str(Path(self.row["root"]) / "requirements-repair.txt"),
            "依赖清单 (*.txt)",
        )
        if not filename:
            return
        dest = Path(filename)
        if dest.suffix.lower() != ".txt" or (
            self.row["manifest"] and dest.resolve() == Path(self.row["manifest"]).resolve()
        ):
            QMessageBox.warning(self, "请选择其他文件", "请另存为新的 .txt 文件，保留原始清单。")
            return
        writer = QSaveFile(str(dest))
        data = self.text.encode("utf8")
        if (
            not writer.open(QIODevice.WriteOnly)
            or writer.write(data) != len(data)
            or not writer.commit()
        ):
            QMessageBox.warning(self, "保存失败", writer.errorString())
            return
        self.host.tell("已导出修复清单 · " + str(dest))
        self.tabs.setCurrentIndex(3)
        self.save_button.setText("已保存 · 另存为")
