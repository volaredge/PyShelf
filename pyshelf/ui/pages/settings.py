"""Local settings and explicit software source diagnostics."""

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QTabWidget,
    QWidget,
)

from pyshelf.data.preferences import DEFAULTS
from pyshelf.services import core, sources
from pyshelf.ui.dialogs.about import AboutDialog
from pyshelf.ui.pages.menu import MenuSettings
from pyshelf.ui.pages.plugins import PluginCenter
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, box, label
from pyshelf.ui.widgets import Page, action, card, put, table


class Settings(Page):
    def __init__(self, host):
        super().__init__(host, "设置中心", "管理本机设置、软件源、版本锁定、菜单入口和插件。")
        self.about = action(
            self.heading, "关于 PyShelf", "information-outline", self.show_about, "soft"
        )
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            "QTabWidget::pane{border:0;} QTabBar::tab{padding:10px 14px;background:#edf1f9;color:#3e5573;} QTabBar::tab:selected{background:white;color:#2555d6;font-weight:600;}"
        )
        self.v.addWidget(self.tabs, 1)
        basic = QWidget()
        self.tabs.addTab(basic, "常规与性能")
        outer = box(basic, True, gap=10)
        columns = box(gap=12)
        outer.addLayout(columns, 1)
        v = card(columns, weight=6, pad=17, gap=9)
        v.addWidget(label("默认目录", 16, INK, True))
        self.fields = {}
        for key, name in [
            ("repository", "离线仓库"),
            ("downloadDir", "离线下载"),
            ("venvParent", "新建环境"),
        ]:
            v.addWidget(label(name, 13, MUTED))
            bar = box(gap=8)
            w = QLineEdit()
            w.setAccessibleName(name + "目录")
            w.setPlaceholderText("使用时选择目录")
            w.setClearButtonEnabled(True)
            w.textChanged.connect(w.setToolTip)
            self.fields[key] = w
            bar.addWidget(w, 1)
            action(bar, "浏览", "folder-open-outline", lambda edit=w: self.pick(edit))
            v.addLayout(bar)
        v.addSpacing(6)
        v.addWidget(label("启动与显示", 16, INK, True))
        for key, name in [("restore", "启动时恢复上次环境"), ("compact", "始终收起侧边栏文字")]:
            w = QCheckBox(name)
            v.addWidget(w)
            self.fields[key] = w
        v.addStretch()
        perf = card(columns, weight=5, pad=17, gap=10)
        for title, fields in [
            (
                "任务并发",
                [
                    ("workers", "同时运行的后台任务", 1, 4, " 项"),
                    ("queries", "更新查询并行数上限", 1, 8, " 个"),
                    ("hashers", "离线校验线程数", 1, 8, " 个"),
                ],
            ),
            (
                "网络请求",
                [
                    ("timeout", "连接超时", 3, 90, " 秒"),
                    ("retries", "联网失败重试次数", 0, 5, " 次"),
                ],
            ),
        ]:
            perf.addWidget(label(title, 16, INK, True))
            for key, name, low, high, suffix in fields:
                row = box(gap=12)
                row.addWidget(label(name, 13, MUTED), 1)
                spin = QSpinBox()
                spin.setRange(low, high)
                spin.setAccessibleName(name)
                spin.setSuffix(suffix)
                spin.setFixedWidth(106)
                self.fields[key] = spin
                row.addWidget(spin)
                perf.addLayout(row)
            perf.addSpacing(2)
        tip = label("网络不稳定时，可降低更新查询并行数或延长连接超时。", 12, MUTED)
        tip.setWordWrap(True)
        perf.addWidget(tip)
        perf.addStretch()
        bar = box(gap=8)
        self.note = label("新设置对之后提交的任务生效。", 12, MUTED)
        bar.addWidget(self.note, 1)
        action(bar, "恢复默认", None, lambda: self.load(DEFAULTS), "flat")
        action(bar, "保存设置", "content-save-outline", self.save, "primary")
        outer.addLayout(bar)
        self.network = Network(host)
        self.tabs.addTab(self.network, "软件源与连接诊断")
        self.rules = QWidget()
        self.tabs.addTab(self.rules, "版本锁定")
        section = card(box(self.rules, True), weight=1)
        self.scope = label("", 13, INK, True)
        self.scope.setWordWrap(True)
        section.addWidget(self.scope)
        self.locks = table(["包名称", "约束", "已装版本", "状态"], [0, 210, 136, 135])
        section.addWidget(self.locks, 1)
        actions = box(gap=8)
        actions.addWidget(label("规则按解释器路径保存，外部工具的变更不受此处限制。", 12, MUTED))
        actions.addStretch()
        host.bind_feature(
            action(actions, "在详情中查看", "package-variant-closed", self.view_lock), "library"
        )
        action(actions, "解除锁定", "lock-open-outline", self.unlock, "soft")
        section.addLayout(actions)
        self.menu = MenuSettings(host)
        self.tabs.addTab(self.menu, "功能控制")
        self.security = QWidget()
        self.tabs.addTab(self.security, "网络与安全")
        policy = card(box(self.security, True), weight=1, pad=20, gap=14)
        self.offline = QCheckBox("完全离线模式")
        self.offline.setChecked(core.offline_only)
        self.offline.toggled.connect(self.toggle_offline)
        policy.addWidget(self.offline)
        self.policy_note = label("", 13, BLUE, True)
        self.policy_note.setWordWrap(True)
        policy.addWidget(self.policy_note)
        for title, detail in [
            (
                "保留本地操作",
                "项目检查、生成修复清单、静态分析、虚拟环境、已登记的本地 wheel 和 ZIP 导入仍可使用。",
            ),
            (
                "暂停联网功能",
                "禁用软件源与测速、检查更新、在线安装与升级、下载及联网补齐。等待中的联网任务将取消，恢复常规模式后需手动重试。",
            ),
            (
                "适用范围",
                "此模式约束 PyShelf 自身的网络操作。请使用本机文件和可信解释器。系统共享盘、其他程序及第三方启动代码由系统网络策略管理。",
            ),
        ]:
            policy.addWidget(label(title, 14, INK, True))
            text = label(detail, 13, MUTED)
            text.setWordWrap(True)
            policy.addWidget(text)
        policy.addStretch()
        self.plugin_center = PluginCenter(host)
        self.tabs.addTab(self.plugin_center, "插件管理")
        self.tabs.currentChanged.connect(
            lambda *_: (
                self.plugin_center.refresh()
                if self.tabs.currentWidget() is self.plugin_center
                else None
            )
        )
        self.policy_status()
        self.load(host.prefs.values)

    def show_about(self):
        dialog = AboutDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def policy_status(self):
        self.policy_note.setText(
            "已启用，重启后仍保持离线。"
            if core.offline_only
            else "常规模式 · 开关立即生效并单独保存。"
        )

    def toggle_offline(self, enabled):
        if not self.host.set_offline(enabled):
            self.offline.blockSignals(True)
            self.offline.setChecked(core.offline_only)
            self.offline.blockSignals(False)
            self.policy_note.setText(self.host.status.text())
            return
        self.policy_status()

    def refresh(self):
        self.load(self.host.prefs.values)
        self.network.render()
        self.render_locks()
        self.plugin_center.refresh()

    def render_locks(self):
        from pyshelf.services.policy import violation

        h = self.host
        self.scope.setText(
            f"{len(h.locks)} 条锁定规则   ·   " + (h.env.currentData() or "未选择环境")
        )
        self.locks.setRowCount(len(h.locks))
        for i, (name, rule) in enumerate(sorted(h.locks.items())):
            v = h.packages.get(name, {}).get("version")
            put(self.locks, i, 0, name)
            put(self.locks, i, 1, rule, BLUE)
            put(self.locks, i, 2, v or "—", MUTED)
            status = "未安装" if not v else "不符合" if violation(h.locks, name, v) else "符合"
            put(self.locks, i, 3, status, GREEN if status == "符合" else ORANGE)
        if h.locks:
            self.locks.setCurrentCell(0, 0)

    def view_lock(self):
        i = self.locks.currentRow()
        if i < 0:
            return
        key = self.locks.item(i, 0).text()
        if key in self.host.packages:
            if self.host.navigate(0):
                self.host.go(key)
        else:
            self.host.tell("当前环境未安装此包。")

    def unlock(self):
        from pyshelf.services.policy import identity

        h = self.host
        i = self.locks.currentRow()
        if not h.permit("rules") or i < 0 or h.job or h.background:
            return
        key = self.locks.item(i, 0).text()
        if (
            QMessageBox.question(
                self,
                "解除版本锁定",
                f"解除 {key} 的版本约束？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        rules = h.locks.copy()
        rules.pop(key, None)
        h.prefs.save("locks", identity(h.env.currentData()), rules)
        h.locks = rules
        h.fill(h.current)
        h.sync()
        self.render_locks()

    def pick(self, edit):
        folder = QFileDialog.getExistingDirectory(self, "选择默认目录", edit.text())
        if folder:
            edit.setText(folder)

    def load(self, options):
        for key, w in self.fields.items():
            if isinstance(w, QCheckBox):
                w.setChecked(options[key])
            elif isinstance(w, QSpinBox):
                w.setValue(options[key])
            else:
                w.setText(options[key])
        self.note.setText("离开本页前请保存更改。")

    def save(self):
        values = {}
        for key, w in self.fields.items():
            if isinstance(w, QCheckBox):
                value = w.isChecked()
            elif isinstance(w, QSpinBox):
                value = w.value()
            else:
                value = w.text().strip()
                if value and (not Path(value).is_absolute() or not Path(value).is_dir()):
                    self.note.setText("请填写可访问的绝对目录路径。")
                    return
            values[key] = value
        for k, v in values.items():
            self.host.settings.setValue(k, v)
        self.host.prefs.values.update(values)
        if self.host.data:
            self.host.data["options"] = self.host.prefs.options()
        self.host.layout_rail()
        self.host.tasks.schedule()
        self.note.setText("设置已保存，后续任务使用新配置。")


class Network(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.results = {}
        v = card(box(self, True), weight=1)
        self.title = label("", 14, BLUE, True)
        v.addWidget(self.title)
        bar = box(gap=10)
        self.name = QLineEdit()
        self.name.setPlaceholderText("自定义名称")
        self.name.setMaximumWidth(172)
        bar.addWidget(self.name)
        self.url = QLineEdit()
        self.url.setPlaceholderText("HTTP 或 HTTPS 索引地址，以 /simple/ 结尾")
        self.url.setToolTip("Nexus 示例  http://nexus:8081/repository/pypi-group/simple/")
        self.url.textChanged.connect(self.update_hint)
        bar.addWidget(self.url, 1)
        action(bar, "保存自定义源", "plus", self.save)
        v.addLayout(bar)
        self.hint = label("", 12, MUTED)
        self.hint.setWordWrap(True)
        self.update_hint()
        v.addWidget(self.hint)
        self.t = table(["名称", "协议", "索引地址", "响应耗时", "连接诊断"], [132, 84, 0, 95, 188])
        self.t.cellDoubleClicked.connect(self.edit)
        v.addWidget(self.t, 1)
        self.package = QLineEdit("pip")
        self.package.setMaximumWidth(136)
        self.package.setPlaceholderText("测试包名")
        bar = box(gap=7)
        bar.addWidget(self.package)
        action(bar, "检测所选", "timer-outline", lambda: self.test(False))
        action(bar, "全部测速", "speedometer", lambda: self.test(True))
        bar.addStretch()
        action(bar, "移除自定义源", "trash-can-outline", self.remove, "flat")
        action(bar, "使用所选源", "check", self.use, "primary")
        v.addLayout(bar)
        info = label(
            "仅在手动检测时发送测试包名。检测内部包请用「检测所选」，避免向公共源发送包名。双击自定义源可编辑。",
            12,
            MUTED,
        )
        info.setWordWrap(True)
        v.addWidget(info)
        self.render()

    def update_hint(self, *_):
        insecure = self.url.text().strip().lower().startswith("http://")
        self.hint.setStyleSheet("color:" + (ORANGE if insecure else MUTED))
        self.hint.setText(
            "HTTP 明文传输，仅用于可信内网。不要填写账号、密码或令牌。"
            if insecure
            else "推荐 HTTPS。内网 Nexus 示例  http://nexus:8081/repository/pypi-group/simple/"
        )

    def render(self):
        self.title.setText("当前软件源  ·  " + self.host.source_label())
        self.rows = [(k, v) for k, v in (core.INDEXES | self.host.prefs.sources).items() if v]
        self.t.setRowCount(len(self.rows))
        for i, (name, url) in enumerate(self.rows):
            put(self.t, i, 0, name, BLUE if self.host.index == url else INK)
            insecure = url.lower().startswith("http://")
            put(self.t, i, 1, "HTTP" if insecure else "HTTPS", ORANGE if insecure else GREEN)
            put(self.t, i, 2, url, MUTED)
            ms, status = self.results.get(url, (None, "尚未检测"))
            put(self.t, i, 3, f"{ms} ms" if ms is not None else "—", MUTED)
            put(
                self.t, i, 4, status, GREEN if status == "可用" else MUTED if ms is None else ORANGE
            )
        if self.t.currentRow() < 0 and self.rows:
            self.t.setCurrentCell(0, 0)

    def edit(self, i, *_):
        name, url = self.rows[i]
        if name in self.host.prefs.sources:
            self.name.setText(name)
            self.url.setText(url)

    def save(self):
        name = self.name.text().strip()
        try:
            url = core.validate_index(self.url.text().strip())
            if not url or not name or name in core.INDEXES or name == core.CUSTOM_INDEX:
                raise ValueError("请填写未被内置源占用的名称和有效的 HTTP 或 HTTPS 地址。")
            if (
                name in self.host.prefs.sources
                and QMessageBox.question(
                    self,
                    "修改软件源",
                    "替换同名软件源的地址？",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            was_active = self.host.prefs.sources.get(name) == self.host.index
            self.host.prefs.sources[name] = url
            self.host.prefs.save("sources", "all", self.host.prefs.sources)
            self.host.source.setText("软件源  ·  " + self.host.source_label())
            self.name.clear()
            self.url.clear()
            self.render()
            self.t.setCurrentCell(self.rows.index((name, url)), 0)
            if was_active and self.host.index != url:
                self.title.setText("已保存新地址，当前仍使用原地址。点击「使用所选源」切换。")
        except ValueError as exc:
            QMessageBox.warning(self, "地址无效", str(exc))

    def remove(self):
        if self.t.currentRow() < 0:
            return
        name, url = self.rows[self.t.currentRow()]
        if name not in self.host.prefs.sources or url == self.host.index:
            self.title.setText("内置源和正在使用的源不能移除。")
            return
        del self.host.prefs.sources[name]
        self.host.prefs.save("sources", "all", self.host.prefs.sources)
        self.render()

    def use(self):
        if self.t.currentRow() >= 0:
            self.host.apply_source(self.rows[self.t.currentRow()][1])
            self.render()

    def test(self, all_sources):
        if not self.host.permit("source"):
            return
        if self.t.currentRow() < 0:
            return
        urls = [url for _, url in self.rows] if all_sources else [self.rows[self.t.currentRow()][1]]
        try:
            package = core.canonicalize_name(self.package.text().strip(), validate=True)
        except ValueError:
            self.title.setText("请输入有效的测试包名。")
            return
        if (
            all_sources
            and QMessageBox.question(
                self,
                "确认测速",
                f"将向以下各源查询 {package}，请勿使用内部包名。\n" + "\n".join(urls),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        timeout = self.host.prefs.values["timeout"]

        def ready(answer, entry):
            for url, ms, status in answer:
                self.results[url] = (ms, status)
            self.render()
            self.title.setText(f"测试包 {package}  ·  已检测 {len(answer)} 个源")

        self.title.setText(self.host.tasks.submission_note("测速"))
        self.host.tasks.submit(
            "软件源测速",
            lambda log, stop: sources.diagnose(urls, package, timeout, log, stop),
            ready,
            "sources",
            requires=("source",),
        )
