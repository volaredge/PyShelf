"""Read-only example of an independently installable PyShelf plugin."""

from pyshelf.sdk import BLUE, MUTED, Plugin, PluginPage, action, card, put, table


class Summary(PluginPage):
    def __init__(self, context):
        super().__init__(context, "环境摘要", "按被其他包引用的次数排序，双击一行查看包详情。")
        action(self.heading, "刷新列表", "refresh", self.refresh, "soft")
        self.grid = table(["依赖名称", "当前版本", "被引用次数"], [0, 185, 140])
        card(self.v, weight=1).addWidget(self.grid)
        self.grid.cellDoubleClicked.connect(lambda i, _: context.show_package(self.keys[i]))
        context.subscribe("environment.changed", self.clear)

    def clear(self, _):
        self.grid.setRowCount(0)
        self.keys = []

    def refresh(self):
        packages = self.host.packages
        self.keys = sorted(packages, key=lambda k: (-len(packages[k]["used"]), k))[:20]
        self.grid.setRowCount(len(self.keys))
        for i, key in enumerate(self.keys):
            p = packages[key]
            put(self.grid, i, 0, p["name"], BLUE)
            put(self.grid, i, 1, p["version"], MUTED)
            put(self.grid, i, 2, len(p["used"]))


class Extension(Plugin):
    def create_page(self):
        return Summary(self.context)
