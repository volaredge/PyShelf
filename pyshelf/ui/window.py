"""Main window, environment selection and navigation."""

import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from pyshelf import __version__
from pyshelf.data import workspace
from pyshelf.data.preferences import Preferences
from pyshelf.services import core
from pyshelf.ui.dialogs.packages import Manager, SourceDialog
from pyshelf.ui.features import DIAGNOSTICS, PAGES, FeatureControls, normalize
from pyshelf.ui.jobs import PackageJobsMixin
from pyshelf.ui.pages.dashboard import Dashboard, Diagnostics
from pyshelf.ui.pages.editor import Editor
from pyshelf.ui.pages.environments import Environments
from pyshelf.ui.pages.graph import Graph
from pyshelf.ui.pages.history import History
from pyshelf.ui.pages.library import PackageViewMixin
from pyshelf.ui.pages.projects import Projects, Templates
from pyshelf.ui.pages.repository import Repository
from pyshelf.ui.pages.settings import Settings
from pyshelf.ui.pages.snapshots import Snapshots
from pyshelf.ui.pages.storage import Storage
from pyshelf.ui.pages.tasks import Tasks
from pyshelf.ui.pages.workbench import Workbench
from pyshelf.ui.protection import Protection
from pyshelf.ui.sidebar import Sidebar
from pyshelf.ui.style import BLUE, INK, MUTED, box, button, icon, label, logo


class Window(QMainWindow, PackageViewMixin, PackageJobsMixin, Protection, FeatureControls):
    def __init__(self, settings=None, paths=None):
        super().__init__()
        self.setWindowTitle(f"PyShelf {__version__}  ·  Python 依赖管理")
        self.resize(1290, 810)
        self.setMinimumSize(1000, 660)
        self.settings = settings or QSettings("PyShelf", "PyShelf")
        self.store = workspace.Store(
            Path(self.settings.fileName()).parent
            if self.settings.format() == QSettings.IniFormat
            else None
        )
        self.prefs = Preferences(self.settings, self.store)
        core.offline_only = self.settings.value("offlineOnly", False, type=bool)
        self.feature_links = []
        try:
            self.features = normalize(self.prefs.read("menu", "features"))
        except (TypeError, ValueError):
            self.features = normalize()
        self.locks = {}
        self.background = None
        try:
            self.index = core.validate_index(self.settings.value("index", ""))
        except (TypeError, ValueError):
            self.index = ""
        self.data = {}
        self.packages = {}
        self.checked = False
        self.partial = False
        self.job = None
        self.current = ""
        self.mode = 0
        self.log_dialog = QDialog(self)
        self.log_dialog.setWindowTitle("操作记录  ·  本次会话")
        self.log_dialog.resize(760, 440)
        self.log_box = QPlainTextEdit(readOnly=True)
        self.log_box.setMaximumBlockCount(4000)
        box(self.log_dialog, True, 12).addWidget(self.log_box)
        canvas = QWidget()
        canvas.setObjectName("canvas")
        self.setCentralWidget(canvas)
        root = box(canvas, True)
        top = QFrame()
        top.setObjectName("top")
        row = box(top, pad=(24, 14, 24, 14), gap=10)
        mark = QLabel()
        brand = logo(76)
        brand.setDevicePixelRatio(2)
        mark.setPixmap(brand)
        row.addWidget(mark)
        row.addWidget(label("PyShelf", 22, INK, True))
        row.addSpacing(15)
        self.top_rule = divider = QFrame()
        divider.setObjectName("rule")
        divider.setFixedSize(1, 24)
        row.addWidget(divider)
        row.addSpacing(6)

        self.download = button(
            "离线下载", "download-outline", "soft", "下载指定的包及其依赖，供内网安装"
        )
        self.download.clicked.connect(lambda: self.transfer(False))
        self.local = button(
            "离线导入", "folder-upload-outline", "soft", "从 PyShelf 离线包目录安装"
        )
        self.local.clicked.connect(lambda: self.transfer(True))
        row.addWidget(self.download)
        row.addWidget(self.local)
        self.offline_badge = button(
            "完全离线", "shield-lock-outline", "soft", "当前仅允许本地操作，点击查看网络设置"
        )
        self.offline_badge.clicked.connect(self.show_network_policy)
        self.offline_badge.setVisible(core.offline_only)
        row.addWidget(self.offline_badge)
        row.addStretch()

        self.env = QComboBox()
        self.env.setMinimumWidth(204)
        self.env.setMaximumWidth(295)
        self.env.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.env.setMinimumHeight(36)
        arrow = QLabel(self.env)
        arrow.setPixmap(icon("chevron-down").pixmap(17, 17))
        arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
        arrow.setFixedSize(19, 19)
        box(self.env, pad=(0, 0, 7, 0)).addWidget(arrow, 0, Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.env, 1)
        self.choose = button("", "folder-open-outline", tip="选择其他环境的 python.exe")
        self.choose.clicked.connect(self.pick)
        row.addWidget(self.choose)
        self.task_button = button("任务中心", "playlist-check", "soft")
        self.task_button.clicked.connect(lambda: self.navigate(9))
        row.addWidget(self.task_button)
        self.settings_button = settings_btn = button("", "cog-outline", "flat", "设置中心")
        settings_btn.clicked.connect(lambda: self.navigate(10))
        row.addWidget(settings_btn)
        root.addWidget(top)
        center = box()
        root.addLayout(center, 1)
        self.rail = Sidebar(self)
        self.nav = self.rail.pages
        center.addWidget(self.rail)
        shell = box(vertical=True, pad=(18, 16, 18, 6), gap=6)
        center.addLayout(shell, 1)
        self.stack = QStackedWidget()
        shell.addWidget(self.stack, 1)
        home = QWidget()
        self.stack.addWidget(home)
        body = box(home, True, gap=13)
        self.build_library(body)
        bottom = box(gap=8)
        self.status = label("", 12, MUTED)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFixedSize(74, 6)
        self.busy.setTextVisible(False)
        self.busy.setStyleSheet(
            "QProgressBar{border:none;background:#dae5ff} QProgressBar::chunk{background:#325fea}"
        )
        self.stop = button("取消检查", "close-circle-outline", "flat")
        self.stop.clicked.connect(self.cancel)
        self.log_button = logs = button("操作记录", "text-box-outline", "flat")
        logs.clicked.connect(self.show_logs)
        bottom.addWidget(self.busy)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.stop)
        self.source = button(
            "软件源  ·  " + self.source_label(),
            "server-network",
            "flat",
            "选择在线安装和下载使用的 pip 软件源",
        )
        self.source.clicked.connect(self.pick_source)
        bottom.addWidget(self.source)
        bottom.addWidget(logs)
        shell.addLayout(bottom)
        for cls in (Graph, Snapshots, Environments, Storage, History):
            self.stack.addWidget(cls(self))
        self.projects = Projects(self)
        self.repository = Repository(self)
        self.templates = Templates(self)
        self.tasks = Tasks(self)
        self.preferences = Settings(self)
        for page in (self.projects, self.repository, self.templates, self.tasks, self.preferences):
            self.stack.addWidget(page)
        self.editor = Editor(self)
        self.stack.addWidget(self.editor)
        self.workbench = Workbench(self)
        self.stack.addWidget(self.workbench)
        self.dashboard = Dashboard(self)
        self.stack.addWidget(self.dashboard)
        self.diagnostics = Diagnostics(self)
        self.stack.addWidget(self.diagnostics)
        from PySide6.QtGui import QShortcut

        self.find_shortcut = QShortcut("Ctrl+F", self, activated=self.search_library)
        QShortcut("F5", self, activated=self.scan)
        self.apply_features(initial=True)
        self.fill()
        self.paths = paths
        from pyshelf.ui.drops import FileDrops

        self.drops = FileDrops(self)
        QTimer.singleShot(0, self.load_paths)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "preferences"):
            return
        self.layout_rail()

    def layout_rail(self):
        self.rail.arrange()
        for i, width in enumerate([88, 88, 80] if self.width() < 1160 else [106, 106, 92], 1):
            self.table.setColumnWidth(i, width)

    def navigate(self, index):
        if index not in PAGES:
            return False
        if not self.page_available(index):
            self.nav.button(self.stack.currentIndex()).setChecked(True)
            if self.permit(PAGES[index].key):
                self.tell("当前任务结束后可进入此页")
            return False
        self.nav.button(index).setChecked(True)
        self.stack.setCurrentIndex(index)
        self.rail.select(index)
        if index == DIAGNOSTICS:
            self.diagnostics.category.setCurrentIndex(0)
        if index:
            self.stack.currentWidget().refresh()
        elif self.current in self.packages:
            self.filter_rows()
        return True

    def record(self, action, status, detail):
        self.store.record(self.env.currentData(), action, status, detail)
        if self.stack.currentWidget() is self.dashboard:
            self.dashboard.load_history()

    def capture(self, title):
        if not self.data:
            return
        try:
            key = self.store.add(workspace.snapshot(self.data), title, self.env.currentData())
            self.record("保存快照", "成功", title + "  ·  " + str(len(self.packages)) + " 个包")
            if self.store.error:
                self.tell("本地历史库不可写，快照仅保留在当前会话。")
            return key
        except Exception as exc:
            self.record("保存快照", "失败", str(exc))
            self.tell("快照保存失败：" + str(exc))

    def load_paths(self):
        paths = self.paths if self.paths is not None else core.discover()
        prev = self.settings.value("python", "")
        for path in paths:
            self.add_path(path)
        if self.paths is None:
            base = (
                Path(sys.executable).parent.parent
                if getattr(sys, "frozen", False)
                else Path(__file__).resolve().parents[2]
            )
            env_root = base / "environments"
            if env_root.is_dir():
                for path in sorted(env_root.glob("*/Scripts/python.exe")):
                    if (path.parent.parent / "pyvenv.cfg").is_file():
                        self.add_path(str(path))
        for path in self.store.registered():
            if Path(path).is_file():
                self.add_path(path)
        if self.prefs.values["restore"] and prev and Path(prev).is_file():
            self.env.setCurrentIndex(self.add_path(prev))
        self.env.currentIndexChanged.connect(self.scan)
        self.scan()

    def add_path(self, path):
        idx = self.env.findData(path)
        if idx < 0:
            idx = self.env.count()
            p = Path(path)
            name = p.parent.parent.name if p.parent.name.lower() == "scripts" else p.parent.name
            from pyshelf.services.environments import mode

            sharing = mode(path)
            kind = ("私有共享" if sharing else "私有隔离") if sharing is not None else p.name
            self.env.addItem(icon("language-python", BLUE), f" {name}  ·  {kind}", path)
            self.env.setItemData(idx, path, Qt.ToolTipRole)
        return idx

    def pick(self):
        if self.job or self.background:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择可信环境中的 python.exe", "", "Python (python.exe python3.exe)"
        )
        if path:
            self.use_interpreter(path)

    def use_interpreter(self, path):
        if path:
            path = os.path.normpath(path)
            self.store.register(path)
            if path == self.env.currentData():
                self.scan()
            else:
                self.env.setCurrentIndex(self.add_path(path))

    def source_name(self):
        return next(
            (k for k, v in (core.INDEXES | self.prefs.sources).items() if self.index == v),
            core.CUSTOM_INDEX,
        )

    def source_label(self):
        if core.offline_only:
            return "已停用"
        name = self.source_name()
        if name == core.CUSTOM_INDEX:
            name = "自定义源"
        return name + ("（HTTP 明文）" if core.http_host(self.index) else "")

    def show_rules(self):
        if self.permit("rules") and self.shown("rules") and self.navigate(10):
            self.preferences.tabs.setCurrentWidget(self.preferences.rules)

    def show_network_policy(self):
        if self.navigate(10):
            self.preferences.tabs.setCurrentWidget(self.preferences.security)

    def set_offline(self, enabled):
        if enabled == core.offline_only:
            return True
        if (
            self.job
            or self.background
            or getattr(self, "transfer_dialog", None)
            or any(
                e.worker and {"download", "source", "online"}.intersection(e.requires)
                for e in self.tasks.active()
            )
        ):
            self.tell("请先在任务中心取消或等待正在运行的联网任务结束，再切换模式。")
            return False
        self.settings.setValue("offlineOnly", enabled)
        self.settings.sync()
        if self.settings.status() != QSettings.NoError:
            self.settings.setValue("offlineOnly", core.offline_only)
            self.tell("无法保存网络设置，运行模式保持不变。请检查配置目录的写入权限。")
            return False
        core.offline_only = enabled
        self.offline_badge.setVisible(enabled)
        self.checked = self.partial = False
        for item in self.packages.values():
            item["latest"] = ""
        if self.data:
            self.data["index"] = "" if enabled else self.index
        self.apply_features()
        self.source.setText("软件源  ·  " + self.source_label())
        self.fill(self.current)
        self.preferences.network.render()
        self.tell("已启用完全离线模式" if enabled else "已恢复常规模式，请按需检查更新")
        return True

    def pick_source(self):
        if not self.permit("source"):
            return
        dialog = SourceDialog(self)
        if dialog.exec():
            self.apply_source(dialog.index)
        dialog.deleteLater()

    def apply_source(self, url):
        if not self.permit("source"):
            return
        if self.job or self.background:
            return
        if self.index != url:
            url = core.validate_index(url)
            host = core.http_host(url)
            if (
                host
                and QMessageBox.warning(
                    self,
                    "使用 HTTP 软件源",
                    "HTTP 不加密，包名和安装文件可能被截获或篡改。\n\n"
                    f"使用此源期间，PyShelf 将为 pip 临时信任 {host}，不会修改 pip.ini。\n"
                    "请仅在可信内网继续。确认使用此源吗？",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            self.index = url
            self.settings.setValue("index", self.index)
            self.source.setText("软件源  ·  " + self.source_label())
            if self.data:
                self.data["index"] = self.index
            for p in self.packages.values():
                p["latest"] = ""
            self.checked = self.partial = False
            self.fill(self.current)
            self.sync()
            self.tell("已切换至 " + self.source_label() + "，请重新检查更新")
        if hasattr(self, "preferences"):
            self.preferences.network.render()

    def manage(self, batch=False, initial=""):
        if not self.permit("online") or not self.permit("library"):
            return
        if self.job or self.background or "pip" not in self.packages:
            return
        if core.Version(self.packages["pip"]["version"]) < core.Version("22.2"):
            QMessageBox.warning(self, "pip 版本过低", "安装预览需要 pip 22.2 或更高版本。")
            return
        self.run_dialog(Manager(self, batch, initial))

    def transfer(self, importing, target_doc=None, specs="", folder=""):
        if not self.permit("import" if importing else "download"):
            return
        if self.job or self.background or not self.data or "pip" not in self.packages:
            return
        from pyshelf.ui.dialogs.transfer import Transfer

        try:
            if core.Version(self.packages["pip"]["version"]) < core.Version("22.2"):
                QMessageBox.warning(
                    self,
                    "pip 版本过低",
                    "离线预检需要 pip 22.2 或更高版本。请先选择具备该版本的环境。",
                )
                return
        except core.InvalidVersion:
            pass
        dlg = Transfer(self, importing, target_doc, specs)
        if folder:
            dlg.temporary = True
            dlg.path.setText(folder)
            QTimer.singleShot(0, dlg.begin)
        self.run_dialog(dlg)

    def run_dialog(self, dlg):
        self.transfer_dialog = dlg
        dlg.exec()
        self.transfer_dialog = None
        if dlg.modified:
            self.scan(notice=dlg.result_text)
        elif dlg.result_text:
            self.tell(dlg.result_text)
        dlg.deleteLater()

    def save(self):
        if not self.permit("library"):
            return
        items = self.packages
        filename = "requirements.txt"
        if self.data.get("shared"):
            choose = QMessageBox(self)
            choose.setWindowTitle("导出依赖清单")
            choose.setText("选择需要导出的包")
            choose.setInformativeText(
                "迁移到相同基础环境可以只导出私有安装。独立部署请选择全部可见包。"
            )
            only = choose.addButton("仅私有安装", QMessageBox.AcceptRole)
            all_items = choose.addButton("全部可见包", QMessageBox.AcceptRole)
            choose.addButton("取消", QMessageBox.RejectRole)
            choose.exec()
            if choose.clickedButton() == only:
                items = {k: p for k, p in items.items() if not p.get("inherited")}
                filename = "requirements-private.txt"
            elif choose.clickedButton() != all_items:
                return
        target, _ = QFileDialog.getSaveFileName(self, "导出包和版本", filename, "文本文件 (*.txt)")
        if not target:
            return
        try:
            raw = core.export_text(items).encode("utf-8")
            f = QSaveFile(target)
            if not f.open(QIODevice.WriteOnly) or f.write(raw) != len(raw) or not f.commit():
                raise OSError(f.errorString())
            self.tell(f"已导出 {len(items)} 个包  ·  {target}")
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    def log(self, text):
        self.log_box.appendPlainText(core.sanitize(text.rstrip()))

    def tell(self, text):
        self.status.setText(text)
        self.status.setToolTip(text)
        self.log(datetime.now().strftime("[%H:%M:%S] ") + text)

    def show_logs(self):
        if not self.permit("logs"):
            return
        self.log_dialog.show()
        self.log_dialog.raise_()
        self.log_dialog.activateWindow()

    def sync(self):
        busy = self.job is not None or self.background is not None
        for i in PAGES:
            self.nav.button(i).setEnabled(self.page_available(i))
        self.task_button.setEnabled(self.page_available(9))
        self.settings_button.setEnabled(self.page_available(10))
        self.log_button.setEnabled(self.enabled("logs"))
        self.env.setEnabled(not busy)
        self.choose.setEnabled(not busy)
        self.source.setEnabled(not busy and self.enabled("source"))
        self.stack.widget(0).setEnabled(self.enabled("library"))
        self.refresh.setEnabled(not busy and self.env.currentIndex() >= 0)
        self.export.setEnabled(not busy and bool(self.packages))
        self.check.setEnabled(not core.offline_only and not busy and "pip" in self.packages)
        for w, key in [
            (self.download, "download"),
            (self.local, "import"),
            (self.install, "library"),
        ]:
            w.setEnabled(
                self.enabled(key)
                and not busy
                and "pip" in self.packages
                and (w is not self.install or not core.offline_only)
            )
        available = sum(1 for p in self.packages.values() if self.allowed(p))
        self.batch.setEnabled(not busy and bool(available) and "pip" in self.packages)
        self.batch.setToolTip(
            f"从 {available} 个可升级包中勾选" if available else "检查更新并发现可升级的包后启用"
        )
        self.check.setToolTip(
            "通过当前 pip 源获取可用版本" if "pip" in self.packages else "此环境缺少 pip"
        )
        self.busy.setVisible(busy)
        self.stop.setVisible(self.job is not None and self.kind == "updates")
        self.rail.sync()
        if self.stack.currentWidget() in (self.dashboard, self.diagnostics):
            self.stack.currentWidget().refresh()
        self.draw_details()

    def closeEvent(self, event):
        if any(e.work for e in self.tasks.active()):
            if self.enabled("tasks"):
                self.navigate(9)
                self.tell("请等待后台任务完成或在任务中心取消后关闭。")
            else:
                self.tell("后台任务运行中，请等待完成后再关闭。")
            event.ignore()
            return
        if self.background:
            self.tell("请等待后台任务完成后再关闭。")
            event.ignore()
            return
        if getattr(self, "transfer_dialog", None):
            event.ignore()
            return
        if self.job and self.kind == "updates":
            self.close_after_check = True
            self.cancel()
            event.ignore()
            return
        if self.job and self.kind in ("upgrade", "uninstall"):
            self.tell("变更尚未结束，请等待 pip 完成后关闭")
            event.ignore()
            return
        if not self.editor.confirm():
            event.ignore()
            return
        if self.job:
            self.job.kill()
            self.job.waitForFinished(2000)
        self.store.db.close()
        super().closeEvent(event)
