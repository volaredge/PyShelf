"""Overview of the current scan and local records. No project or interpreter probes."""

from collections import Counter
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QFrame, QLineEdit, QSizePolicy, QWidget

from pyshelf.services.policy import violation
from pyshelf.ui.features import DIAGNOSTICS
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, Stat, box, button, icon, label
from pyshelf.ui.widgets import Page, action, card, put, table

KINDS = ("缺失依赖", "版本不符", "版本锁异常", "扫描提示")
COLORS = ("#d87729", "#cf5159", "#805ac6", "#4184de")


def findings(data, locks):
    """One row per unsatisfied dependency edge, violated lock or scan warning."""
    if not data:
        return []
    packages = data["packages"]
    rows = []
    for key, p in packages.items():
        for child, req, problem in p["deps"]:
            if problem:
                rows.append((0 if child not in packages else 1, key, req, problem))
    for key, rule in sorted(locks.items()):
        version = packages.get(key, {}).get("version")
        try:
            if violation(locks, key, version):
                rows.append((2, key, key + rule, "已装 " + version if version else "未安装"))
        except ValueError:
            rows.append((2, key, key + rule, "无法比较版本"))
    for warning in data.get("errors", []):
        rows.append((3, "", warning, "请核对元数据"))
    return sorted(rows)


class HealthRing(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(94, 94)
        self.setMaximumSize(158, 158)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.counts = None

    def sizeHint(self):
        return self.maximumSize()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        size = min(self.width(), self.height())
        x, y = self.width() / 2, self.height() / 2
        r = size * 0.43
        circle = QRectF(x - r, y - r, r * 2, r * 2)
        total = sum(self.counts or [])
        pen = QPen(QColor("#e6ecf6"), size * 0.072)
        p.setPen(pen)
        p.drawEllipse(circle)
        if self.counts is None:
            p.setPen(QColor(MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "待扫描")
            return
        if not total:
            pen.setColor(QColor("#46b99f"))
            p.setPen(pen)
            p.drawEllipse(circle)
            icon("check-circle-outline", GREEN).paint(
                p, int(x - size * 0.15), int(y - size * 0.24), int(size * 0.3), int(size * 0.3)
            )
            p.setPen(QColor(GREEN))
            p.drawText(self.rect().translated(0, int(size * 0.18)), Qt.AlignCenter, "无异常")
            return
        start = 90 * 16
        for n, c in zip(self.counts, COLORS):
            if not n:
                continue
            angle = round(360 * 16 * n / total)
            pen.setColor(QColor(c))
            p.setPen(pen)
            p.drawArc(circle, start, -angle)
            start -= angle
        p.setPen(QColor(INK))
        font = p.font()
        font.setBold(True)
        font.setPixelSize(int(size * 0.2))
        p.setFont(font)
        p.drawText(self.rect().translated(0, -10), Qt.AlignCenter, str(total))
        p.setFont(self.font())
        p.setPen(QColor(MUTED))
        p.drawText(self.rect().translated(0, 13), Qt.AlignCenter, "待处理")


class Dashboard(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        v = box(self, True, gap=12)
        header = box(gap=10)
        title = box(vertical=True, gap=2)
        title.addWidget(label("首页", 21, INK, True))
        self.subtitle = label("", 12, MUTED)
        self.subtitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        title.addWidget(self.subtitle)
        header.addLayout(title, 1)
        self.reload = action(header, "刷新环境", "refresh", host.scan, "soft")
        self.reload.setToolTip("重新扫描当前解释器的本地包  F5")
        self.pick = action(header, "选择解释器", "folder-open-outline", host.pick, "primary")
        v.addLayout(header)

        self.stats = {}
        stats = box(gap=12)
        for key, name, glyph, color, tip in [
            (
                "library",
                "已装依赖",
                "package-variant-closed",
                0,
                "当前解释器可见的包，包括公共引用",
            ),
            ("workbench", "管理项目", "folder-multiple-outline", 3, "在项目工作台登记的项目"),
            ("environments", "Python 环境", "language-python", 1, "顶部环境列表中的解释器数量"),
            (
                "diagnostics",
                "待处理",
                "alert-circle-outline",
                2,
                "缺失或版本不符的依赖声明、版本锁异常和扫描提示",
            ),
        ]:
            b = Stat(name, glyph, color)
            b.setCheckable(False)
            b.setToolTip(tip)
            b.clicked.connect(lambda _, k=key: self.open_stat(k))
            self.stats[key] = b
            stats.addWidget(b, 1)
        v.addLayout(stats)

        self.quick = {}
        bar = box(gap=10)
        for key, name, glyph, fn in [
            ("workbench", "添加项目", "folder-plus-outline", self.add_project),
            ("diagnostics", "环境检查", "stethoscope", lambda: host.navigate(DIAGNOSTICS)),
            ("import", "离线导入", "folder-upload-outline", lambda: host.transfer(True)),
            ("repository", "离线仓库", "archive-outline", lambda: host.navigate(7)),
        ]:
            b = button("  " + name, glyph)
            b.setIcon(icon(glyph, BLUE))
            b.setStyleSheet("QPushButton {min-height:40px; font-weight:600;}")
            b.clicked.connect(lambda _, call=fn: call())
            self.quick[key] = b
            bar.addWidget(b, 1)
        v.addLayout(bar)

        self.middle = QWidget()
        mid = box(self.middle, gap=12)
        v.addWidget(self.middle, 10)
        self.panels = {}
        self.more = {}
        projects = self.panel(mid, "workbench", "最近项目", "项目工作台", 6)
        self.projects = table(["项目名称", "环境绑定", "最近打开"], [0, 108, 116])
        self.projects.horizontalHeader().hide()
        self.projects.setWordWrap(False)
        self.projects.cellClicked.connect(self.choose_project)
        self.projects.cellActivated.connect(self.choose_project)
        self.projects.setCursor(Qt.PointingHandCursor)
        self.projects.setAccessibleName("最近项目，点击定位到项目工作台")
        projects.addWidget(self.projects, 1)
        self.no_projects = label("拖入项目目录，或点击「添加项目」登记。", 13, MUTED)
        self.no_projects.setAlignment(Qt.AlignCenter)
        projects.addWidget(self.no_projects, 1)

        health = self.panel(mid, "diagnostics", "环境健康状态", "查看明细", 4)
        graph_body = QWidget()
        graph = box(graph_body, gap=14)
        health.addWidget(graph_body, 1)
        self.ring = HealthRing()
        graph.addWidget(self.ring, 2, Qt.AlignVCenter)
        kinds = box(vertical=True, gap=1)
        self.categories = []
        self.counts = []
        for i, kind in enumerate(KINDS):
            b = button("", role="flat")
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            b.setMaximumHeight(46)
            self.categories.append(b)
            b.setAccessibleName(kind)
            b.clicked.connect(lambda _, n=i: self.open_issues(n))
            line = box(b, pad=(6, 0, 6, 0), gap=9)
            dot = QFrame()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(f"background:{COLORS[i]};border-radius:4px")
            line.addWidget(dot)
            line.addWidget(label(kind, 13, MUTED))
            line.addStretch()
            number = label("—", 14, INK, True)
            line.addWidget(number)
            self.counts.append(number)
            kinds.addWidget(b, 1)
        graph.addLayout(kinds, 3)

        history = self.panel(v, "history", "最近操作", "全部历史", 9)
        self.history = table(["操作", "解释器", "结果", "时间"], [0, 0, 110, 168])
        self.history.horizontalHeader().hide()
        self.history.setWordWrap(False)
        self.history.setCursor(Qt.PointingHandCursor)
        self.history.cellClicked.connect(self.choose_history)
        self.history.cellActivated.connect(self.choose_history)
        self.history.setAccessibleName("最近操作，点击查看操作详情")
        history.addWidget(self.history, 1)
        self.no_history = label("尚无本地操作记录", 13, MUTED)
        self.no_history.setAlignment(Qt.AlignCenter)
        history.addWidget(self.no_history, 1)
        catalog = card(v, pad=16, gap=10, weight=1)
        self.empty = catalog.parentWidget()
        header = box(gap=10)
        header.addWidget(label("可选插件", 16, INK, True))
        self.summary = label("", 13, MUTED)
        header.addWidget(self.summary, 1)
        self.plugin_search = QLineEdit()
        self.plugin_search.setPlaceholderText("搜索插件或用途")
        self.plugin_search.setClearButtonEnabled(True)
        self.plugin_search.setMaximumWidth(250)
        self.plugin_search.addAction(icon("magnify"), QLineEdit.LeadingPosition)
        self.plugin_search.textChanged.connect(self.filter_catalog)
        header.addWidget(self.plugin_search)
        action(header, "插件管理", "puzzle-outline", host.show_plugins, "soft")
        catalog.addLayout(header)
        self.catalog = table(["插件名称", "分组", "功能说明", "操作"], [150, 114, 0, 105])
        self.catalog.verticalHeader().setDefaultSectionSize(53)
        self.catalog.setMinimumHeight(100)
        self.catalog.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        catalog.addWidget(self.catalog, 1)
        self.no_matches = label("没有匹配的插件，请尝试其他关键词。", 14, MUTED)
        self.no_matches.setAlignment(Qt.AlignCenter)
        self.no_matches.hide()
        catalog.addWidget(self.no_matches, 1)
        self.catalog_terms = []
        self.catalog_state = None
        self.project_keys = []
        self.history_ids = []
        for t in (self.projects, self.history):
            t.setMinimumHeight(60)
            t.verticalHeader().setMinimumSectionSize(24)
            t.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
            t.setFocusPolicy(Qt.StrongFocus)

    def panel(self, layout, key, title, link, weight):
        body = card(layout, pad=(16, 10, 16, 10), gap=4, weight=weight)
        self.panels[key] = body.parentWidget()
        bar = box(gap=6)
        bar.addWidget(label(title, 16, INK, True))
        bar.addStretch()
        b = action(bar, link + "  ›", None, lambda: self.host.open_feature(key), "flat")
        b.setStyleSheet("QPushButton:enabled{color:#315cd1;}")
        b.setFixedHeight(30)
        self.more[key] = b
        body.addLayout(bar)
        return body

    def open_stat(self, key):
        h = self.host
        if key == "workbench":
            self.open_workbench()
        elif h.open_feature(key) and key == "library":
            h.go(h.current)

    def open_workbench(self, key=""):
        if self.host.navigate(12):
            w = self.host.workbench
            w.filters.button(0).setChecked(True)
            w.search.clear()
            w.render(key)
            if key and w.selected() == key:
                w.t.scrollToItem(w.t.currentItem())
            return True
        return False

    def add_project(self):
        if self.open_workbench():
            self.host.workbench.add()

    def choose_project(self, i, *_):
        if 0 <= i < len(self.project_keys):
            self.open_workbench(self.project_keys[i])

    def choose_history(self, i, *_):
        if not 0 <= i < len(self.history_ids):
            return
        h = self.host
        h.open_feature("history", record_id=self.history_ids[i])

    def open_issues(self, kind):
        if self.host.navigate(DIAGNOSTICS):
            self.host.diagnostics.category.setCurrentIndex(kind + 1)

    def load_projects(self, items, active):
        self.project_keys = sorted(reversed(items), key=lambda k: -items[k]["opened"])[:4]
        t = self.projects
        t.setVisible(bool(self.project_keys))
        self.no_projects.setVisible(not self.project_keys)
        t.setRowCount(len(self.project_keys))
        for i, k in enumerate(self.project_keys):
            r = items[k]
            cell = put(t, i, 0, "  " + r["name"])
            cell.setToolTip(r["root"])
            cell.setIcon(icon("star", "#d79b18") if r["favorite"] else icon("folder-outline", BLUE))
            state = "当前项目" if active == k else "已绑定" if r["exe"] else "待绑环境"
            put(t, i, 1, state, GREEN if r["exe"] else ORANGE).setToolTip(
                r["exe"] or "未绑定解释器"
            )
            stamp = (
                datetime.fromtimestamp(r["opened"]).strftime("%m-%d  %H:%M")
                if r["opened"]
                else "尚未打开"
            )
            put(t, i, 2, stamp, MUTED)

    def load_history(self):
        h = self.host
        rows = h.store.recent() if h.shown("history") and h.enabled("history") else []
        self.history_ids = [r[0] for r in rows]
        t = self.history
        t.setVisible(bool(rows))
        self.no_history.setVisible(not rows)
        t.setRowCount(len(rows))
        for i, (_, stamp, name, status, exe) in enumerate(rows):
            good = status in ("成功", "完成")
            color = GREEN if good else ORANGE
            cell = put(t, i, 0, "  " + name)
            cell.setIcon(icon("check-circle-outline" if good else "alert-circle-outline", color))
            path = Path(exe)
            env = (
                path.parent.parent.name
                if path.parent.name.lower() == "scripts"
                else path.parent.name
            )
            put(t, i, 1, env or path.name or "—", MUTED).setToolTip(exe)
            put(t, i, 2, status, color)
            put(t, i, 3, stamp, MUTED)

    def refresh_catalog(self, busy):
        mgr = self.host.plugins
        specs = [mgr.by_key[f.key] for f in self.host.catalog if f.key in mgr.by_key]
        state = [(s.id, s.digest, mgr.status(s)[0]) for s in specs]
        self.catalog.setEnabled(not busy)
        if self.catalog_state == state:
            return
        self.catalog_state = state
        self.catalog_terms = [
            f"{s.name} {s.group} {s.description} {s.id}".casefold() for s in specs
        ]
        t = self.catalog
        t.setRowCount(0)
        t.setRowCount(len(specs))
        for i, s in enumerate(specs):
            item = put(t, i, 0, "  " + s.name)
            item.setIcon(icon(s.icon, BLUE))
            put(t, i, 1, s.group, MUTED)
            put(t, i, 2, s.description, MUTED)
            wrap = QWidget()
            can_enable = s.builtin and not s.compatibility() and s.id in mgr.disabled
            b = button("启用" if can_enable else "管理", role="soft" if can_enable else "flat")
            b.setEnabled(not mgr.safe)
            b.setAccessibleName(b.text() + s.name)
            b.clicked.connect(lambda _, pid=s.id: self.manage_plugin(pid))
            box(wrap, pad=(10, 6, 10, 6)).addWidget(b)
            t.setCellWidget(i, 3, wrap)
        self.filter_catalog()

    def filter_catalog(self):
        text = self.plugin_search.text().strip().casefold()
        count = 0
        for i, terms in enumerate(self.catalog_terms):
            match = text in terms
            self.catalog.setRowHidden(i, not match)
            count += match
        self.catalog.setVisible(bool(count))
        self.no_matches.setVisible(not count)
        self.summary.setText(
            "安全模式下暂停插件"
            if self.host.plugins.safe
            else f"匹配 {count} 项"
            if text
            else f"共 {count} 项    ·    按需启用"
        )

    def manage_plugin(self, pid):
        h = self.host
        mgr = h.plugins
        s = mgr.specs.get(pid)
        if s and s.builtin and pid in mgr.disabled and not s.compatibility():
            h.preferences.plugin_center.perform(lambda: mgr.toggle(s, True))
            if mgr.available(s) and h.shown(s.key):
                return
        if h.show_plugins():
            center = h.preferences.plugin_center
            center.search.clear()
            center.refresh(pid)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.projects.verticalHeader().setDefaultSectionSize(
            max(27, min(52, (self.height() - 345) // 8))
        )
        self.history.verticalHeader().setDefaultSectionSize(
            max(24, min(46, (self.height() - 342) // 9))
        )

    def refresh(self):
        h = self.host
        loaded = bool(h.data)
        busy = bool(h.job or h.background)
        self.pick.setVisible(not loaded and not busy)
        self.pick.setEnabled(not busy)
        self.reload.setEnabled(not busy and bool(h.env.count()))
        if loaded:
            pip = h.packages.get("pip", {}).get("version", "未安装")
            self.subtitle.setText(h.env.currentText().strip() + "    ·    pip " + pip)
        else:
            self.subtitle.setText(
                "正在查找 Python 解释器…"
                if getattr(h, "discovery", None)
                else "正在读取本地依赖…"
                if h.job
                else "请在顶部选择有效的 Python 解释器。"
            )
        self.subtitle.setToolTip(h.env.currentData() or "")
        counts = (
            Counter(row[0] for row in findings(h.data, h.locks))
            if h.enabled("diagnostics")
            else Counter()
        )
        workbench = h.loaded_page("workbench")
        items = {}
        if h.shown("workbench") and h.enabled("workbench"):
            items = (
                workbench.items
                if workbench is not None
                else h.prefs.read("workbench", "projects", {})
            )
        values = {
            "library": len(h.packages) if loaded else "—",
            "environments": h.env.count(),
            "workbench": len(items),
            "diagnostics": sum(counts.values()) if loaded else "—",
        }
        for key, b in self.stats.items():
            b.setVisible(h.shown(key))
            b.setEnabled(key in h.by_key and h.page_available(h.by_key[key].page))
            b.value.setText(str(values[key]) if h.enabled(key) else "—")
        for key, b in self.quick.items():
            b.setVisible(h.shown(key))
            b.setEnabled(
                h.local.isEnabled()
                if key == "import"
                else key in h.by_key and h.page_available(h.by_key[key].page)
            )
        visible = {k for k in self.panels if h.shown(k) and h.enabled(k)}
        for key, panel in self.panels.items():
            panel.setVisible(key in visible)
            panel.setEnabled(key in visible and h.page_available(h.by_key[key].page))
        self.empty.setVisible(not visible)
        if not visible:
            self.refresh_catalog(busy)
        self.middle.setVisible(bool(visible - {"history"}))
        if "workbench" in visible:
            self.load_projects(items, workbench.active if workbench is not None else "")
        self.load_history()
        self.ring.counts = [counts[i] for i in range(len(KINDS))] if loaded else None
        self.ring.setAccessibleName("待处理 " + str(sum(counts.values())) if loaded else "待扫描")
        self.ring.update()
        for i, number in enumerate(self.counts):
            number.setText(str(counts[i]) if loaded else "—")


class Diagnostics(Page):
    def __init__(self, host):
        super().__init__(
            host,
            "环境检查",
            "根据当前环境的本地元数据核对依赖声明和版本锁。每条不满足的声明单独计数。",
        )
        self.rescan = action(self.heading, "刷新环境", "refresh", host.scan, "primary")
        body = card(self.v, weight=1)
        bar = box(gap=10)
        self.summary = label("", 14, INK, True)
        bar.addWidget(self.summary, 1)
        self.category = QComboBox()
        self.category.addItems(["全部类型", *KINDS])
        self.category.setFixedWidth(150)
        self.category.currentIndexChanged.connect(self.render)
        bar.addWidget(self.category)
        body.addLayout(bar)
        self.t = table(
            ["类型", "声明方 / 锁定包", "依赖要求或提示", "当前状态"], [132, 198, 0, 150]
        )
        self.t.cellDoubleClicked.connect(lambda *_: self.details())
        self.t.currentCellChanged.connect(self.selection)
        body.addWidget(self.t, 1)
        self.none = label("", 14, MUTED)
        self.none.setAlignment(Qt.AlignCenter)
        body.addWidget(self.none, 1)
        foot = box(gap=8)
        self.detail = label("", 13, MUTED)
        self.detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        foot.addWidget(self.detail, 1)
        self.view = action(foot, "查看包详情", "package-variant-closed", self.details, "soft")
        body.addLayout(foot)
        self.rows = []
        self.all_rows = []

    def refresh(self):
        h = self.host
        self.all_rows = findings(h.data, h.locks)
        self.rescan.setEnabled(h.refresh.isEnabled())
        self.render()

    def render(self, *_):
        h = self.host
        kind = self.category.currentIndex() - 1
        self.rows = [r for r in self.all_rows if kind < 0 or r[0] == kind]
        self.summary.setText(
            f"可见依赖 {len(h.packages)}    ·    待处理 {len(self.all_rows)}    ·    当前筛选 {len(self.rows)}"
            if h.data
            else "尚无扫描结果"
        )
        t = self.t
        t.setRowCount(len(self.rows))
        for i, (n, owner, req, reason) in enumerate(self.rows):
            put(t, i, 0, KINDS[n], ORANGE)
            put(t, i, 1, owner or "—")
            put(t, i, 2, req, BLUE)
            put(t, i, 3, reason, MUTED)
        t.setVisible(bool(self.rows))
        self.none.setVisible(not self.rows)
        self.none.setText(
            ("正在读取环境…" if h.job else "请先选择有效的 Python 解释器。")
            if not h.data
            else "该分类暂无异常。"
            if kind >= 0
            else "本次扫描未发现依赖异常。"
        )
        if self.rows:
            t.setCurrentCell(0, 0)
        self.selection()

    def selection(self, *_):
        i = self.t.currentRow()
        row = self.rows[i] if 0 <= i < len(self.rows) else None
        self.view.setEnabled(
            bool(row and row[1] in self.host.packages) and self.host.enabled("library")
        )
        text = "  ·  ".join(row[2:]) if row else self.host.env.currentData() or ""
        self.detail.setText(text)
        self.detail.setToolTip(text)

    def details(self):
        if self.view.isEnabled() and self.host.navigate(0):
            self.host.go(self.rows[self.t.currentRow()][1])
