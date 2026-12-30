"""Route Explorer drops through the same permission and preview flows as buttons."""

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from pyshelf.services import offline, repository, workbench


class FileDrops(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.pending = False
        host.setAcceptDrops(True)
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() not in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):
            return False
        if not isinstance(obj, QWidget) or obj.window() != self.host or not ev.mimeData().hasUrls():
            return False
        urls = ev.mimeData().urls()
        if (
            not urls
            or len(urls) > 200
            or any(
                not u.isLocalFile()
                or u.host()
                or u.toLocalFile().replace("\\", "/").startswith("//")
                for u in urls
            )
        ):
            ev.ignore()
            self.host.tell("只接受本机文件或目录，每次最多拖入 200 项。")
            return True
        ev.setDropAction(Qt.CopyAction)
        ev.accept()
        if ev.type() == QEvent.Drop and not self.pending:
            self.pending = True
            paths = [Path(u.toLocalFile()) for u in urls]
            QTimer.singleShot(0, self, lambda: self.receive(paths))
        return True

    def receive(self, paths):
        h = self.host
        try:
            if (
                h.job
                or h.background
                or QApplication.activeModalWidget()
                or getattr(h, "transfer_dialog", None)
            ):
                h.tell("请先结束当前操作，再拖入文件。")
                return
            self.dispatch(list(dict.fromkeys(paths)))
        except (ValueError, OSError, RuntimeError) as exc:
            h.tell("无法导入 · " + str(exc))
        finally:
            self.pending = False

    def confirm(self, title, text):
        msg = QMessageBox(self.host)
        msg.setWindowTitle(title)
        msg.setTextFormat(Qt.PlainText)
        msg.setText(text)
        msg.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        msg.setDefaultButton(QMessageBox.No)
        return msg.exec() == QMessageBox.Yes

    def dispatch(self, paths):
        h = self.host
        if not paths or any(not p.is_absolute() or not p.exists() for p in paths):
            raise ValueError("文件不存在或不可访问。")
        p = paths[0]
        name = p.name.lower()
        ext = p.suffix.lower()
        if len(paths) == 1 and ext == ".pysplugin" and p.is_file():
            if h.show_plugins():
                h.preferences.plugin_center.install(str(p))
            return
        if all(f.is_file() and f.suffix.lower() == ".whl" for f in paths):
            if not h.permit("repository"):
                return
            if len({f.name.lower() for f in paths}) != len(paths):
                raise ValueError("同批文件中含有重名 wheel，请分别核对后导入。")

            def preview(rows):
                text = "\n".join(r["name"] + "==" + r["version"] for r in rows[:8])
                if len(rows) > 8:
                    text += "\n…"
                if self.confirm(
                    "登记 wheel",
                    f"共 {len(rows)} 个 wheel，仅读取和登记，不安装。\n{text}\n\n请确认文件来源可信。是否加入离线仓库？",
                ):
                    if h.navigate(7):
                        h.repository.ingest(tuple(paths))

            h.repository.run(
                lambda: [repository.inspect(f, lambda: False) for f in paths],
                preview,
                "读取 wheel 信息",
                log=False,
            )
            return
        if all(
            f.is_file()
            and (f.suffix.lower() in (".txt", ".in") or f.name.lower() == "pyproject.toml")
            for f in paths
        ):
            if not h.permit("editor"):
                return
            if sum(f.stat().st_size for f in paths) > workbench.LIMIT:
                raise ValueError("清单合计超过 2 MiB，请分批打开。")
            docs = [workbench.read_manifest(f) for f in paths]
            text, path = docs[0]
            if len(docs) > 1:
                text = "\n".join(t.rstrip("\n") for t, _ in docs) + "\n"
                path = None
            h.editor.commit_cell()
            if h.editor.text().strip():
                msg = QMessageBox(h)
                msg.setWindowTitle("导入依赖清单")
                msg.setText("当前已有清单，请选择导入方式。")
                merge = msg.addButton("合并为新清单", QMessageBox.ActionRole)
                replace = msg.addButton("打开", QMessageBox.AcceptRole)
                msg.setDefaultButton(msg.addButton("取消", QMessageBox.RejectRole))
                msg.exec()
                if msg.clickedButton() == merge:
                    text = h.editor.text().rstrip("\n") + "\n" + text
                    path = None
                elif msg.clickedButton() != replace:
                    return
            if h.editor.replace(text, path):
                h.navigate(11)
                h.tell(f"已读取 {len(docs)} 份清单。请核对内容后再使用。")
            return
        if len(paths) != 1:
            raise ValueError("可同时拖入多个 wheel 或多份清单，其他类型请逐项拖入。")
        if p.is_dir():
            if (p / offline.MANIFEST).is_file():
                h.transfer(True, folder=str(p))
            elif (
                any(p.glob("*.whl"))
                and not any((p / x).exists() for x in workbench.MARKERS)
                and not any(p.glob("*.py"))
            ):
                if (
                    h.permit("repository")
                    and self.confirm(
                        "导入 wheel 目录",
                        "是否递归校验该目录下的 wheel 并登记到离线仓库？\n" + str(p),
                    )
                    and h.navigate(7)
                ):
                    h.repository.ingest(str(p))
            elif h.navigate(12):
                h.workbench.add(str(p))
        elif ext == ".zip" or name == offline.MANIFEST.lower():
            h.transfer(True, folder=str(p if ext == ".zip" else p.parent))
        elif ext == ".json":
            if (
                h.permit("snapshots")
                and self.confirm(
                    "导入快照", "是否将以下快照登记到本地并与当前环境对比？\n" + str(p)
                )
                and h.navigate(2)
            ):
                h.stack.widget(2).load(str(p))
        elif ext in (".py", ".pyw"):
            if h.navigate(6):
                h.projects.root.setText(str(p))
                h.projects.scan()
        elif name in ("python.exe", "python3.exe"):
            if self.confirm(
                "确认解释器",
                "登记并运行此解释器读取依赖？启动时可能执行初始化代码，请核对来源。\n" + str(p),
            ):
                h.use_interpreter(str(p))
        else:
            raise ValueError(
                "支持项目目录、清单、Python 源文件、wheel、离线包、快照和 Python 解释器。"
            )
