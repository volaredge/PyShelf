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
    description: str = ""


HOME = 13
DIAGNOSTICS = 14
GROUPS = ("项目工作区", "依赖管理", "环境管理", "离线部署", "更多工具")
FEATURES = (
    Feature(
        "home",
        "首页",
        "view-dashboard-outline",
        "基础功能",
        HOME,
        "查看当前环境、依赖数量和常用操作，按需启用插件。",
    ),
    Feature(
        "library",
        "已安装依赖",
        "package-variant-closed",
        "基础功能",
        0,
        "搜索已装包，查看版本和依赖关系，安装、升级、卸载或导出清单。",
    ),
    Feature(
        "environments",
        "虚拟环境",
        "layers-outline",
        "基础功能",
        3,
        "创建、登记和切换项目环境，可选择隔离或引用公共环境中的包。",
    ),
    Feature(
        "settings",
        "设置中心",
        "cog-outline",
        "顶部工具栏",
        10,
        "配置软件源、运行参数、完全离线模式、菜单和插件。",
    ),
    Feature(
        "source",
        "软件源与连接诊断",
        "server-network",
        "底部与设置页",
        None,
        "管理 pip 镜像地址，测试延迟并诊断软件源连接。",
    ),
    Feature(
        "logs",
        "操作记录（本次日志）",
        "text-box-outline",
        "底部快捷入口",
        None,
        "查看本次运行的任务进度、操作结果和错误日志。",
    ),
)


def normalize(raw=None, catalog=FEATURES):
    """Missing, unknown and invalid settings must not lock the user out."""
    result = {}
    for feature in catalog:
        row = raw.get(feature.key) if isinstance(raw, dict) else None
        if not isinstance(row, dict):
            row = {}
        result[feature.key] = dict(
            visible=feature.key == "settings" or row.get("visible") is not False,
            enabled=feature.key == "settings" or row.get("enabled") is not False,
        )
    return result


class FeatureControls:
    def enabled(self, key):
        if key == "online":
            return not core.offline_only
        if core.offline_only and key in ("source", "download"):
            return False
        if key in self.plugins.by_key:
            return self.plugins.available(self.plugins.by_key[key])
        return self.features.get(key, {}).get("enabled", False)

    def shown(self, key):
        if key in self.plugins.by_key and not self.plugins.visible(self.plugins.by_key[key]):
            return False
        return self.features.get(key, {}).get("visible", False)

    def permit(self, key):
        if self.enabled(key):
            return True
        if core.offline_only and key in ("source", "download", "online"):
            self.tell(core.OFFLINE_MESSAGE)
            return False
        if key in self.plugins.by_key:
            self.tell(self.plugins.status(self.plugins.by_key[key])[1])
        elif key in self.by_key:
            self.tell(f"「{self.by_key[key].title}」已停用，可在设置中心的功能控制中启用。")
        else:
            self.tell("该功能未安装，请检查插件管理。")
        return False

    def bind_feature(self, widget, *keys):
        """For secondary links with no additional per-page availability conditions."""
        self.feature_links.append((widget, keys))
        widget.setEnabled(all(self.enabled(k) for k in keys))
        return widget

    def page_available(self, index):
        if index not in self.pages or not self.enabled(self.pages[index].key):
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
        repo = self.loaded_page("repository")
        if repo is not None and not self.enabled("download"):
            repo.online.setChecked(False)
        workbench = self.loaded_page("workbench")
        if workbench is not None and not self.enabled("workbench") and workbench.active:
            workbench.release()
        self.layout_rail()
        current = self.pages[self.stack.currentIndex()]
        if initial or not self.enabled(current.key):
            target = next(
                (f.page for f in self.pages.values() if self.enabled(f.key) and self.shown(f.key)),
                10,
            )
            self.navigate(target)
            if target == 10:
                self.preferences.tabs.setCurrentWidget(self.preferences.menu)
        self.plugins.reconcile()
        self.sync()
        self.tasks.apply_features()
        self.preferences.menu.changed()
        if self.preferences.plugin_center.isVisible():
            self.preferences.plugin_center.refresh()

    def search_library(self):
        if self.navigate(0):
            self.search.setFocus()
            self.search.selectAll()
