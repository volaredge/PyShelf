"""Stable feature keys for per-user menus and their secondary entry points."""

from dataclasses import dataclass

from pyshelf.services import core


@dataclass(frozen=True)
class Feature:
    key: str
    title: str
    icon: str
    group: str
    page: int | None = None


HOME = 13
DIAGNOSTICS = 14
GROUPS = ("项目工作区", "依赖管理", "环境管理", "离线部署", "更多工具")
FEATURES = (
    Feature("home", "首页概览", "view-dashboard-outline", "主导航", HOME),
    Feature("workbench", "项目工作台", "folder-multiple-outline", "项目工作区", 12),
    Feature("projects", "项目分析", "folder-search-outline", "项目工作区", 6),
    Feature("editor", "依赖清单", "file-edit-outline", "项目工作区", 11),
    Feature("templates", "依赖模板", "bookmark-outline", "项目工作区", 8),
    Feature("library", "已安装依赖", "package-variant-closed", "依赖管理", 0),
    Feature("graph", "依赖图谱", "graph-outline", "依赖管理", 1),
    Feature("rules", "版本锁定", "lock-outline", "依赖管理"),
    Feature("diagnostics", "环境检查", "stethoscope", "依赖管理", DIAGNOSTICS),
    Feature("environments", "虚拟环境", "layers-outline", "环境管理", 3),
    Feature("snapshots", "环境快照", "camera-outline", "环境管理", 2),
    Feature("download", "离线下载", "download-outline", "离线部署"),
    Feature("import", "离线导入", "folder-upload-outline", "离线部署"),
    Feature("repository", "离线仓库", "archive-outline", "离线部署", 7),
    Feature("tasks", "任务中心", "playlist-check", "更多工具", 9),
    Feature("storage", "磁盘与缓存", "harddisk", "更多工具", 4),
    Feature("history", "操作历史", "history", "更多工具", 5),
    Feature("settings", "设置中心", "cog-outline", "主导航", 10),
    Feature("source", "软件源与连接诊断", "server-network", "底部与设置页"),
    Feature("logs", "操作记录（本次日志）", "text-box-outline", "底部快捷入口"),
)
PAGES = {f.page: f for f in FEATURES if f.page is not None}
BY_KEY = {f.key: f for f in FEATURES}


def normalize(raw=None):
    """Missing, unknown and invalid settings must not lock the user out."""
    result = {}
    for feature in FEATURES:
        row = raw.get(feature.key) if isinstance(raw, dict) else None
        if not isinstance(row, dict):
            row = {}
        result[feature.key] = dict(
            visible=row.get("visible") is not False,
            enabled=feature.key == "settings" or row.get("enabled") is not False,
        )
    return result


class FeatureControls:
    def enabled(self, key):
        if key == "online":
            return not core.offline_only
        if core.offline_only and key in ("source", "download"):
            return False
        return self.features[key]["enabled"]

    def shown(self, key):
        return self.features[key]["visible"]

    def permit(self, key):
        if self.enabled(key):
            return True
        if core.offline_only and key in ("source", "download", "online"):
            self.tell(core.OFFLINE_MESSAGE)
            return False
        self.tell(f"「{BY_KEY[key].title}」已停用，可在设置中心的功能控制中启用。")
        return False

    def bind_feature(self, widget, *keys):
        """For secondary links with no additional per-page availability conditions."""
        self.feature_links.append((widget, keys))
        widget.setEnabled(all(self.enabled(k) for k in keys))
        return widget

    def page_available(self, index):
        if not self.enabled(PAGES[index].key):
            return False
        if not self.job and not self.background:
            return True
        return index in (9, 0, 1, 5, HOME, DIAGNOSTICS) or bool(
            self.job and self.kind == "updates" and index in (6, 7, 8, 11)
        )

    def apply_features(self, initial=False):
        for widget, key in (
            (self.task_button, "tasks"),
            (self.download, "download"),
            (self.local, "import"),
            (self.source, "source"),
            (self.log_button, "logs"),
        ):
            widget.setVisible(self.shown(key) and not (core.offline_only and key == "download"))
        self.top_rule.setVisible(not self.download.isHidden() or self.shown("import"))
        if not self.enabled("logs"):
            self.log_dialog.hide()
        for widget, keys in self.feature_links:
            widget.setEnabled(all(self.enabled(k) for k in keys))
        self.find_shortcut.setEnabled(self.enabled("library"))
        tabs = self.preferences.tabs
        rules = tabs.indexOf(self.preferences.rules)
        tabs.setTabVisible(rules, self.shown("rules"))
        tabs.setTabEnabled(rules, self.enabled("rules"))
        if tabs.currentIndex() == rules and not self.enabled("rules"):
            tabs.setCurrentIndex(0)
        network = tabs.indexOf(self.preferences.network)
        tabs.setTabVisible(network, self.shown("source"))
        tabs.setTabEnabled(network, self.enabled("source"))
        if not (self.shown("source") and self.enabled("source")) and tabs.currentIndex() == network:
            tabs.setCurrentIndex(0)
        if not self.enabled("download"):
            self.repository.online.setChecked(False)
        if not self.enabled("workbench") and self.workbench.active:
            self.workbench.release()
        self.layout_rail()
        current = PAGES[self.stack.currentIndex()]
        if initial or not self.enabled(current.key):
            target = next(
                (f.page for f in PAGES.values() if self.enabled(f.key) and self.shown(f.key)), 10
            )
            self.navigate(target)
            if target == 10:
                self.preferences.tabs.setCurrentWidget(self.preferences.menu)
        self.sync()
        self.tasks.apply_features()

    def search_library(self):
        if self.navigate(0):
            self.search.setFocus()
            self.search.selectAll()
