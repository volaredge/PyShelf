"""Reusable views for comparing environments and reviewing local operation history."""

from PySide6.QtCore import Qt, QThread
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from pyshelf.ui.style import INK, MUTED, box, button, label


def action(layout, title, glyph, fn, role=""):
    b = button(title, glyph, role)
    b.clicked.connect(lambda: fn())
    layout.addWidget(b)
    return b


def table(titles, widths):
    w = QTableWidget(0, len(titles))
    w.setHorizontalHeaderLabels(titles)
    w.verticalHeader().hide()
    w.verticalHeader().setDefaultSectionSize(39)
    w.setSelectionBehavior(QAbstractItemView.SelectRows)
    w.setSelectionMode(QAbstractItemView.SingleSelection)
    w.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    w.setShowGrid(False)
    w.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for i, width in enumerate(widths):
        if width:
            w.setColumnWidth(i, width)
        else:
            w.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch)
    return w


def put(t, row, col, value, color=INK):
    cell = QTableWidgetItem(str(value))
    cell.setForeground(QColor(color))
    cell.setToolTip(str(value))
    t.setItem(row, col, cell)
    return cell


def card(layout, vertical=True, pad=14, gap=10, weight=0):
    frame = QFrame()
    frame.setObjectName("panel")
    layout.addWidget(frame, weight)
    return box(frame, vertical, pad, gap)


class Task(QThread):
    def __init__(self, parent, fn):
        super().__init__(parent)
        self.fn = fn
        self.error = ""
        self.answer = None

    def run(self):
        try:
            self.answer = self.fn()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class Page(QWidget):
    def __init__(self, host, title, subtitle):
        super().__init__()
        self.host = host
        self.v = box(self, True, gap=13)
        self.heading = box(gap=8)
        names = box(vertical=True, gap=3)
        names.addWidget(label(title, 20, INK, True))
        desc = label(subtitle, 12, MUTED)
        desc.setWordWrap(True)
        names.addWidget(desc)
        self.heading.addLayout(names, 1)
        self.v.addLayout(self.heading)

    def refresh(self):
        pass

    def run(self, fn, done, title, log=True):
        if self.host.job or self.host.background:
            return
        self.setEnabled(False)
        self.host.background = worker = Task(self, fn)
        entry = self.host.tasks.begin(title)
        self.host.tell(title + "…")
        self.host.sync()

        def finish():
            self.host.tasks.finish(entry, "失败" if worker.error else "完成", worker.error)
            self.host.background = None
            self.setEnabled(True)
            self.host.sync()
            worker.deleteLater()
            if worker.error:
                self.host.record(title, "失败", worker.error)
                self.host.tell(title + "失败，请查看历史记录")
                QMessageBox.warning(self, title, worker.error[-1400:])
                return
            self.host.tell(title + "完成")
            if log:
                self.host.record(title, "成功", str(worker.answer)[:500])
            done(worker.answer)

        worker.finished.connect(finish)
        worker.start()
