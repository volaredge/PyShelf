"""A read-only package table. Keep sorted keys and render only requested cells."""

from functools import lru_cache

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont, QIcon

from pyshelf.services import core
from pyshelf.ui.style import BLUE, GREEN, MUTED, ORANGE, PALETTE, icon

DISPLAY = Qt.DisplayRole
FONT = Qt.FontRole
FOREGROUND = Qt.ForegroundRole
DECORATION = Qt.DecorationRole
TEXTALIGNMENT = Qt.TextAlignmentRole
TOOLTIP = Qt.ToolTipRole
USER = Qt.UserRole


@lru_cache(maxsize=4096)
def version_key(value):
    try:
        return (0, core.Version(value))
    except core.InvalidVersion:
        return (1, value.casefold())


def status(p, locked):
    if p["issues"]:
        return "依赖异常", ORANGE
    if locked:
        return "已锁定", BLUE
    if p["source"]:
        return "自定义源", MUTED
    if p["latest"]:
        return "可升级", GREEN
    return "已安装", "#687b95"


class PackageModel(QAbstractTableModel):
    headers = ("   包名称", "当前版本", "可用版本", "状态", "来源")

    def __init__(self, parent):
        super().__init__(parent)
        self.icons = [QIcon(icon("package-variant-closed", c).pixmap(40, 40)) for c, _ in PALETTE]
        self.bold = QFont(parent.font())
        self.bold.setWeight(QFont.DemiBold)
        self.keys = []
        self.ordered = []
        self.values = {}
        self.presentation = {}
        self.terms = {}
        self.flags_by_key = {}
        self.order = None
        self.query = None
        self.revision = 0

    def prepare(self, packages, locks, allowed):
        self.revision += 1
        self.order = self.query = None
        self.values = {}
        self.presentation = {}
        self.terms = {}
        self.flags_by_key = {}
        counts = [len(packages), 0, 0, 0]
        for k, p in packages.items():
            locked = k in locks
            upgradable = allowed(p)
            issues = bool(p["issues"])
            inherited = bool(p.get("inherited"))
            counts[1] += upgradable
            counts[2] += issues
            counts[3] += locked
            text, color = status(p, locked)
            self.values[k] = (
                p["name"],
                p["version"],
                p["latest"] or "—",
                text,
                "引用" if inherited else "私有",
            )
            self.presentation[k] = (color, p)
            self.terms[k] = (p["name"] + " " + p["summary"]).casefold()
            self.flags_by_key[k] = (True, upgradable, issues, locked, inherited)
        return counts

    def filter(self, term, mode, scope, column, descending):
        order = column, descending
        query = term, mode, scope, order
        if query == self.query:
            return
        if order != self.order:
            transform = version_key if column in (1, 2) else str.casefold
            self.ordered = sorted(
                self.values, key=lambda k: transform(self.values[k][column]), reverse=descending
            )
            self.order = order
        normalized = core.canonicalize_name(term) if term else ""
        flags = self.flags_by_key
        keys = self.ordered
        if mode or scope or term:
            keys = [
                k
                for k in keys
                if flags[k][mode]
                and (not scope or flags[k][4] == (scope == 2))
                and (not term or term in self.terms[k] or normalized in k)
            ]
        self.beginResetModel()
        self.query = query
        self.keys = keys
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.keys)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role):
        if orientation == Qt.Horizontal and 0 <= section < len(self.headers):
            if role == DISPLAY:
                return self.headers[section]
            if role == TEXTALIGNMENT and not section:
                return Qt.AlignLeft | Qt.AlignVCenter

    def data(self, index, role=DISPLAY):
        if role not in (DISPLAY, FONT, FOREGROUND, DECORATION, TEXTALIGNMENT, TOOLTIP, USER):
            return None
        if not index.isValid() or index.row() >= len(self.keys):
            return None
        k = self.keys[index.row()]
        col = index.column()
        if role == DISPLAY:
            return self.values[k][col]
        if role == USER:
            return k
        if role == TEXTALIGNMENT and col:
            return Qt.AlignCenter
        if not col:
            if role == DECORATION:
                return self.icons[sum(map(ord, k)) % len(self.icons)]
            if role == FONT:
                return self.bold
        if role == FOREGROUND and col:
            color, p = self.presentation[k]
            return QColor(
                (
                    "#405573",
                    GREEN if p["latest"] else "#9aaabe",
                    color,
                    GREEN if p.get("inherited") else BLUE,
                )[col - 1]
            )
        if role == TOOLTIP:
            _, p = self.presentation[k]
            if col == 4:
                return p["origin"] + "  ·  " + p["path"]
            if col == 3 and p["issues"]:
                return "\n".join(p["issues"])
            return self.values[k][col]
        return None
