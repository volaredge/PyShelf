"""Interactive one-hop dependency graph with movable nodes."""

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
)

from pyshelf.sdk import BLUE, GREEN, INK, ORANGE, Plugin, PluginPage, action, box, card, label


class Node(QGraphicsObject):
    def __init__(self, key, title, version, kind, page, tip):
        super().__init__()
        self.key, self.title, self.version, self.kind, self.page = key, title, version, kind, page
        self.links = []
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip(tip)
        self.setZValue(2)
        self.setAcceptHoverEvents(True)

    def boundingRect(self):
        return QRectF(-101, -32, 202, 64)

    def paint(self, p, opt, widget=None):
        focus = self.kind == 0
        clr = [BLUE, "#7154c9", GREEN, ORANGE][self.kind]
        p.setPen(
            QPen(
                QColor(clr if self.isUnderMouse() or focus else "#d7e2f2"),
                2 if self.isUnderMouse() else 1,
            )
        )
        p.setBrush(QColor(BLUE if focus else "#fff7eb" if self.kind == 3 else "white"))
        p.drawRoundedRect(QRectF(-99, -30, 198, 60), 11, 11)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white" if focus else clr))
        p.drawEllipse(QPointF(-81, -9), 4, 4)
        f = p.font()
        f.setPixelSize(14)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white" if focus else INK))
        p.drawText(
            QRectF(-69, -21, 158, 23),
            Qt.AlignVCenter,
            p.fontMetrics().elidedText(self.title, Qt.ElideRight, 154),
        )
        f.setPixelSize(13)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#dce7ff" if focus else clr))
        p.drawText(
            QRectF(-69, 2, 158, 21),
            Qt.AlignVCenter,
            p.fontMetrics().elidedText(self.version, Qt.ElideRight, 153),
        )

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            for edge in self.links:
                edge.adjust()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event):
        if self.key in self.page.host.packages:
            page, key = self.page, self.key
            QTimer.singleShot(0, page, lambda: page.focus(key))
        event.accept()


class Edge(QGraphicsPathItem):
    def __init__(self, a, b):
        super().__init__()
        self.a, self.b = a, b
        a.links.append(self)
        b.links.append(self)
        self.setPen(QPen(QColor("#e1a271" if b.kind == 3 else "#a9bee8"), 1.6))
        self.adjust()

    def adjust(self):
        sign = 1 if self.b.x() >= self.a.x() else -1
        x, y = self.a.x() + 99 * sign, self.a.y()
        u, v = self.b.x() - 101 * sign, self.b.y()
        path = QPainterPath(QPointF(x, y))
        mid = (x + u) / 2
        path.cubicTo(mid, y, mid, v, u, v)
        path.lineTo(u - sign * 7, v - 4)
        path.moveTo(u, v)
        path.lineTo(u - sign * 7, v + 4)
        self.setPath(path)


class View(QGraphicsView):
    def zoom(self, factor):
        if 0.10 < self.transform().m11() * factor < 4:
            self.scale(factor, factor)

    def wheelEvent(self, event):
        self.zoom(1.16 if event.angleDelta().y() > 0 else 1 / 1.16)
        event.accept()


class Graph(PluginPage):
    def __init__(self, host):
        super().__init__(
            host, "依赖图谱", "箭头从使用方指向依赖包。拖动节点，滚轮缩放，双击节点展开它的关系。"
        )
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.NoInsert)
        self.combo.setFixedWidth(205)
        self.combo.completer().setFilterMode(Qt.MatchContains)
        self.combo.completer().setCaseSensitivity(Qt.CaseInsensitive)
        self.combo.activated.connect(lambda i: self.focus(self.combo.itemData(i)))
        self.combo.lineEdit().returnPressed.connect(self.search)
        self.heading.addWidget(self.combo)
        self.detail = action(self.heading, "包详情", "package-variant-closed", self.go)
        v = card(self.v, pad=12, weight=1)
        bar = box(gap=12)
        self.left = label("", 12, "#7154c9", True)
        self.right = label("", 12, GREEN, True)
        bar.addWidget(self.left)
        bar.addWidget(label("→    当前包    →", 12, BLUE, True))
        bar.addWidget(self.right)
        bar.addStretch()
        action(bar, "", "minus", lambda: self.view.zoom(0.82), "flat").setToolTip("缩小")
        action(bar, "", "plus", lambda: self.view.zoom(1.22), "flat").setToolTip("放大")
        action(bar, "全图", "fullscreen", self.fit, "flat")
        action(bar, "重排", "refresh", self.refresh, "flat")
        v.addLayout(bar)
        self.scene = QGraphicsScene(self)
        self.view = View(self.scene)
        self.view.setRenderHint(QPainter.Antialiasing)
        self.view.setDragMode(QGraphicsView.ScrollHandDrag)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setStyleSheet("background:#f7f9fe;border:none;border-radius:9px;")
        v.addWidget(self.view, 1)
        self.key = ""

    def search(self):
        from packaging.utils import canonicalize_name

        key = canonicalize_name(self.combo.currentText().strip())
        if key in self.host.packages:
            self.focus(key)

    def go(self):
        if self.key:
            self.host.show_package(self.key)

    def fit(self):
        rect = self.scene.itemsBoundingRect().adjusted(-24, -24, 24, 24)
        if not rect.isEmpty():
            self.view.fitInView(rect, Qt.KeepAspectRatio)
            if self.view.transform().m11() > 1.35:
                self.view.resetTransform()
                self.view.centerOn(0, 0)

    def refresh(self):
        self.combo.clear()
        for key, p in self.host.packages.items():
            self.combo.addItem(p["name"], key)
        self.focus(self.host.current or next(iter(self.host.packages), ""))

    def focus(self, key):
        self.scene.clear()
        self.key = key
        p = self.host.packages.get(key)
        self.detail.setEnabled(bool(p) and self.host.enabled("library"))
        if not p:
            self.left.setText("尚未选择依赖")
            self.right.clear()
            return
        self.combo.setCurrentIndex(self.combo.findData(key))
        self.host.current = key
        deps = {k: (desc, error) for k, desc, error in p["deps"]}
        self.left.setText(f"使用它的包  {len(p['used'])}")
        self.right.setText(f"直接依赖  {len(deps)}")

        def node(k, kind, x, y, tip):
            item = self.host.packages.get(k)
            name = item["name"] if item else k
            ver = item["version"] if item else "缺失"
            w = Node(k, name, ver, kind, self, name + "\n" + tip)
            self.scene.addItem(w)
            w.setPos(x, y)
            return w

        center = node(key, 0, 0, 0, p["summary"])
        for side, keys in [(-1, sorted(p["used"])), (1, sorted(deps))]:
            for i, k in enumerate(keys):
                desc, err = deps[k] if side == 1 else ("依赖 " + p["name"], "")
                other = node(
                    k,
                    3 if err else (1 if side < 0 else 2),
                    side * 318,
                    (i - (len(keys) - 1) / 2) * 76,
                    desc + " " + err,
                )
                self.scene.addItem(Edge(other, center) if side < 0 else Edge(center, other))
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-280, -180, 280, 180))
        self.view.resetTransform()
        self.view.centerOn(0, 0)
        if max(len(p["used"]), len(deps)) <= 8:
            QTimer.singleShot(0, self, self.fit)
        else:
            QTimer.singleShot(0, self, lambda: self.view.centerOn(0, 0))


class Extension(Plugin):
    def create_page(self):
        return Graph(self.context)
