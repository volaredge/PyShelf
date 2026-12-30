"""Offline download and import dialogs."""

import tempfile
from pathlib import Path
from zipfile import BadZipFile

from packaging.version import Version
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
)

from pyshelf.data import workspace
from pyshelf.services import bundles, core, offline
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, box, button, icon, label, tile


class TransferTask(QThread):
    message = Signal(str)

    def __init__(self, parent, kind, payload):
        super().__init__(parent)
        self.kind = kind
        self.payload = payload
        self.result = None
        self.error = ""
        self.exe = parent.exe
        self.data = parent.host.data
        self.extracted = parent.extracted

    def run(self):
        log = self.message.emit
        stop = self.isInterruptionRequested
        try:
            if self.kind == "download":
                folder, text, destination, zipped = self.payload
                self.result = bundles.download(
                    self.exe, self.data, folder, text, log, stop, destination, zipped
                )
            elif self.kind == "pack":
                output, plan = bundles.pack(self.payload, log, stop)
                self.result = str(output), plan
            elif self.kind == "rebuild":
                folder, text = self.payload
                self.result = offline.rebuild_bundle(self.exe, self.data, folder, text, log, stop)
            elif self.kind == "inspect":
                folder = self.payload
                if self.extracted:
                    folder = self.extracted.name
                    bundles.unpack(self.payload, folder, self.data, log, stop)
                self.result = offline.inspect_bundle(self.exe, self.data, folder, log, stop)
            else:
                folder, plan = self.payload
                offline.local_pip(self.exe, Path(folder), plan, log, stop, install=True)
                self.result = self.payload
        except BadZipFile:
            self.error = "ZIP 文件损坏或格式不正确，请重新复制或打包。"
        except InterruptedError:
            self.error = (
                "操作已取消。未完成的下载目录不能用于导入。"
                if self.kind == "download"
                else "已取消校验。"
            )
        except Exception as exc:
            self.error = offline.sanitize(str(exc)) or "操作失败，请检查文件与环境。"


class Transfer(QDialog):
    def __init__(self, host, importing, target_doc=None, specs=""):
        super().__init__(host)
        self.host = host
        self.exe = host.env.currentData()
        self.importing = importing
        self.extracted = None
        self.finished.connect(self.cleanup)
        self.job = None
        self.ready = None
        self.modified = False
        self.result_text = ""
        self.folder = ""
        self.key = "importDir" if importing else "downloadDir"
        title = "离线导入" if importing else "离线下载"
        self.setWindowTitle("PyShelf  ·  " + title)
        self.resize(726, 565 if importing else 700)
        self.setMinimumWidth(665 if importing else 610)
        self.setStyleSheet("QDialog{background:white;}")
        v = box(self, True, (22, 19, 22, 18), 10)
        h = box(gap=12)
        h.addWidget(tile("folder-upload-outline" if importing else "download-outline", 0, 44))
        titles = box(vertical=True, gap=3)
        titles.addWidget(label(title, 18, INK, True))
        titles.addWidget(
            label(
                "仅从本地安装  ·  导入前校验文件和依赖"
                if importing
                else "包含关联依赖  ·  仅下载可直接安装的 wheel 文件",
                12,
                MUTED,
            )
        )
        h.addLayout(titles, 1)
        self.pack_btn = button(
            "打包已有目录",
            "folder-zip-outline",
            "soft",
            "选择含 PyShelf.json 的目录，在同级生成 ZIP",
        )
        self.pack_btn.clicked.connect(self.pack_existing)
        self.pack_btn.setVisible(host.enabled("import" if self.importing else "download"))
        h.addWidget(self.pack_btn)
        v.addLayout(h)
        env = QFrame()
        env.setStyleSheet("QFrame{background:#f1f5ff; border-radius:8px;}")
        info = box(env, True, 11, 4)
        info.addWidget(
            label(
                ("导入到  " if importing else "下载工具  ")
                + offline.describe(offline.target(host.data)),
                13,
                BLUE,
                True,
            )
        )
        path = label(self.exe, 12, MUTED)
        path.setWordWrap(True)
        path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        path.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        info.addWidget(path)
        v.addWidget(env)
        self.inputs = [self.pack_btn]
        if not importing:
            target_row = box(gap=8)
            target_row.addWidget(label("目标环境", 13, INK, True))
            self.targets = QComboBox()
            arrow = QLabel(self.targets)
            arrow.setPixmap(icon("chevron-down").pixmap(17, 17))
            arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
            arrow.setFixedSize(19, 19)
            box(self.targets, pad=(0, 0, 7, 0)).addWidget(arrow, 0, Qt.AlignRight | Qt.AlignVCenter)
            self.targets.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.targets.addItem("与当前环境相同  ·  完整下载", None)
            for minor in (12, 11, 10, 13, 14, 9, 8):
                for arch, machine, bits in [
                    ("x64", "AMD64", 64),
                    ("x86", "x86", 32),
                    ("ARM64", "ARM64", 64),
                ]:
                    ver = f"3.{minor}"
                    t = dict(
                        sys_platform="win32",
                        implementation_name="cpython",
                        platform_machine=machine,
                        bits=bits,
                        python_version=ver,
                    )
                    self.targets.addItem(
                        f"CPython {ver}  ·  Windows {arch}",
                        dict(target=t, python=ver + ".0", packages={}),
                    )
            target_row.addWidget(self.targets, 1)
            pick = button("载入内网快照", "file-document-outline")
            pick.setVisible(host.enabled("snapshots"))
            pick.clicked.connect(self.pick_snapshot)
            target_row.addWidget(pick)
            self.inputs.extend([self.targets, pick])
            v.addLayout(target_row)
            if target_doc:
                self.set_snapshot(target_doc)
            h = box(gap=6)
            h.addWidget(label("要下载的包", 14, INK, True))
            h.addStretch()
            if host.current:
                p = host.packages[host.current]
                spec = p["name"] + "==" + p["version"]
                add = button("添加选中包", "plus", "flat", spec)
                add.clicked.connect(lambda: self.specs.appendPlainText(spec))
                h.addWidget(add)
                self.inputs.append(add)
            read = button("读取清单", "file-document-outline", "flat", "读取 requirements.txt")
            read.clicked.connect(self.load_file)
            h.addWidget(read)
            self.inputs.append(read)
            v.addLayout(h)
            self.specs = QPlainTextEdit()
            self.specs.setStyleSheet("background:#fbfcff; color:#213452; border:1px solid #cdd9eb;")
            self.specs.setPlaceholderText(
                "每行一个包，可指定版本。例如\nrequests==2.32.3\nopenpyxl"
            )
            self.specs.setFixedHeight(81)
            self.specs.setPlainText(specs)
            self.inputs.append(self.specs)
            v.addWidget(self.specs)
        location_bar = box(gap=8)
        location_bar.addWidget(
            label("离线包目录或 ZIP" if importing else "保存位置", 14, INK, True)
        )
        location_bar.addStretch()
        if not importing:
            self.zipped = QCheckBox("同时生成 ZIP")
            self.zipped.setChecked(host.settings.value("zipOnDownload", False, type=bool))
            self.zipped.setToolTip("保留原始目录，同时在同级生成便于传输的压缩包")
            self.zipped.toggled.connect(
                lambda value: host.settings.setValue("zipOnDownload", value)
            )
            location_bar.addWidget(self.zipped)
            self.inputs.append(self.zipped)
        v.addLayout(location_bar)
        h = box(gap=8)
        self.path = QLineEdit(host.settings.value(self.key, ""))
        self.path.setPlaceholderText(
            "含 PyShelf.json 的目录或 ZIP" if importing else "选择保存离线包的目录"
        )
        self.path.setClearButtonEnabled(True)
        self.path.textChanged.connect(self.invalidate)
        choose = button("选择目录", "folder-open-outline")
        choose.clicked.connect(self.choose)
        self.inputs += [choose, self.path]
        h.addWidget(self.path, 1)
        h.addWidget(choose)
        if importing:
            self.pick_zip = button("选择 ZIP", "folder-zip-outline", "soft")
            self.pick_zip.clicked.connect(self.choose_zip)
            h.addWidget(self.pick_zip)
            self.inputs.append(self.pick_zip)
            self.rebuild = button(
                "补建清单",
                "file-document-outline",
                "soft",
                "校验可信目录内的全部 wheel，生成缺失的 PyShelf.json",
            )
            self.rebuild.clicked.connect(self.recover)
            self.inputs.append(self.rebuild)
            h.addWidget(self.rebuild)
        v.addLayout(h)
        tip = label(
            "仅导入可信的目录或 ZIP。缺少清单时请先选目录补建。ZIP 临时解包，校验后需确认才会安装。"
            if importing
            else "手动指定目标按该主次版本的 .0 解析。载入内网快照可匹配补丁版本，跳过已满足的依赖。",
            12,
            MUTED,
        )
        tip.setWordWrap(True)
        v.addWidget(tip)
        self.state = label("等待校验" if importing else "准备下载", 13, INK, True)
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMinimumHeight(108)
        self.log.setMaximumBlockCount(3500)
        self.log.setPlaceholderText(
            "校验后显示本次导入的包名和版本" if importing else "下载进度和保存路径将在这里显示"
        )
        self.log.setStyleSheet("background:#f6f8fc; color:#354865; border:1px solid #e2e8f3;")
        v.addWidget(self.log, 1)
        h = box(gap=9)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFixedSize(90, 7)
        self.busy.setTextVisible(False)
        self.busy.hide()
        h.addWidget(self.busy)
        self.open = button("打开离线包目录", "folder-outline", "flat")
        self.open.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.open_folder))
        )
        self.open.hide()
        h.addWidget(self.open)
        h.addStretch()
        if not importing:
            self.enqueue = button("后台下载", "playlist-plus", "soft")
            self.enqueue.clicked.connect(self.background_download)
            self.inputs.append(self.enqueue)
            h.addWidget(self.enqueue)
        self.close_btn = button("关闭")
        self.close_btn.clicked.connect(self.reject)
        h.addWidget(self.close_btn)
        self.base = "校验并预览" if importing else "开始下载"
        self.action = button(
            self.base, "check-circle-outline" if importing else "download-outline", "primary"
        )
        self.action.setDefault(True)
        self.pack_btn.setAutoDefault(False)
        self.action.clicked.connect(self.begin)
        h.addWidget(self.action)
        v.addLayout(h)

    def set_snapshot(self, doc):
        self.targets.addItem(
            "增量  ·  " + offline.describe(doc["target"]) + f"  ·  {len(doc['packages'])} 个包", doc
        )
        self.targets.setCurrentIndex(self.targets.count() - 1)

    def pick_snapshot(self):
        if not self.host.permit("snapshots"):
            return
        path, _ = QFileDialog.getOpenFileName(self, "载入内网快照", "", "PyShelf 快照 (*.json)")
        if path:
            try:
                self.set_snapshot(workspace.read_snapshot(path))
            except Exception as exc:
                QMessageBox.warning(self, "快照无效", str(exc))

    def cleanup(self, *_):
        if self.extracted:
            self.extracted.cleanup()
            self.extracted = None

    def choose_zip(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 PyShelf 离线包", self.path.text(), "离线包 (*.zip)"
        )
        if path:
            self.path.setText(path)

    def pack_existing(self):
        if (
            self.job
            or self.modified
            or not self.host.enabled("import" if self.importing else "download")
        ):
            return
        folder = QFileDialog.getExistingDirectory(
            self, "选择完整离线包目录，ZIP 将保存在同级", self.path.text()
        )
        if folder:
            self.invalidate()
            self.start_job("pack", folder)

    def invalidate(self):
        self.cleanup()
        self.ready = None
        self.state.setStyleSheet("font-weight:600;color:" + INK)
        self.action.setText(self.base)
        self.open.hide()
        self.state.setText("等待校验" if self.importing else "准备下载")
        self.log.clear()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "选择目录", self.path.text())
        if path:
            self.path.setText(str(Path(path)))

    def load_file(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "读取依赖清单", "", "文本文件 (*.txt);;所有文件 (*)"
        )
        if filename:
            try:
                self.specs.setPlainText(Path(filename).read_text(encoding="utf-8-sig"))
            except Exception as exc:
                QMessageBox.warning(self, "读取失败", str(exc))

    def record(self, txt):
        self.log.appendPlainText(txt)
        self.host.log(txt)
        if self.job:
            self.entry.log(txt)

    def background_download(self):
        if not self.host.permit("download"):
            return
        parent = self.path.text().strip().strip('"')
        try:
            if not parent or not Path(parent).is_absolute():
                raise ValueError("请选择完整保存目录。")
            specs = "\n".join(offline.requirements(self.specs.toPlainText()))
        except ValueError as exc:
            self.state.setText(str(exc))
            return
        host = self.host
        data = host.data.copy()
        destination = self.targets.currentData()
        zipped = self.zipped.isChecked()
        exe = self.exe

        def ready(answer, entry):
            entry.folder = str(Path(answer[0]).parent) if zipped else answer[0]
            entry.log(answer[0])
            return f"已下载 {len(answer[1]['files'])} 个包" + ("，已生成 ZIP" if zipped else "")

        host.tasks.submit(
            "离线下载 · " + specs.splitlines()[0],
            lambda log, stop: bundles.download(
                exe, data, parent, specs, log, stop, destination, zipped
            ),
            ready,
            requires=("download",),
        )
        host.settings.setValue("downloadDir", parent)
        host.prefs.values["downloadDir"] = parent
        self.accept()

    def recover(self):
        if self.job or self.modified or not self.importing:
            return
        location = self.path.text().strip().strip('"')
        if not Path(location).is_absolute() or not Path(location).is_dir():
            self.state.setText("请先选择直接包含 wheel 文件的目录。")
            return
        if (Path(location) / offline.MANIFEST).exists():
            self.state.setText("目录中已有 PyShelf.json，请直接校验并预览。")
            return
        msg = QMessageBox(self)
        msg.setWindowTitle("补建离线清单")
        msg.setText("确认目录中所有 wheel 来源可信，且都是本次需要的文件。")
        msg.setInformativeText(
            "将按当前解释器离线校验全部文件，成功后写入 PyShelf.json。建议读取原始依赖清单以检查遗漏的包和可选依赖。仅按现有文件生成时，无法识别完全缺失的主包。"
        )
        original = msg.addButton("读取原清单", QMessageBox.AcceptRole)
        existing = msg.addButton("仅按现有文件", QMessageBox.ActionRole)
        msg.setDefaultButton(msg.addButton("取消", QMessageBox.RejectRole))
        msg.exec()
        text = None
        if msg.clickedButton() == original:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择下载时的依赖清单", location, "依赖清单 (*.txt);;所有文件 (*)"
            )
            if not path:
                return
            try:
                text = Path(path).read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                self.state.setText("无法读取依赖清单：" + str(exc))
                return
        elif msg.clickedButton() != existing:
            return
        self.invalidate()
        self.start_job("rebuild", (location, text))

    def begin(self):
        if not self.importing and not self.host.permit("download"):
            return
        if self.job:
            return
        if self.modified:
            self.accept()
            return
        location = self.path.text().strip().strip('"')
        if not location or not Path(location).is_absolute():
            self.state.setText("请选择或填写完整目录路径。")
            return
        if self.ready:
            if not self.host.guard(self, self.ready[1]["files"]):
                return
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Question)
            msg.setWindowTitle("确认离线导入")
            msg.setTextFormat(Qt.PlainText)
            msg.setText(self.summary)
            warning = (
                "有依赖冲突风险：\n" + "\n".join(self.risks[:3]) + "\n\n" if self.risks else ""
            )
            msg.setInformativeText(
                warning
                + "将按离线包中的版本安装，可能升级或降级已有包并影响其他项目。\n\n目标解释器\n"
                + self.exe
            )
            msg.setDetailedText(self.changes)
            yes = msg.addButton("确认安装", QMessageBox.AcceptRole)
            msg.setDefaultButton(msg.addButton("取消", QMessageBox.RejectRole))
            msg.exec()
            if msg.clickedButton() != yes:
                return
            kind, payload = "install", self.ready
            self.host.capture("离线导入前")
            self.modified = True
        elif self.importing:
            if Path(location).is_file() and Path(location).suffix.lower() == ".zip":
                try:
                    self.extracted = tempfile.TemporaryDirectory(prefix="pyshelf-zip-")
                except OSError as exc:
                    self.state.setText("无法创建临时目录：" + str(exc))
                    return
            kind, payload = "inspect", location
            self.log.clear()
        else:
            kind, payload = (
                "download",
                (
                    location,
                    self.specs.toPlainText(),
                    self.targets.currentData(),
                    self.zipped.isChecked(),
                ),
            )
            self.log.clear()
        self.start_job(kind, payload)

    def start_job(self, kind, payload):
        self.state.setStyleSheet("font-weight:600;color:" + INK)
        self.state.setText(
            dict(
                pack="正在校验目录并生成 ZIP…",
                rebuild="正在校验已有文件并补建清单…",
                download="正在下载并验证离线包…",
                inspect="正在校验清单并模拟安装…",
                install="正在离线安装，请勿关闭窗口…",
            )[kind]
        )
        self.record(self.state.text())
        self.busy.show()
        self.open.hide()
        self.action.setEnabled(False)
        self.close_btn.setText("取消" if not self.modified else "安装中")
        self.close_btn.setEnabled(not self.modified)
        for w in self.inputs:
            w.setEnabled(False)
        self.entry = self.host.tasks.begin(
            {
                "install": "离线安装",
                "inspect": "离线校验",
                "download": "离线下载",
                "pack": "打包 ZIP",
                "rebuild": "补建离线清单",
            }[kind]
        )
        self.job = TransferTask(self, kind, payload)
        self.job.message.connect(self.record)
        self.job.finished.connect(self.task_finished)
        self.job.start()

    def task_finished(self):
        job, self.job = self.job, None
        self.host.tasks.finish(
            self.entry,
            ("已取消" if "取消" in job.error else "失败") if job.error else "完成",
            job.error,
        )
        job.deleteLater()
        self.busy.hide()
        self.close_btn.setEnabled(True)
        self.close_btn.setText("关闭")
        self.action.setEnabled(True)
        for w in self.inputs:
            w.setEnabled(not self.modified)
        which = {
            "download": "离线下载",
            "pack": "打包 ZIP",
            "install": "离线导入",
            "inspect": "导入校验",
            "rebuild": "补建离线清单",
        }[job.kind]
        if job.error:
            self.host.record(
                which,
                "取消" if "取消" in job.error else "失败",
                job.error + "\n" + self.log.toPlainText()[-1300:],
            )
        else:
            self.host.record(
                which,
                "成功",
                ", ".join(x["name"] + "==" + x["version"] for x in job.result[1]["files"])
                + "\n"
                + (self.path.text() if self.extracted else job.result[0]),
            )
        if self.modified:
            self.action.setText("完成并刷新")
            self.close_btn.hide()
        if job.error:
            self.cleanup()
            self.state.setText("操作未完成，请查看下方记录")
            self.record(job.error)
            if self.modified:
                self.result_text = "导入未完成，已重新扫描，请查看操作记录"
            return
        self.open.setText("打开离线包目录")
        if job.kind == "pack":
            self.folder = str(Path(job.result[0]).parent)
            self.entry.folder = self.open_folder = self.folder
            self.open.setText("打开 ZIP 所在目录")
            self.open.show()
            self.state.setText(
                f"ZIP 已生成  ·  {len(job.result[1]['files'])} 个依赖  ·  可直接用于离线导入"
            )
            return
        if not getattr(self, "temporary", False):
            self.host.settings.setValue(self.key, self.path.text().strip().strip('"'))
        self.folder, plan = job.result
        if self.extracted:
            self.folder = str(Path(self.path.text().strip().strip('"')).parent)
        self.entry.folder = self.open_folder = self.folder
        if not self.importing:
            self.host.prefs.values["downloadDir"] = self.path.text()
        rows = plan["files"]
        size = sum(p["size"] for p in rows) / 1048576
        self.open.show()
        if job.kind in ("inspect", "rebuild"):
            lines = []
            changes = 0
            for item in rows:
                key, version = item["name"], item["version"]
                old = self.host.packages.get(key, {}).get("version")
                if not old:
                    tag = "新增"
                elif old == version:
                    tag = "已有"
                else:
                    try:
                        tag = "降级" if Version(old) > Version(version) else "升级"
                    except ValueError:
                        tag = "更换"
                changes += tag != "已有"
                lines.append(
                    f"{tag}    {key}    "
                    + (old + " → " if old and old != version else "")
                    + version
                )
            self.risks = core.conflicts(self.host.data, rows)
            if self.risks:
                lines = ["以下现有包的版本要求可能无法满足", *self.risks, ""] + lines
            self.changes = "\n".join(lines)
            self.summary = f"校验通过  ·  共 {len(rows)} 个包  ·  {changes} 个将新增或变更"
            if job.kind == "rebuild":
                self.summary = "已补建清单  ·  " + self.summary
            if self.risks:
                self.summary += f"  ·  {len(self.risks)} 项冲突风险"
            self.state.setStyleSheet("font-weight:600;color:" + (ORANGE if self.risks else GREEN))
            self.ready = job.result
            self.action.setText("离线安装")
            self.log.clear()
            self.record(self.changes)
            self.log.verticalScrollBar().setValue(0)
            self.state.setText(self.summary)
        else:
            if job.kind == "download":
                amount = f"{size:.2f} MB" if size >= 1 else f"{size * 1024:.1f} KB"
                self.result_text = f"下载完成  ·  {len(rows)} 个包全部校验通过  ·  {amount}"
                if self.zipped.isChecked():
                    self.result_text += "  ·  已生成 ZIP"
                    self.entry.folder = self.open_folder = str(Path(self.folder).parent)
                    self.open.setText("打开 ZIP 所在目录")
                else:
                    self.record("请完整复制以下文件夹：\n" + self.folder)
            else:
                self.result_text = f"离线导入完成  ·  清单共 {len(rows)} 个包"
                self.record("pip 安装完成。关闭窗口后将重新扫描目标环境。")
            self.state.setText(self.result_text)

    def reject(self):
        if self.job:
            if not self.modified:
                self.job.requestInterruption()
                self.state.setText("正在取消…")
            return
        super().reject()

    def closeEvent(self, event):
        if self.job:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
