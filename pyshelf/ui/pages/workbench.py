"""Local project registry and handoff to existing PyShelf tools."""

import sqlite3
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QButtonGroup, QFileDialog, QLineEdit, QMessageBox, QSizePolicy

from pyshelf.services import health, workbench
from pyshelf.services.policy import identity
from pyshelf.ui.dialogs.health import HealthDialog
from pyshelf.ui.dialogs.project import ProjectDialog, Review
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, Stat, box, icon, label
from pyshelf.ui.widgets import Page, action, card, put, table


class Workbench(Page):
    def __init__(self, host):
        super().__init__(host, "项目工作台", "拖入项目目录或依赖清单，切换环境并检查依赖。")
        self.items = host.prefs.read("workbench", "projects", {})
        self.info = {}
        self.active = ""
        self.pending = None
        self.visible_keys = []
        self.approved = set()
        self.recent = True
        self.check_button = action(
            self.heading, "一键检查", "stethoscope", lambda: self.launch("check"), "soft"
        )
        action(self.heading, "扫描目录", "folder-search-outline", self.discover, "soft").setToolTip(
            "检查所选目录及两层子目录，跳过虚拟环境和构建目录"
        )
        action(self.heading, "添加项目", "plus", self.add, "primary")
        stats = box(gap=10)
        self.filters = QButtonGroup(self)
        for i, (title, glyph, color) in enumerate(
            [
                ("全部项目", "folder-multiple-outline", 0),
                ("我的收藏", "star-outline", 3),
                ("有效绑定", "language-python", 1),
                ("待处理", "alert-circle-outline", 2),
            ]
        ):
            b = Stat(title, glyph, color)
            self.filters.addButton(b, i)
            stats.addWidget(b, 1)
        self.filters.button(2).setToolTip("已绑定且解释器文件存在")
        self.filters.button(3).setToolTip("未绑定解释器或存在失效路径")
        self.filters.button(0).setChecked(True)
        self.filters.idClicked.connect(lambda *_: self.render())
        self.v.addLayout(stats)
        body = card(self.v, weight=1, gap=8)
        bar = box(gap=8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索项目、路径、标签或说明")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self.render())
        bar.addWidget(self.search, 1)
        self.sort = action(bar, "最近打开", "sort-descending", self.order, "flat")
        self.sort.setToolTip("切换最近打开与名称排序")
        action(bar, "刷新", "refresh", self.refresh, "flat")
        self.star = action(bar, "收藏", "star-outline", self.favorite, "flat")
        self.edit_btn = action(bar, "项目设置", "cog-outline", self.edit, "soft")
        body.addLayout(bar)
        self.t = t = table(
            ["项目名称", "标签", "Python 环境", "依赖清单", "配置状态", "最近打开"],
            [0, 117, 143, 149, 105, 110],
        )
        t.setMinimumHeight(112)
        t.verticalHeader().setDefaultSectionSize(42)
        t.currentCellChanged.connect(self.details)
        t.cellDoubleClicked.connect(lambda *_: self.launch("open"))
        body.addWidget(t, 1)
        self.empty = label("", 14, MUTED)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        body.addWidget(self.empty, 1)
        self.path = label("", 13, INK, True)
        self.detail = label("", 12, MUTED)
        for field in (self.path, self.detail):
            field.setTextInteractionFlags(Qt.TextSelectableByMouse)
            field.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            body.addWidget(field)
        bar = box(gap=8)
        self.remove_btn = action(bar, "移除", "trash-can-outline", self.remove, "flat")
        self.folder_btn = action(bar, "打开目录", "folder-open-outline", self.folder, "flat")
        bar.addStretch()
        self.repair_button = action(
            bar, "生成修复清单", "file-document-outline", lambda: self.launch("repair"), "flat"
        )
        self.links = []
        for name, glyph, op, feature, role in [
            ("离线仓库", "archive-outline", "repo", "repository", ""),
            ("编辑清单", "file-edit-outline", "edit", "editor", ""),
            ("依赖分析", "magnify", "analyse", "projects", "soft"),
            ("打开项目", "folder-open-outline", "open", "", "primary"),
        ]:
            btn = action(bar, name, glyph, lambda op=op: self.launch(op), role)
            self.links.append((btn, feature))
        self.links[-1][0].setToolTip("切换到绑定环境，并将该项目设为当前项目。也可双击项目行。")
        self.v.addLayout(bar)
        host.env.currentIndexChanged.connect(self.env_changed)
        # Delay filesystem checks until the workbench is opened.
        self.empty.setText("正在读取项目列表…")

    def env_changed(self, *_):
        if self.active:
            self.release()

    def release(self):
        self.active = ""
        repo = self.host.loaded_page("repository")
        if repo is not None:
            repo.use_project("", "")

    def selected(self):
        i = self.t.currentRow()
        return self.visible_keys[i] if 0 <= i < len(self.visible_keys) else ""

    def refresh(self, focus=""):
        h = self.host
        self.info = {
            k: workbench.describe(r, h.env.currentData(), h.data) for k, r in self.items.items()
        }
        self.render(focus)

    def render(self, focus=""):
        chosen = focus or self.selected()
        query = self.search.text().strip().casefold()
        mode = self.filters.checkedId()
        keys = []
        counts = [0] * 4
        for key, row in self.items.items():
            info = self.info[key]
            flags = [True, row["favorite"], info["bound"], bool(info["issues"])]
            for i, v in enumerate(flags):
                counts[i] += int(v)
            if (
                flags[mode]
                and query
                in " ".join(
                    row[k] for k in ("name", "tags", "note", "root", "exe", "repo", "manifest")
                ).casefold()
            ):
                keys.append(key)
        for i, n in enumerate(counts):
            self.filters.button(i).value.setText(str(n))
        keys.sort(
            key=lambda k: (
                -self.items[k]["opened"] if self.recent else 0,
                self.items[k]["name"].casefold(),
                k,
            )
        )
        self.visible_keys = keys
        t = self.t
        t.blockSignals(True)
        t.setRowCount(len(keys))
        for i, k in enumerate(keys):
            row, info = self.items[k], self.info[k]
            first = put(t, i, 0, row["name"], BLUE if k == self.active else INK)
            first.setToolTip(row["name"] + "\n" + row["root"])
            first.setIcon(
                icon("star", "#d69715") if row["favorite"] else icon("folder-outline", BLUE)
            )
            put(t, i, 1, row["tags"] or "—", MUTED)
            put(t, i, 2, info["env"]).setToolTip(row["exe"] or "未绑定解释器")
            put(t, i, 3, Path(row["manifest"]).name or "—", MUTED).setToolTip(
                row["manifest"] or "未绑定清单"
            )
            state = "当前项目" if self.active == k and not info["issues"] else info["status"]
            put(
                t, i, 4, state, ORANGE if info["issues"] else BLUE if k == self.active else GREEN
            ).setToolTip("、".join(info["issues"]) or state)
            last = (
                datetime.fromtimestamp(row["opened"]).strftime("%m-%d %H:%M")
                if row["opened"]
                else "—"
            )
            put(t, i, 5, last, MUTED)
        t.setVisible(bool(keys))
        self.empty.setVisible(not keys)
        self.empty.setText(
            "还没有本地项目\n\n点击右上角「添加项目」，或扫描工作目录批量登记。"
            if not self.items
            else "没有匹配的项目，请调整搜索条件或切换筛选。"
        )
        if keys:
            t.setCurrentCell(keys.index(chosen) if chosen in keys else 0, 0)
        t.blockSignals(False)
        self.details()

    def details(self, *_):
        k = self.selected()
        row = self.items.get(k)
        for btn in (
            self.star,
            self.remove_btn,
            self.edit_btn,
            self.folder_btn,
            self.check_button,
            self.repair_button,
        ):
            btn.setEnabled(bool(row))
        for btn, feature in self.links:
            btn.setEnabled(bool(row) and (not feature or self.host.enabled(feature)))
        self.star.setText("取消收藏" if row and row["favorite"] else "收藏")
        self.star.setIcon(
            icon(
                "star" if row and row["favorite"] else "star-outline",
                ORANGE if row and row["favorite"] else MUTED,
            )
        )
        self.path.setVisible(bool(row))
        self.detail.setVisible(bool(row))
        if not row:
            return
        self.path.setText(("当前项目   " if self.active == k else "") + row["root"])
        self.path.setToolTip(row["root"])
        info = self.info[k]
        summary = ["、".join(info["issues"]), row["note"], row["exe"] or "可在项目设置中绑定解释器"]
        if row["repo"]:
            summary.append("仓库  " + row["repo"])
        self.detail.setText("   ·   ".join(s for s in summary if s))
        self.detail.setToolTip("\n".join(s for s in summary if s))

    def show_health(self, row, result, repair):
        if self.host.stack.currentWidget() is not self:
            self.host.navigate(12)
        HealthDialog(self, row, result, repair).exec()

    def order(self):
        self.recent = not self.recent
        self.sort.setText("最近打开" if self.recent else "名称排序")
        self.render()

    def persist(self, items):
        try:
            self.host.prefs.save("workbench", "projects", items)
        except sqlite3.Error as exc:
            QMessageBox.warning(self, "项目保存失败", str(exc))
            return False
        self.items = items
        return True

    def register(self, rows, old=""):
        if not rows:
            return
        items = self.items.copy()
        if old:
            items.pop(old, None)
        for r in rows:
            key = identity(r["root"])
            if key in items:
                self.host.tell("项目目录已登记")
                return
            items[key] = r
        if not self.persist(items):
            return
        if old and old == self.active:
            self.release()
        self.filters.button(0).setChecked(True)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.refresh(identity(rows[0]["root"]))
        self.host.tell("项目设置已保存" if old else f"已登记 {len(rows)} 个项目")

    def add(self, folder=None):
        folder = folder or QFileDialog.getExistingDirectory(self, "选择项目根目录")
        if not folder:
            return
        try:
            row = workbench.detect(folder)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "无法读取项目", str(exc))
            return
        key = identity(row["root"])
        if key in self.items:
            self.filters.button(0).setChecked(True)
            self.search.clear()
            self.refresh(key)
            self.host.tell("该项目已经登记，已选中已有记录。")
            return
        dialog = ProjectDialog(self, row, False)
        if dialog.exec():
            self.register([dialog.row])

    def discover(self):
        root = QFileDialog.getExistingDirectory(self, "扫描所选工作目录及两层子目录")
        if not root:
            return
        existing = set(self.items)

        def ready(result):
            rows, skipped, limited = result
            if not rows:
                self.host.tell(
                    f"没有发现未登记的项目，跳过 {skipped} 个不可读目录。"
                    + ("已达扫描上限，请缩小范围。" if limited else "")
                )
                return
            dlg = Review(self, rows, skipped, limited)
            if dlg.exec():
                self.register(dlg.chosen())

        self.run(lambda: workbench.discover(root, existing), ready, "扫描项目目录", log=False)

    def edit(self):
        k = self.selected()
        if k:
            dlg = ProjectDialog(self, self.items[k], True)
            if dlg.exec():
                self.register([dlg.row], k)

    def favorite(self):
        k = self.selected()
        if k:
            row = self.items[k]
            if self.persist(self.items | {k: dict(row, favorite=not row["favorite"])}):
                self.refresh(k)

    def remove(self):
        k = self.selected()
        if not k:
            return
        if (
            QMessageBox.question(
                self,
                "移除项目",
                "仅移除工作台登记，项目文件、解释器和仓库都会保留。\n\n" + self.items[k]["root"],
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        items = self.items.copy()
        del items[k]
        if self.persist(items):
            if self.active == k:
                self.release()
            self.refresh()
            self.host.tell("已移除登记，项目文件未修改。")

    def folder(self):
        k = self.selected()
        if k:
            path = self.items[k]["root"]
            if not Path(path).is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
                self.host.tell("无法打开目录，请检查项目路径。")

    def launch(self, op):
        h = self.host
        k = self.selected()
        if not k or h.job or h.background or not h.permit("workbench"):
            return
        feature = {"analyse": "projects", "edit": "editor", "repo": "repository"}.get(op)
        if feature and not h.permit(feature):
            return
        row = self.items[k]
        exe = row["exe"]
        if not Path(row["root"]).is_dir() or (exe and not Path(exe).is_file()):
            self.refresh()
            h.tell("项目目录或解释器不存在，请打开「项目设置」重新绑定。")
            return
        if op == "repo" and row["repo"] and not Path(row["repo"]).is_dir():
            h.tell("绑定的离线仓库已失效，请重新选择。")
            return
        if op == "edit" and not row["manifest"]:
            h.tell("请在「项目设置」绑定清单，或使用「依赖分析」生成新清单。")
            return
        if not exe and op != "edit":
            h.tell("请在「项目设置」选择 Python 解释器，可直接绑定当前环境。")
            self.edit()
            return
        document = None
        if op == "edit" or (
            op == "open"
            and h.enabled("editor")
            and row["manifest"].lower().endswith((".txt", ".in"))
            and Path(row["manifest"]).is_file()
        ):
            try:
                text, path = workbench.read_manifest(row["manifest"])
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "无法读取清单", str(exc))
                return
            if path is None or path != h.editor.path or h.editor.text() == h.editor.saved:
                if not h.editor.confirm():
                    return
                document = text, path, h.editor.text()
        if op in ("check", "repair"):
            if not row["manifest"] and not h.permit("projects"):
                return
            if (
                row["manifest"]
                and h.enabled("editor")
                and h.editor.path
                and Path(row["manifest"]).resolve() == h.editor.path.resolve()
            ):
                h.editor.commit_cell()
                if (
                    h.editor.text() != h.editor.saved
                    and QMessageBox.question(
                        self,
                        "清单尚未保存",
                        "检查使用磁盘上的清单，未保存的编辑将保留在编辑器中。是否继续？",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    return
        if exe and (
            not h.data or not h.env.currentData() or identity(h.env.currentData()) != identity(exe)
        ):
            if exe not in self.approved:
                if (
                    QMessageBox.question(
                        self,
                        "确认项目解释器",
                        "将启动以下 Python 解释器读取环境。启动时可能执行环境中的初始化代码，请确认来源可信。\n\n"
                        + exe,
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    return
                self.approved.add(exe)
            self.pending = (k, op, document)
            self.setEnabled(False)
            idx = h.add_path(exe)
            if h.env.currentIndex() != idx:
                h.env.setCurrentIndex(idx)
            elif not h.job:
                h.scan()
            return
        if op in ("check", "repair"):
            self.pending = (k, op, document)
            self.setEnabled(False)
            h.scan()
            return
        self.complete(k, op, document)

    def after_scan(self):
        if not self.pending:
            return
        k, op, document = self.pending
        self.pending = None
        self.setEnabled(True)
        h = self.host
        if not h.data or identity(h.env.currentData()) != identity(self.items[k]["exe"]):
            h.tell("项目解释器未能加载，未继续打开。请检查路径和操作记录。")
            return
        if h.stack.currentWidget() is self:
            self.complete(k, op, document)

    def complete(self, k, op, document):
        h = self.host
        row = self.items[k]
        if op in ("check", "repair"):
            data, locks = h.data, h.locks.copy()
            self.run(
                lambda: health.check(row, data, locks),
                lambda result: self.show_health(row, result, op == "repair"),
                "检查项目依赖",
                log=False,
            )
            return
        if document is not None:
            text, path, approved = document
            if not h.editor.replace(text, path, approved_text=approved):
                return
        if not self.persist(self.items | {k: dict(row, opened=time.time())}):
            return
        self.active = k
        if h.enabled("projects"):
            h.projects.root.setText(row["root"])
        if h.enabled("repository"):
            h.repository.use_project(k, row["repo"])
        self.refresh(k)
        if op == "edit":
            h.navigate(11)
            if not row["exe"]:
                h.tell("项目未绑定环境，清单将与顶部当前环境对比。")
        elif op == "analyse" and h.navigate(6):
            h.projects.scan()
        elif op == "repo":
            h.repository.online.setChecked(False)
            h.navigate(7)
        else:
            h.tell("已打开 " + row["name"] + "，可直接分析依赖或编辑清单。")
