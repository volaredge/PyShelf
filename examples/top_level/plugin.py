"""Browse local distributions with no incoming edges in the scanned dependency graph."""

from PySide6.QtWidgets import QLineEdit

from pyshelf.sdk import BLUE, MUTED, Plugin, PluginPage, card, label, put, table


class TopLevel(PluginPage):
    def __init__(self, context):
        super().__init__(
            context,
            "顶层依赖",
            "仅列出未被其他包引用的本地依赖。项目仍可能直接使用这些包，卸载前请核对。",
        )
        self.count = label("", 13, MUTED)
        self.heading.addWidget(self.count)
        panel = card(self.v, weight=1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("按包名搜索，双击结果查看详情")
        self.search.setClearButtonEnabled(True)
        panel.addWidget(self.search)
        self.grid = table(["依赖名称", "当前版本", "来源", "直接依赖数"], [0, 155, 100, 110])
        panel.addWidget(self.grid, 1)
        self.keys = []
        self.search.textChanged.connect(self.filter_rows)
        self.grid.cellDoubleClicked.connect(lambda i, _: context.show_package(self.keys[i]))
        context.subscribe("environment.changed", self.clear)
        context.subscribe("environment.scanned", lambda _: self.refresh())

    def clear(self, _):
        self.keys = []
        self.grid.setRowCount(0)
        self.count.setText("等待扫描")

    def refresh(self):
        packages = self.host.packages
        self.keys = sorted(
            k for k, p in packages.items() if not p["used"] and not p.get("inherited")
        )
        self.grid.setRowCount(len(self.keys))
        for row, key in enumerate(self.keys):
            p = packages[key]
            put(self.grid, row, 0, p["name"], BLUE)
            put(self.grid, row, 1, p["version"], MUTED)
            put(self.grid, row, 2, p["origin"])
            put(self.grid, row, 3, len(p["deps"]))
        self.filter_rows(self.search.text())

    def filter_rows(self, text):
        term = text.strip().casefold().replace("_", "-")
        visible = 0
        for row, key in enumerate(self.keys):
            match = term in key or term in self.grid.item(row, 0).text().casefold()
            self.grid.setRowHidden(row, not match)
            visible += match
        self.count.setText(f"显示 {visible} / {len(self.keys)} 项")


class Extension(Plugin):
    def create_page(self):
        return TopLevel(self.context)
