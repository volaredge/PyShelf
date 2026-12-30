"""Package table, filters, dependency details and actions."""

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHeaderView,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableView,
    QWidget,
)

from pyshelf.ui.dialogs.packages import remove_package
from pyshelf.ui.pages.package_model import PackageModel
from pyshelf.ui.style import (
    BLUE,
    GREEN,
    INK,
    MUTED,
    ORANGE,
    Stat,
    box,
    button,
    icon,
    label,
    tile,
)


def panel():
    w = QFrame()
    w.setObjectName("panel")
    return w


def rule():
    w = QFrame()
    w.setObjectName("rule")
    w.setFixedHeight(1)
    return w


class PackageViewMixin:
    """Package view attached to the main window."""

    def build_library(self, body):
        cards = box(gap=14)
        self.group = QButtonGroup(self)
        self.stats = []
        for i, (title, glyph) in enumerate(
            [
                ("已安装", "package-variant-closed"),
                ("可升级", "arrow-up-circle-outline"),
                ("依赖异常", "alert-circle-outline"),
                ("已锁定", "lock-outline"),
            ]
        ):
            card = Stat(title, glyph, i)
            self.stats.append(card)
            cards.addWidget(card, 1)
            self.group.addButton(card, i)
        self.stats[0].setChecked(True)
        self.group.idClicked.connect(self.filter_mode)
        body.addLayout(cards)
        tools = box(gap=9)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索包名或简介   Ctrl+F")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("magnify"), QLineEdit.LeadingPosition)
        self.search.setFixedHeight(38)
        self.search.setMinimumWidth(180)
        self.search.textChanged.connect(self.filter_rows)
        tools.addWidget(self.search, 1)
        self.scope = QComboBox()
        self.scope.setFixedSize(151, 38)
        self.scope.addItems(["全部可见", "私有安装", "公共引用"])
        self.scope.setToolTip("筛选当前私有环境中的包来源")
        scope_arrow = QLabel(self.scope)
        scope_arrow.setPixmap(icon("chevron-down").pixmap(17, 17))
        scope_arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
        box(self.scope, pad=(0, 0, 7, 0)).addWidget(scope_arrow, 0, Qt.AlignRight | Qt.AlignVCenter)
        self.scope.currentIndexChanged.connect(self.filter_rows)
        tools.addWidget(self.scope)
        self.refresh = button("重新扫描", "refresh", "flat", "重新读取本地安装信息  F5")
        self.refresh.clicked.connect(self.scan)
        self.export = button("导出清单", "tray-arrow-down", "flat", "导出当前环境全部包及版本")
        self.export.clicked.connect(self.save)
        self.check = button(
            "检查更新", "cloud-search-outline", "", "通过当前 pip 软件源检查可用版本"
        )
        self.check.clicked.connect(self.check_updates)
        self.batch = button(
            "批量升级", "arrow-up-circle-outline", tip="检查更新后，勾选多个包统一预览与升级"
        )
        self.batch.clicked.connect(lambda: self.manage(batch=True))
        self.install = button("安装依赖", "plus", "primary", "输入包名或指定版本，预览后安装")
        self.install.clicked.connect(lambda: self.manage())
        for w in [self.check, self.batch, self.install]:
            w.setFixedHeight(38)
            tools.addWidget(w)
        body.addLayout(tools)
        self.split = split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        split.setOpaqueResize(False)
        split.setStyleSheet("QSplitter::handle:hover {background:#c9d8fa;border-radius:5px;}")
        body.addWidget(split, 1)
        left = panel()
        left.setMinimumWidth(520)
        split.addWidget(left)
        column = box(left, True, (1, 0, 1, 9))
        heading = box(pad=(17, 7, 12, 7), gap=10)
        self.heading = label("全部依赖", 15, INK, True)
        self.count = label("", 12, MUTED)
        heading.addWidget(self.heading)
        heading.addWidget(self.count)
        self.info = label("", 12, MUTED)
        heading.addWidget(self.info)
        heading.addStretch()
        heading.addWidget(self.refresh)
        heading.addWidget(self.export)
        column.addLayout(heading)
        self.table = t = QTableView()
        self.package_model = PackageModel(t)
        t.setModel(self.package_model)
        t.setWordWrap(False)
        self._detail_state = None
        t.setColumnWidth(4, 85)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(43)
        t.setShowGrid(False)
        t.setIconSize(QSize(20, 20))
        t.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        head = t.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        head.setMinimumSectionSize(80)
        for i, width in enumerate([118, 118, 104], 1):
            t.setColumnWidth(i, width)
        head.setDefaultAlignment(Qt.AlignCenter)
        head.setSectionsClickable(True)
        head.setSortIndicatorShown(True)
        head.setSortIndicator(0, Qt.AscendingOrder)
        head.sortIndicatorChanged.connect(self.filter_rows)
        t.selectionModel().currentRowChanged.connect(lambda index, _: self.selected(index.row()))
        column.addWidget(t, 1)
        self.empty = label("", 14, MUTED)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        column.addWidget(self.empty, 1)
        right = panel()
        right.setMinimumWidth(294)
        split.addWidget(right)
        split.setSizes([725, 345])
        split.handle(1).setToolTip("拖动调整列表和详情的宽度")
        split.splitterMoved.connect(
            lambda *_: self.settings.setValue("library/split", split.saveState())
        )
        if self.settings.contains("library/split"):
            split.restoreState(self.settings.value("library/split"))
        details = box(right, True, (1, 0, 1, 9))
        dh = box(pad=(17, 8, 14, 8))
        dh.addWidget(label("依赖详情", 15, INK, True))
        dh.addStretch()
        self.copy = button("复制版本", "content-copy", "flat", "复制 包名==版本")
        self.copy.clicked.connect(self.copy_version)
        dh.addWidget(self.copy)
        details.addLayout(dh)
        details.addWidget(rule())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        details.addWidget(self.scroll, 1)

    def filter_mode(self, mode):
        self.mode = mode
        self.stats[mode].setChecked(True)
        self.filter_rows()

    def fill(self, focus=""):
        t = self.table
        private = bool(self.data.get("venv"))
        shared = sum(p.get("inherited", False) for p in self.packages.values())
        self.scope.setVisible(private)
        self.scope.blockSignals(True)
        for index, (name, n) in enumerate(
            [
                ("全部可见", len(self.packages)),
                ("私有安装", len(self.packages) - shared),
                ("公共引用", shared),
            ]
        ):
            self.scope.setItemText(index, f"{name}  ({n})")
        if not private:
            self.scope.setCurrentIndex(0)
        self.scope.blockSignals(False)
        t.setColumnHidden(4, not private)
        self.stats[0].setAccessibleName("可见依赖" if private else "已安装")
        self.stats[0].caption.setText("可见依赖" if private else "已安装")
        nums = self.package_model.prepare(self.packages, self.locks, self.allowed)
        self.upgrade_count = nums[1]
        for i, card in enumerate(self.stats):
            card.value.setText(
                "—" if not self.data or (i == 1 and not self.checked) else str(nums[i])
            )
        self.info.setText(
            ("部分结果" if self.partial else "已检查更新") if self.checked else "尚未检查更新"
        )
        self.current = focus
        self.filter_rows()

    def filter_rows(self, *args):
        term = self.search.text().casefold().strip()
        self.heading.setText(["全部依赖", "可升级", "依赖异常", "已锁定"][self.mode])
        t = self.table
        head = t.horizontalHeader()
        model = self.package_model
        selection = t.selectionModel()
        selection.blockSignals(True)
        try:
            model.filter(
                term,
                self.mode,
                self.scope.currentIndex(),
                head.sortIndicatorSection(),
                head.sortIndicatorOrder() == Qt.DescendingOrder,
            )
            visible = model.keys
            target = -1
            if visible:
                try:
                    target = visible.index(self.current)
                except ValueError:
                    target = 0
                if t.currentIndex().row() != target:
                    t.selectRow(target)
        finally:
            selection.blockSignals(False)
        self.count.setText(f"{len(visible)} 个包")
        self.empty.setVisible(not visible)
        t.setVisible(bool(visible))
        if not visible:
            text = (
                "没有匹配的包"
                if term
                else [
                    "此环境没有可显示的包",
                    "未发现可升级的包",
                    "未发现依赖异常",
                    "暂无锁定的依赖，可在右侧详情中设置",
                ][self.mode]
            )
            if self.mode == 1 and not self.checked:
                text = "点击「检查更新」获取可用版本"
            elif self.mode == 1 and self.partial:
                text = "检查结果不完整，请查看操作记录"
            if self.scope.currentIndex() and self.mode == 0:
                text = "没有符合条件的包"
                if self.scope.currentIndex() == 2 and not term and not self.data.get("shared"):
                    text = "当前环境完全隔离。可在「虚拟环境」中启用公共引用。"
            if not self.data:
                text = "正在读取本地依赖…" if self.job else "请选择有效的 Python 解释器"
            self.empty.setText(text)
        self.selected(target)

    def selected(self, row):
        keys = self.package_model.keys
        self.current = keys[row] if 0 <= row < len(keys) else ""
        self.draw_details()

    def go(self, key):
        self.current = key
        self.scope.blockSignals(True)
        self.scope.setCurrentIndex(0)
        self.scope.blockSignals(False)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.filter_mode(0)
        self.table.scrollTo(self.table.currentIndex(), QAbstractItemView.PositionAtCenter)

    def draw_details(self):
        if self.stack.currentIndex() != 0:
            return
        state = (
            self.package_model.revision,
            self.current,
            bool(self.job or self.background),
            self.enabled("rules"),
            self.shown("rules"),
            self.enabled("online"),
            self.checked,
        )
        if state == self._detail_state:
            return
        self._detail_state = state
        widget = QWidget()
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        v = box(widget, True, (17, 16, 17, 12), 9)
        p = self.packages.get(self.current)
        self.copy.setEnabled(bool(p))
        if not p:
            blank = label("选择一个包查看详情", 13, MUTED)
            blank.setAlignment(Qt.AlignCenter)
            v.addWidget(blank)
            self.scroll.setWidget(widget)
            return
        title = box(gap=11)
        title.addWidget(tile("package-variant-closed", sum(map(ord, p["key"])) % 5, 46))
        names = box(vertical=True, gap=3)
        name = label(p["name"], 18, INK, True)
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name.setWordWrap(True)
        name.setToolTip(p["name"])
        name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        names.addWidget(name)
        version = label(
            "v" + p["version"] + ("   →   " + p["latest"] if p["latest"] else ""),
            13,
            GREEN if p["latest"] else MUTED,
        )
        version.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        version.setWordWrap(True)
        version.setToolTip(version.text())
        names.addWidget(version)
        title.addLayout(names, 1)
        v.addLayout(title)

        def paragraph(text, color=MUTED):
            w = label(text, 12, color)
            w.setWordWrap(True)
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            v.addWidget(w)

        if p.get("inherited"):
            paragraph(
                "引用" + p["origin"] + "包  ·  不占用私有安装空间。指定其他版本时会安装私有副本。",
                GREEN,
            )
        elif p.get("fallback"):
            paragraph(
                "私有安装  ·  已覆盖公共版本 " + p["fallback"] + "，移除私有版本后恢复引用。", BLUE
            )
        elif self.data.get("venv"):
            paragraph("私有安装  ·  仅当前环境使用", BLUE)
        paragraph(p["summary"] or "此包未提供简介。")
        actions = box(gap=7)
        rule_text = self.locks.get(p["key"])
        locations = box(gap=7)
        impact = None
        if not self.data.get("venv"):
            impact = button(
                "影响分析", "source-branch", "flat", "模拟升级或卸载，检查已知的共享环境"
            )
            impact.clicked.connect(self.review_impact)
            impact.setEnabled(not self.job and not self.background)

        can = self.allowed(p)
        upgrade = button(
            "升级此包" if can else "暂无升级" if self.checked else "升级此包",
            "arrow-up-bold-circle-outline",
            "primary" if can else "soft",
        )
        upgrade.setEnabled(can and not self.job and not self.background)
        upgrade.setToolTip(
            "升级到检查时发现的版本" if can else "检查更新后，可升级的包会启用此按钮"
        )
        upgrade.clicked.connect(self.confirm_upgrade)
        folder = button("安装目录", "folder-outline", tip=p["path"])
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(p["path"])))
        actions.addWidget(upgrade, 1)
        if impact is not None:
            locations.addWidget(impact, 1)
        locations.addWidget(folder, 1)
        more = box(gap=8)
        switch = button("指定版本", "tag-outline", "flat", "输入目标版本，预览后升级或降级")
        switch.setEnabled(
            self.enabled("online")
            and not self.job
            and not self.background
            and "pip" in self.packages
            and not p["source"]
        )
        switch.clicked.connect(lambda: self.manage(initial=p["name"] + "==" + p["version"]))
        actions.addWidget(switch, 1)
        v.addLayout(actions)
        v.addLayout(locations)
        if self.shown("rules"):
            lock = button(
                "锁定规则  " + rule_text if rule_text else "锁定版本",
                "lock-outline",
                "soft" if rule_text else "flat",
            )
            lock.setEnabled(self.enabled("rules") and not self.job and not self.background)
            lock.clicked.connect(self.edit_rule)
            lock.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            lock.setToolTip(rule_text or "固定版本、限制大版本或忽略更新")
            more.addWidget(lock, 1)
        elif rule_text:
            more.addWidget(label("已锁定  " + rule_text, 12, BLUE), 1)
        else:
            more.addStretch()
        remove = button(
            "卸载",
            "trash-can-outline",
            "flat",
            "查看影响后卸载此包" if p["key"] != "pip" else "保留 pip 以管理当前环境",
        )
        remove.setEnabled(
            not self.job
            and not self.background
            and not rule_text
            and "pip" in self.packages
            and p["key"] != "pip"
            and not p.get("inherited")
        )
        if p.get("inherited"):
            remove.setText("公共包只读")
            remove.setToolTip("请切换到公共环境管理公共版本。")
        remove.setIcon(icon("trash-can-outline", "#bf4b4b"))
        remove.setStyleSheet(
            "QPushButton:enabled{color:#bd4444;} QPushButton:hover{background:#ffefef;}"
        )
        remove.clicked.connect(lambda: remove_package(self))
        more.addWidget(remove)
        v.addLayout(more)
        if p["source"]:
            paragraph("由本地路径、URL 或可编辑项目安装，请从原来源更新。", ORANGE)
        for issue in p["issues"]:
            paragraph("⚠  " + issue, ORANGE)
        for heading, rows in [
            ("直接依赖", p["deps"]),
            ("被以下包依赖", [(k, self.packages[k]["name"], "") for k in p["used"]]),
        ]:
            v.addSpacing(4)
            v.addWidget(rule())
            v.addWidget(label(heading + f"  ·  {len(rows)}", 13, INK, True))
            if not rows:
                paragraph("无")
            else:
                links = box(vertical=True, gap=7)
                v.addLayout(links)
                self.add_links(links, sorted(rows))
        v.addStretch()
        self.scroll.setWidget(widget)
        self.scroll.verticalScrollBar().setValue(0)

    def add_links(self, v, rows, start=0):
        for key, desc, err in rows[start : start + 20]:
            exists = key in self.packages
            b = button("", None, "link")
            b.setFixedHeight(30)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.setToolTip(desc + ("  ·  " + err if err else ""))
            b.setEnabled(exists)
            inner = box(b, pad=(9, 0, 9, 0), gap=5)
            title = label(desc, 12, ORANGE if err else "#385682")
            title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            inner.addWidget(title, 1)
            inner.addWidget(
                label(
                    self.packages[key]["version"] + "  ›" if exists else "缺失",
                    12,
                    ORANGE if err else MUTED,
                )
            )
            for w in b.findChildren(QLabel):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
            b.clicked.connect(lambda _, k=key: self.go(k))
            v.addWidget(b)
        remaining = len(rows) - start - 20
        if remaining > 0:
            more = button(f"显示更多（剩余 {remaining} 项）", "chevron-down", "flat")

            def expand():
                v.removeWidget(more)
                more.hide()
                more.deleteLater()
                self.add_links(v, rows, start + 20)

            more.clicked.connect(expand)
            v.addWidget(more)

    def copy_version(self):
        p = self.packages.get(self.current)
        if p:
            text = f"{p['name']}=={p['version']}"
            QApplication.clipboard().setText(text)
            if not self.job:
                self.tell("已复制  " + text)
