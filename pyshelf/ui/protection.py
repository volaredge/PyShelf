"""Central guard shared by interactive installers and package removal."""

from packaging.specifiers import SpecifierSet
from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QMessageBox, QPlainTextEdit

from pyshelf.services import core, policy
from pyshelf.ui.style import INK, MUTED, box, label
from pyshelf.ui.widgets import Task, action


class Protection:
    def allowed(self, p):
        return bool(
            not core.offline_only
            and p["latest"]
            and not p["source"]
            and not policy.violation(self.locks, p["key"], p["latest"])
        )

    def edit_rule(self):
        if not self.permit("rules") or self.job or self.background or not self.current:
            return
        p = self.packages[self.current]
        key = p["key"]
        dlg = QDialog(self)
        dlg.setWindowTitle("版本锁定 · " + p["name"])
        dlg.setMinimumWidth(452)
        dlg.setStyleSheet("QDialog{background:white;}")
        v = box(dlg, True, 20, 12)
        v.addWidget(label(p["name"] + "   " + p["version"], 18, INK, True))
        v.addWidget(label("仅约束 PyShelf 对本环境的操作。设置锁定后也会阻止直接卸载。", 12, MUTED))
        choice = QComboBox()
        choice.addItems(["固定当前版本", "限制当前大版本", "忽略指定版本", "自定义版本范围"])
        version = core.Version(p["version"])
        options = [
            "==" + str(version),
            f">={version.major},<{version.major + 1}",
            "!=" + (p["latest"] or str(version)),
            self.locks.get(key, ""),
        ]
        entry = QLineEdit(options[0])
        entry.setPlaceholderText("例如 >=1.2,<2")
        choice.currentIndexChanged.connect(lambda i: entry.setText(options[i]))
        if key in self.locks:
            choice.setCurrentIndex(3)
        v.addWidget(choice)
        v.addWidget(entry)
        bar = box(gap=8)
        unlock = action(bar, "解除锁定", "lock-open-outline", lambda: dlg.done(2), "flat")
        unlock.setEnabled(key in self.locks)
        bar.addStretch()
        action(bar, "取消", None, dlg.reject)
        action(bar, "保存锁定", "lock-outline", dlg.accept, "primary")
        v.addLayout(bar)
        while True:
            result = dlg.exec()
            if not result:
                return
            rules = self.locks.copy()
            if result == 2:
                rules.pop(key, None)
            else:
                try:
                    spec = SpecifierSet(entry.text().strip())
                    if not str(spec) or not spec.contains(version, prereleases=True):
                        raise ValueError
                    rules[key] = str(spec)
                except ValueError:
                    QMessageBox.warning(
                        self, "规则无效", "版本范围必须包含已安装版本，忽略版本请填写其他版本。"
                    )
                    continue
            self.prefs.save("locks", policy.identity(self.env.currentData()), rules)
            self.locks = rules
            self.fill(key)
            self.sync()
            self.tell(key + "  ·  " + (rules.get(key) or "已解除锁定"))
            return

    def paths_for_impact(self):
        if self.data.get("venv"):
            return []
        return list(
            dict.fromkeys(
                [self.env.itemData(i) for i in range(self.env.count())] + self.store.registered()
            )
        )

    def review_impact(self):
        from PySide6.QtWidgets import QInputDialog

        p = self.packages.get(self.current)
        if not p or self.job or self.background:
            return
        value, ok = QInputDialog.getText(
            self,
            "影响分析 · " + p["name"],
            "输入目标版本，留空模拟卸载。只分析，不会更改环境。",
            text=p["latest"],
        )
        if not ok:
            return
        try:
            version = str(core.Version(value.strip())) if value.strip() else None
        except ValueError:
            QMessageBox.warning(self, "版本号无效", "请输入版本号，例如 2.1.0。")
            return
        self.guard(self, [dict(name=p["name"], version=version)], review=True)

    def guard(self, parent, changes, review=False):
        issues = [policy.violation(self.locks, p["name"], p.get("version")) for p in changes]
        if any(issues) and not review:
            QMessageBox.warning(parent, "版本锁定", "\n".join(filter(None, issues)))
            return False
        paths = self.paths_for_impact()
        if not paths and not review:
            return True
        rules = {policy.identity(exe): self.prefs.locks(exe) for exe in paths}
        data = self.data
        dialog = QDialog(parent)
        dialog.setWindowTitle("公共环境变更影响分析")
        dialog.setMinimumWidth(530)
        dialog.setStyleSheet("QDialog{background:white;}")
        v = box(dialog, True, 18, 10)
        text = label("正在检查已登记的共享环境…", 14, INK, True)
        v.addWidget(text)
        details = QPlainTextEdit(readOnly=True)
        details.setMinimumHeight(185)
        details.hide()
        v.addWidget(details)
        hint = label("仅根据标准 venv 中的包声明估算，无法覆盖未登记项目和运行时导入。", 12, MUTED)
        hint.setWordWrap(True)
        v.addWidget(hint)
        bar = box(gap=8)
        bar.addStretch()
        action(bar, "关闭" if review else "取消", None, dialog.reject)
        ok = action(bar, "继续确认", "check", dialog.accept, "primary")
        ok.setEnabled(False)
        ok.setVisible(not review)
        v.addLayout(bar)
        worker = Task(dialog, lambda: policy.inspect_shared(data, changes, paths, rules))

        def finished():
            if worker.error:
                text.setText("分析未完成，已阻止操作。")
                details.setPlainText(worker.error)
            else:
                notes, blocked = worker.answer
                if review:
                    item = changes[0]
                    text.setText(
                        f"{item['name']}  →  {item['version'] or '移除'}    ·    共享环境分析"
                    )
                    info = notes or ["未发现会受到该变更影响的已知共享环境。"]
                    details.setPlainText("\n\n".join(list(filter(None, issues)) + blocked + info))
                    details.show()
                    return
                if not notes and not blocked:
                    dialog.accept()
                    return
                text.setText(
                    "共享环境的版本锁定阻止了本次变更"
                    if blocked
                    else f"涉及 {len(notes)} 个共享环境，请核对变更"
                )
                details.setPlainText("\n\n".join(blocked + notes))
                ok.setEnabled(not blocked)
            details.show()

        worker.finished.connect(finished)
        worker.start()
        result = dialog.exec()
        worker.wait()
        dialog.deleteLater()
        return bool(result)
