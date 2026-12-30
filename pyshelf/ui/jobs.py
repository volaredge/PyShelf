"""Asynchronous scan, pip updates and change verification."""

from pathlib import Path
from threading import Event
from time import monotonic

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QMessageBox

from pyshelf.services import core, updates


class UpdateTask(QThread):
    progress = Signal(int, int)

    def __init__(self, parent, exe, packages, env):
        super().__init__(parent)
        self.exe = exe
        self.packages = {k: {"version": p["version"]} for k, p in packages.items()}
        self.env = env
        self.options = parent.prefs.options()
        self.stop = Event()
        self.output = self.error = ""
        self.code = -1

    def run(self):
        try:
            self.output, self.error = updates.query(
                self.exe, self.packages, self.env, self.stop, self.progress.emit, self.options
            )
            self.code = 0
        except Exception as exc:
            self.error = core.sanitize(str(exc))


class PackageJobsMixin:
    """Manage background checks and serial environment changes from the GUI thread."""

    def scan(self, *args, notice=""):
        if self.job or self.background:
            return
        self.notice = notice
        path = self.env.currentData()
        if path != self.data.get("exe"):
            self.plugins.emit("environment.changed", path)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        self.focus = self.current if path == self.data.get("exe") else ""
        self.locks = self.prefs.locks(path)
        self.data = {}
        self.packages = {}
        self.checked = self.partial = False
        self.mode = 0
        self.stats[0].setChecked(True)
        self.env.setToolTip(path or "")
        if not path:
            self.fill()
            self.sync()
            self.tell("未发现 Python，请点击「选择解释器」指定 python.exe")
            return
        self.start("scan")
        self.fill()

    def check_updates(self):
        if not self.job and self.data:
            self.start("updates")

    def confirm_upgrade(self):
        if not self.permit("library"):
            return
        item = self.packages.get(self.current)
        if not item or self.job or self.background or not self.allowed(item):
            return
        from pyshelf.services.environments import mode

        if self.locks or any(mode(exe) for exe in self.paths_for_impact()):
            self.manage(initial=core.upgrade_spec(item))
            return
        try:
            spec = core.upgrade_spec(item)
        except ValueError as exc:
            QMessageBox.warning(self, "无法升级", str(exc))
            return
        msg = QMessageBox(self)
        msg.setWindowTitle("确认升级")
        msg.setIcon(QMessageBox.Question)
        msg.setTextFormat(Qt.PlainText)
        msg.setText(f"升级 {item['name']}  {item['version']}  →  {item['latest']} ？")
        risks = core.conflicts(self.data, [dict(name=item["name"], version=item["latest"])])
        warning = ("可能产生以下冲突：\n" + "\n".join(risks[:3]) + "\n\n") if risks else ""
        msg.setInformativeText(
            warning
            + f"目标解释器\n{self.env.currentData()}\n\npip 可能同时更改关联依赖，影响使用该环境的其他项目。建议先导出清单。"
        )
        msg.setDetailedText(
            "python -m pip install --upgrade "
            + spec
            + "\n直接使用此包的已安装包数："
            + str(len(item["used"]))
        )
        ok = msg.addButton("确认升级", QMessageBox.AcceptRole)
        cancel = msg.addButton("取消", QMessageBox.RejectRole)
        msg.setDefaultButton(cancel)
        msg.exec()
        if msg.clickedButton() == ok:
            self.start("upgrade", item)

    def start(self, kind, item=None):
        if kind in ("upgrade", "updates") and not self.permit("online"):
            return
        if kind != "scan" and not self.permit("library"):
            return
        if self.job or self.background:
            return
        path = self.env.currentData()
        if kind in ("upgrade", "uninstall"):
            if not self.guard(
                self,
                [dict(name=item["name"], version=item["latest"] if kind == "upgrade" else None)],
            ):
                return
            self.capture(("升级前 · " if kind == "upgrade" else "卸载前 · ") + item["name"])
        args = core.arguments(kind, item)
        self.job_entry = self.tasks.begin(
            {
                "scan": "扫描环境",
                "updates": "检查更新",
                "upgrade": "升级依赖",
                "uninstall": "卸载依赖",
            }[kind],
            self.cancel if kind == "updates" else None,
        )
        if kind == "upgrade":
            args[args.index("--timeout") + 1] = str(self.prefs.values["timeout"])
            args[args.index("--retries") + 1] = str(self.prefs.values["retries"])
        self.kind = kind
        self.target = (item["key"], item["latest"]) if item else None
        self.cancelled = False
        self.started_at = monotonic()
        proc_env = core.clean_env(self.index if kind in ("updates", "upgrade") else "")
        if kind == "updates":
            task = self.job = UpdateTask(self, path, self.packages, proc_env)
            task.progress.connect(self.update_progress, Qt.QueuedConnection)
            task.finished.connect(self.updates_finished, Qt.QueuedConnection)
            self.tell("正在检查可用版本  ·  " + path)
            self.sync()
            task.start()
            return
        self.out = bytearray()
        self.err = bytearray()
        proc = self.job = QProcess(self)
        env = QProcessEnvironment()
        if self.data.get("venv") and kind in ("upgrade", "uninstall"):
            proc_env["PIP_USER"] = "0"
        for key, value in proc_env.items():
            env.insert(key, value)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(Path(path).parent))
        proc.readyReadStandardOutput.connect(lambda: self.collect(proc, False))
        proc.readyReadStandardError.connect(lambda: self.collect(proc, True))
        proc.finished.connect(
            lambda code, state: self.finish(proc, code if state == QProcess.NormalExit else -1)
        )
        proc.errorOccurred.connect(lambda error: self.failed_start(proc, error))
        self.tell(
            {
                "scan": "正在扫描本地依赖",
                "uninstall": "正在卸载，请保持窗口打开",
                "upgrade": "正在升级，请保持窗口打开",
            }[kind]
            + "  ·  "
            + path
        )
        if kind != "scan":
            self.log("python " + " ".join(args))
        self.sync()
        proc.start(path, args)

    def update_progress(self, done, total):
        if self.cancelled or self.job is not self.sender():
            return
        mode = f"{total} 路并行  ·  已完成 {done}/{total} 组" if total > 1 else "单组查询"
        self.job_entry.log(mode)
        self.tell(f"正在检查更新  ·  {mode}  ·  {len(self.packages)} 个包")

    def updates_finished(self):
        task = self.sender()
        if self.job is task:
            self.finish(task, task.code)
            if getattr(self, "close_after_check", False):
                QTimer.singleShot(0, self.close)

    def failed_start(self, proc, error):
        if error == QProcess.FailedToStart:
            self.err.extend(proc.errorString().encode())
            self.finish(proc, -1)

    def collect(self, proc, stderr):
        if self.job is not proc:
            return
        data = bytes(proc.readAllStandardError() if stderr else proc.readAllStandardOutput())
        (self.err if stderr else self.out).extend(data)
        if data and (stderr or self.kind in ("upgrade", "uninstall")):
            self.log(data.decode("utf-8", "replace"))

    def cancel(self):
        if self.job and self.kind == "updates":
            self.cancelled = True
            self.job.stop.set()
            self.tell("正在停止更新检查…")

    def finish(self, proc, code):
        if self.job is not proc:
            return
        if isinstance(proc, UpdateTask):
            out, err = proc.output, proc.error
            if err and not self.cancelled:
                self.log(err)
        else:
            self.collect(proc, True)
            self.collect(proc, False)
            out = self.out.decode("utf-8", "replace")
            err = self.err.decode("utf-8", "replace")
        self.job = None
        proc.deleteLater()
        kind = self.kind
        if self.cancelled:
            self.tasks.finish(self.job_entry, "已取消")
            self.tell("检查已取消，保留上次结果")
            self.record("检查更新", "取消", "保留上次结果")
            self.sync()
            return
        try:
            if code:
                raise RuntimeError(
                    (err.strip() or out.strip() or "进程退出码 " + str(code))[-1200:]
                )
            if kind == "scan":
                self.data = core.parse_scan(out)
                self.data["index"] = "" if core.offline_only else self.index
                self.data["options"] = self.prefs.options()
                self.packages = self.data["packages"]
                self.plugins.scan_id += 1
                path = self.env.currentData()
                self.settings.setValue("python", path)
                name = (
                    (
                        ("私有共享" if self.data.get("shared") else "私有隔离")
                        + "  ·  "
                        + Path(path).parent.parent.name
                    )
                    if self.data["venv"]
                    else "公共环境"
                )
                self.env.setItemText(
                    self.env.currentIndex(),
                    f" Python {self.data['env']['python_full_version']}  ·  {name}",
                )
                note = self.notice
                if getattr(self, "removed", None):
                    key, self.removed = self.removed, None
                    note = (
                        f"{key} 已卸载"
                        if key not in self.packages
                        else f"{key} 仍可见，请查看操作记录"
                    )
                    if self.packages.get(key, {}).get("inherited"):
                        note = (
                            f"{key} 私有版本已卸载，已恢复公共版本 {self.packages[key]['version']}"
                        )
                if getattr(self, "verify", None):
                    key, ver = self.verify
                    self.verify = None
                    actual = self.packages.get(key, {}).get("version")
                    note = (
                        f"{key} 已升级到 {ver}"
                        if actual and core.Version(actual) == core.Version(ver)
                        else f"{key} 版本未达到 {ver}，请查看操作记录"
                    )
                if self.data["errors"]:
                    self.log("\n".join(self.data["errors"]))
                    note += "  扫描有警告，请查看操作记录"
                if "pip" not in self.packages:
                    note += "  未安装 pip，仅支持本地查看"
                self.tell((note.strip() or f"已扫描 {len(self.packages)} 个包") + "  ·  " + path)
                self.fill(self.focus)
                self.tasks.finish(self.job_entry, "完成", f"已扫描 {len(self.packages)} 个包")
                self.record("扫描环境", "成功", f"{len(self.packages)} 个包   " + note)
            elif kind == "updates":
                results = core.update_map(out, self.packages)
                if err.strip() and not results:
                    raise RuntimeError("软件源返回警告，无法确认检查结果。\n" + err[-750:])
                for key, p in self.packages.items():
                    p["latest"] = results.get(key, "")
                self.checked = True
                self.partial = bool(err.strip())
                self.fill(self.current)
                count = self.stats[1].value.text()
                self.tell(
                    f"可升级 {count} 个包  ·  用时 {monotonic() - self.started_at:.1f} 秒  ·  "
                    + (
                        "结果可能不完整，请查看操作记录"
                        if self.partial
                        else "点击「可升级」查看列表"
                    )
                )
                self.tasks.finish(self.job_entry, "完成", self.status.text())
                self.record(
                    "检查更新", "部分结果" if self.partial else "成功", f"可升级 {count} 个包"
                )
            elif kind == "uninstall":
                self.tasks.finish(self.job_entry, "完成", self.target[0])
                self.record("卸载", "成功", self.target[0])
                self.removed = self.target[0]
                self.scan()
                return
            else:
                self.tasks.finish(self.job_entry, "完成", self.target[0])
                self.record("升级", "成功", self.target[0] + " → " + self.target[1])
                self.verify = self.target
                self.scan()
                return
        except Exception as exc:
            self.tasks.finish(self.job_entry, "失败", str(exc))
            title = {
                "scan": "扫描失败，请重新选择解释器",
                "updates": "检查失败，请检查网络和 pip 源",
                "upgrade": "升级失败",
                "uninstall": "卸载失败",
            }[kind]
            self.tell(title + "  ·  详见操作记录")
            self.log(str(exc))
            self.record(title, "失败", str(exc))
            if kind == "scan":
                self.verify = None
                self.fill()
            elif kind in ("upgrade", "uninstall"):
                self.scan(notice=title + "，已重新扫描，请查看操作记录")
                return
        self.sync()

        if (
            kind == "scan"
            and self.stack.currentIndex()
            and self.stack.currentIndex() not in (13, 14)
        ):
            self.refresh_page()
        if kind == "scan":
            self.plugins.emit("environment.scanned", self.env.currentData() if self.data else None)
            workbench = self.loaded_page("workbench")
            if workbench is not None and self.enabled("workbench"):
                workbench.after_scan()
