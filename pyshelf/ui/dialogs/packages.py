"""Preview and confirm package modifications in the selected interpreter."""

import json
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTemporaryDir
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
)

from pyshelf.services import core, offline
from pyshelf.ui.style import GREEN, INK, MUTED, ORANGE, box, button, label, tile


def confirmation(parent, title, text, info, details, action):
    msg = QMessageBox(parent)
    msg.setWindowTitle(title)
    msg.setTextFormat(Qt.PlainText)
    msg.setIcon(QMessageBox.Warning if "卸载" in action else QMessageBox.Question)
    msg.setText(text)
    msg.setInformativeText(info)
    msg.setDetailedText(details)
    ok = msg.addButton(action, QMessageBox.AcceptRole)
    msg.setDefaultButton(msg.addButton("取消", QMessageBox.RejectRole))
    msg.exec()
    return msg.clickedButton() == ok


def remove_package(host):
    p = host.packages.get(host.current)
    if not p or host.job or p["key"] == "pip" or p.get("inherited"):
        return
    core.canonicalize_name(p["name"], validate=True)
    used = [host.packages[x]["name"] for x in p["used"]]
    warning = (
        ("以下包可能无法正常使用：\n" + ", ".join(used[:8]) + (" 等" if len(used) > 8 else ""))
        if used
        else "未发现直接依赖，但其他项目仍可能使用此包。"
    )
    if p.get("fallback"):
        warning = "移除私有版本后将重新引用公共版本 " + p["fallback"] + "。\n" + warning
    if confirmation(
        host,
        "卸载依赖",
        f"卸载 {p['name']}  {p['version']} ？",
        warning + "\n\n只移除所选包，保留它的依赖。\n目标解释器\n" + host.env.currentData(),
        "安装位置：" + p["path"] + "\n直接使用它的包：\n" + "\n".join(used),
        "确认卸载",
    ):
        host.start("uninstall", p)


class SourceDialog(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.setWindowTitle("PyShelf  ·  选择软件源")
        self.resize(560, 290)
        self.setStyleSheet("QDialog{background:white;}")
        v = box(self, True, 22, 12)
        v.addWidget(label("软件源", 17, INK, True))
        self.sources = QComboBox()
        self.indexes = core.INDEXES | host.prefs.sources
        self.sources.addItems([*self.indexes, core.CUSTOM_INDEX])
        self.address = QLineEdit()
        self.address.setPlaceholderText(
            "HTTP 或 HTTPS，例如 http://nexus:8081/repository/pypi-group/simple/"
        )
        self.address.textChanged.connect(self.update_note)
        self.note = label("", 12, MUTED)
        self.note.setWordWrap(True)
        self.custom = host.index if host.index not in core.INDEXES.values() else ""
        self.sources.setCurrentText(host.source_name())
        self.sources.currentTextChanged.connect(self.change)
        self.change(self.sources.currentText())
        v.addWidget(self.sources)
        v.addWidget(self.address)
        v.addWidget(self.note)
        row = box(gap=8)
        row.addStretch()
        close = button("取消")
        close.clicked.connect(self.reject)
        apply = button("应用", "check", "primary")
        apply.clicked.connect(self.save)
        row.addWidget(close)
        row.addWidget(apply)
        v.addLayout(row)

    def change(self, text):
        fixed = text in self.indexes
        if self.address.isEnabled() and self.address.text():
            self.custom = self.address.text()
        self.address.setEnabled(not fixed)
        self.address.setText(
            self.indexes.get(text, self.custom) or "沿用当前解释器的 pip 配置"
            if fixed
            else self.custom
        )
        self.update_note()

    def update_note(self, *_):
        insecure = self.address.text().strip().lower().startswith("http://")
        self.note.setStyleSheet("color:" + (ORANGE if insecure else MUTED))
        self.note.setText(
            "HTTP 明文传输，包名和安装文件可能被截获或篡改。仅在可信内网使用，切勿在地址中填写凭据。"
            if insecure
            else "支持 HTTP 和 HTTPS，推荐 HTTPS。指定源只对 PyShelf 生效。需要认证或私有证书时请选「pip 默认」。离线导入不使用软件源。"
        )

    def save(self):
        name = self.sources.currentText()
        try:
            if name not in self.indexes and not self.address.text().strip():
                raise ValueError("请输入软件源地址。")
            self.index = core.validate_index(self.indexes.get(name, self.address.text().strip()))
        except ValueError as exc:
            QMessageBox.warning(self, "无效地址", str(exc))
            return
        self.accept()


class Manager(QDialog):
    def __init__(self, host, batch=False, initial=""):
        super().__init__(host)
        self.host, self.batch = host, batch
        self.exe = host.env.currentData()
        self.proc = None
        self.modified = False
        self.result_text = ""
        self.temp = QTemporaryDir()
        self.root = Path(self.temp.path())
        self.plan = []
        self.inputs = []
        title = "批量升级" if batch else "安装依赖"
        self.setWindowTitle("PyShelf  ·  " + title)
        self.resize(700, 660 if batch else 560)
        self.setMinimumWidth(570)
        self.setStyleSheet("QDialog{background:white;}")
        v = box(self, True, (22, 20, 22, 18), 10)
        h = box(gap=12)
        h.addWidget(
            tile("arrow-up-circle-outline" if batch else "package-variant-closed-plus", 0, 44)
        )
        names = box(vertical=True, gap=4)
        names.addWidget(label(title, 18, INK, True))
        env = label(self.exe, 12, MUTED)
        env.setTextInteractionFlags(Qt.TextSelectableByMouse)
        env.setWordWrap(True)
        names.addWidget(env)
        h.addLayout(names, 1)
        v.addLayout(h)
        if batch:
            options = box(gap=8)
            self.search = QLineEdit()
            self.search.setPlaceholderText("筛选可升级的包")
            self.search.setClearButtonEnabled(True)
            self.search.textChanged.connect(self.filter_list)
            options.addWidget(self.search, 1)
            self.inputs.append(self.search)
            for title, state in [("全选可见", True), ("清空选择", False)]:
                b = button(title)
                b.clicked.connect(lambda _, s=state: self.select_all(s))
                self.inputs.append(b)
                options.addWidget(b)
            v.addLayout(options)
            self.list = QListWidget()
            self.list.setStyleSheet(
                "QListWidget{border:1px solid #dfe6f0;border-radius:8px;} QListWidget::item{padding:6px;} QListWidget::item:hover{background:#eff4ff;}"
            )
            self.list.setSelectionMode(QAbstractItemView.NoSelection)
            self.list.setMinimumHeight(140)
            for p in host.packages.values():
                if not host.allowed(p):
                    continue
                w = QListWidgetItem(f"  {p['name']}      {p['version']}   →   {p['latest']}")
                w.setData(Qt.UserRole, p["key"])
                w.setCheckState(Qt.Unchecked)
                self.list.addItem(w)
            self.list.itemChanged.connect(self.reset_plan)
            self.inputs.append(self.list)
            v.addWidget(self.list, 2)
        else:
            heading = box(gap=8)
            heading.addWidget(label("包名与版本", 14, INK, True))
            heading.addStretch()
            read = button("读取清单", "file-document-outline", "flat")
            read.clicked.connect(self.read_file)
            heading.addWidget(read)
            self.inputs.append(read)
            v.addLayout(heading)
            self.edit = QPlainTextEdit()
            self.edit.setPlaceholderText("每行一个包，可指定版本。例如\nrequests==2.32.5\nopenpyxl")
            self.edit.setPlainText(initial)
            self.edit.setStyleSheet("background:#fbfcff;color:#203653;border:1px solid #ccd8e9;")
            self.edit.setFixedHeight(98)
            self.edit.textChanged.connect(self.reset_plan)
            self.inputs.append(self.edit)
            v.addWidget(self.edit)
        hint = label(
            "软件源  ·  "
            + host.source_label()
            + "    根据可用 wheel 预览版本变更和潜在冲突，确认后再安装。",
            12,
            MUTED,
        )
        if host.data.get("shared"):
            hint.setText("当前为私有环境。已满足的公共依赖可直接复用，其他版本将安装在私有环境内。")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.state = label("", 13, INK, True)
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setStyleSheet("background:#f4f7fc;color:#354865;")
        self.output.setPlaceholderText("将列出新增、升级、降级的包及其版本")
        self.output.setMinimumHeight(100)
        v.addWidget(self.output, 1)
        actions = box(gap=9)
        self.bar = QProgressBar()
        self.bar.setFixedSize(100, 6)
        self.bar.setRange(0, 0)
        self.bar.hide()
        actions.addWidget(self.bar)
        actions.addStretch()
        self.back = button("关闭")
        self.back.clicked.connect(self.reject)
        self.next = button("预览变更", "check-circle-outline", "primary")
        self.next.clicked.connect(self.begin)
        actions.addWidget(self.back)
        actions.addWidget(self.next)
        v.addLayout(actions)
        self.reset_plan()

    def read_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择依赖清单", "", "文本文件 (*.txt);;所有文件 (*)"
        )
        if path:
            try:
                self.edit.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
            except Exception as exc:
                QMessageBox.warning(self, "无法读取清单", str(exc))

    def items(self):
        for i in range(self.list.count()):
            yield self.list.item(i)

    def filter_list(self, text):
        for w in self.items():
            w.setHidden(text.casefold() not in w.text().casefold())

    def select_all(self, on):
        self.list.blockSignals(True)
        for w in self.items():
            if not on or not w.isHidden():
                w.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.list.blockSignals(False)
        self.reset_plan()

    def reset_plan(self, *args):
        self.plan = []
        self.output.clear()
        self.next.setText("预览变更")
        self.state.setStyleSheet("font-weight:600;color:" + INK)
        if self.batch:
            total = sum(w.checkState() == Qt.Checked for w in self.items())
            self.state.setText(f"已选 {total} 个包  ·  共 {self.list.count()} 个可升级")
            self.next.setEnabled(total > 0)
        else:
            self.state.setText("安装预览")

    def begin(self):
        if not self.host.permit("online"):
            return
        if self.proc:
            return
        if self.modified:
            self.accept()
            return
        if not self.temp.isValid():
            self.state.setText("无法创建临时目录，请检查可用空间。")
            return
        if not self.plan:
            try:
                if self.batch:
                    specs = [
                        core.upgrade_spec(self.host.packages[w.data(Qt.UserRole)])
                        for w in self.items()
                        if w.checkState() == Qt.Checked
                    ]
                else:
                    specs = offline.requirements(self.edit.toPlainText())
                if not specs:
                    return
                (self.root / "requests.txt").write_text("\n".join(specs) + "\n", encoding="utf-8")
            except Exception as exc:
                self.state.setText(str(exc))
                return
        else:
            if not self.host.guard(self, self.plan):
                return
            risks = ("\n\n存在以下冲突风险：\n" + "\n".join(self.risks[:3])) if self.risks else ""
            if not confirmation(
                self,
                "确认变更",
                f"确认应用 {len(self.plan)} 项变更？",
                self.exe + risks + "\n\n变更会影响共享该环境的项目，建议先导出清单。",
                self.output.toPlainText(),
                "确认安装",
            ):
                return
            self.host.capture("批量升级前" if self.batch else "安装前")
            self.modified = True
        self.cancelled = False
        self.output.clear()
        self.next.setEnabled(False)
        self.back.setText("安装中" if self.modified else "取消预览")
        self.back.setEnabled(not self.modified)
        self.bar.show()
        for w in self.inputs:
            w.setEnabled(False)
        args = [
            "-X",
            "utf8",
            "-m",
            "pip",
            "--disable-pip-version-check",
            "--no-input",
            "--no-color",
            "--timeout",
            str(self.host.prefs.values["timeout"]),
            "--retries",
            str(self.host.prefs.values["retries"]),
            "install",
            "--only-binary=:all:",
            "-r",
            str(self.root / "requests.txt"),
        ]
        if self.host.locks:
            from pyshelf.services.policy import constraints

            lock_file = self.root / "locks.txt"
            lock_file.write_text(constraints(self.host.locks), encoding="utf-8")
            args += ["-c", str(lock_file)]
        if self.batch:
            args += ["--upgrade"]
        if self.modified:
            args += ["-c", str(self.root / "constraints.txt")]
        else:
            args += ["--dry-run", "--report", str(self.root / "report.json")]
        self.state.setText(
            "正在安装，请勿关闭…" if self.modified else "正在解析依赖，尚未更改环境…"
        )
        self.host.log(self.state.text() + "  " + self.exe)
        self.entry = self.host.tasks.begin("安装依赖" if self.modified else "预览变更")
        proc = self.proc = QProcess(self)
        env = QProcessEnvironment()
        proc_env = core.clean_env(self.host.index)
        if self.host.data.get("venv"):
            proc_env["PIP_USER"] = "0"
        for k, val in proc_env.items():
            env.insert(k, val)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(Path(self.exe).parent))
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.readyReadStandardOutput.connect(self.read_output)
        proc.finished.connect(
            lambda code, state: self.finish(code if state == QProcess.NormalExit else -1)
        )
        proc.errorOccurred.connect(
            lambda e: self.finish(-1) if e == QProcess.FailedToStart else None
        )
        proc.start(self.exe, args)

    def read_output(self):
        if not self.proc:
            return
        data = (
            bytes(self.proc.readAllStandardOutput())
            .decode("utf-8", "replace")
            .replace("\r", "")
            .strip()
        )
        if data:
            self.output.appendPlainText(core.sanitize(data))
            self.host.log(data)
            self.entry.log(data)

    def finish(self, code):
        if not self.proc:
            return
        self.read_output()
        self.host.tasks.finish(
            self.entry, "已取消" if self.cancelled else "失败" if code else "完成"
        )
        self.proc.deleteLater()
        self.proc = None
        self.bar.hide()
        self.next.setEnabled(True)
        self.back.setEnabled(True)
        self.back.setText("关闭")
        for w in self.inputs:
            w.setEnabled(not self.modified)
        if self.modified:
            self.host.record(
                "批量升级" if self.batch else "安装依赖",
                "失败" if code else "成功",
                ", ".join(p["name"] + "==" + p["version"] for p in self.plan)
                + ("\n" + self.output.toPlainText()[-1300:] if code else ""),
            )
            self.result_text = (
                "安装未完成，请查看操作记录" if code else f"已应用安装计划，共 {len(self.plan)} 项"
            )
            self.state.setText(self.result_text)
            self.next.setText("完成并刷新")
            self.back.hide()
            return
        if code or self.cancelled:
            self.host.record(
                "预览变更", "取消" if self.cancelled else "失败", self.output.toPlainText()[-1300:]
            )
            self.state.setText(
                "预览已取消" if self.cancelled else "解析失败，请检查包名、版本和 pip 源"
            )
            return
        try:
            report = json.loads((self.root / "report.json").read_text(encoding="utf-8"))
            rows = [
                dict(
                    name=core.canonicalize_name(x["metadata"]["name"], validate=True),
                    version=str(core.Version(x["metadata"]["version"])),
                )
                for x in report["install"]
            ]
            self.risks = core.conflicts(self.host.data, rows)
            lines = core.describe_changes(self.host.data, rows)
            (self.root / "constraints.txt").write_text(
                "".join(f"{p['name']}=={p['version']}\n" for p in rows), encoding="utf-8"
            )
            self.plan = rows
            self.output.setPlainText(
                "\n".join(
                    lines
                    + (["", "以下现有包的版本要求可能无法满足", *self.risks] if self.risks else [])
                )
            )
            self.state.setStyleSheet("font-weight:600;color:" + (ORANGE if self.risks else GREEN))
            self.state.setText(
                f"共 {len(rows)} 项变更  ·  {len(self.risks)} 项已发现的冲突风险"
                if rows
                else "已满足所选要求，无需安装。"
            )
            if rows:
                self.next.setText("批量升级" if self.batch else "开始安装")
        except Exception as exc:
            self.state.setText("无法读取安装预览，请确认 pip ≥ 22.2")
            self.output.appendPlainText(str(exc))

    def reject(self):
        if self.proc:
            if not self.modified:
                self.cancelled = True
                self.proc.kill()
            return
        super().reject()

    def closeEvent(self, event):
        if self.proc:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
