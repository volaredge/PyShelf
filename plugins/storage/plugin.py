"""Disk usage, pip cache and virtual environment tools."""

from pathlib import Path

from packaging.utils import canonicalize_name
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLineEdit, QMessageBox, QProgressBar, QSizePolicy

from pyshelf.sdk import (
    BLUE,
    INK,
    MUTED,
    Plugin,
    PluginPage,
    action,
    box,
    card,
    display,
    label,
    put,
    table,
    tile,
)


class Storage(PluginPage):
    def __init__(self, host):
        super().__init__(
            host,
            "磁盘与缓存",
            "私有环境只统计自身安装的文件，不重复计入公共引用。pip 缓存通常由多个环境共用。",
        )
        self.scanbtn = action(self.heading, "重新统计", "refresh", self.scan, "primary")
        row = box(gap=12)
        self.stats = []
        for i, (title, glyph) in enumerate(
            [
                ("依赖文件合计", "harddisk"),
                ("pip 缓存", "database-outline"),
                ("缓存文件数", "file-multiple-outline"),
            ]
        ):
            stat = card(row, False, 12, 12, 1)
            stat.addWidget(tile(glyph, i, 38))
            vals = box(vertical=True, gap=2)
            vals.addWidget(label(title, 12, MUTED))
            qty = label("—", 18, INK, True)
            vals.addWidget(qty)
            self.stats.append(qty)
            stat.addLayout(vals, 1)
        self.v.addLayout(row)
        v = card(self.v, weight=1)
        bar = box(gap=9)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("按包名筛选，默认按占用从大到小排列")
        self.search.textChanged.connect(self.filter)
        bar.addWidget(self.search, 1)
        host.bind_feature(
            action(bar, "查看包详情", "package-variant-closed", self.show_package), "library"
        )
        v.addLayout(bar)
        self.t = table(["依赖包", "占用空间", "记录文件数", "占总量比例"], [0, 132, 128, 205])
        self.t.cellDoubleClicked.connect(lambda *_: self.show_package())
        v.addWidget(self.t, 1)
        footer = card(self.v, False, 12, 8)
        self.location = label("", 12, MUTED)
        self.location.setWordWrap(True)
        self.location.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        footer.addWidget(self.location, 1)
        self.open = action(footer, "打开目录", "folder-outline", self.open_cache)
        self.clear = action(footer, "清理缓存", "trash-can-outline", self.purge)
        self.current = ""
        self.folder = ""
        self.open.setEnabled(False)
        self.clear.setEnabled(False)

    def refresh(self):
        self.scanbtn.setEnabled(self.host.ready)
        if self.current != self.host.interpreter or self.current_data != self.host.scan_id:
            self.t.setRowCount(0)
            self.open.setEnabled(False)
            self.clear.setEnabled(False)
            for w in self.stats:
                w.setText("—")
            if self.host.ready:
                self.scan()

    current_data = None

    def scan(self):
        exe = self.host.interpreter
        if exe:
            self.run(lambda: self.host.measure(exe), self.ready, "统计磁盘占用", False)

    def ready(self, result):
        rows, self.folder, size, count, err = result
        self.current = self.host.interpreter
        self.current_data = self.host.scan_id
        total = sum(x[1] for x in rows)
        for w, text in zip(
            self.stats,
            [
                display(total),
                display(size) if not err else "不可用",
                f"{count:,}" if not err else "—",
            ],
        ):
            w.setText(text)
        self.location.setText(err[:140] if err else self.folder)
        self.location.setToolTip(err or self.folder)
        self.open.setEnabled(not err and Path(self.folder).is_dir())
        self.clear.setEnabled(not err and count > 0)
        self.t.setRowCount(0)
        self.t.setRowCount(len(rows))
        for i, (name, n, files, miss, path) in enumerate(rows):
            put(self.t, i, 0, name).setToolTip(path)
            put(self.t, i, 1, display(n) if files else "无记录", BLUE)
            put(self.t, i, 2, files, MUTED).setToolTip(f"未找到或无法访问 {miss} 个文件")
            pct = n * 100 / max(1, total)
            progress = QProgressBar()
            progress.setRange(0, 1000)
            progress.setValue(round(10 * pct))
            progress.setFormat(f"{pct:.1f}%")
            progress.setAlignment(Qt.AlignCenter)
            progress.setStyleSheet(
                "QProgressBar{background:#f1f5fd;margin:9px 12px 9px 0;border:none;border-radius:5px;color:#32496c;font-size:12px;}QProgressBar::chunk{background:#b4cef9;border-radius:5px;}"
            )
            self.t.setCellWidget(i, 3, progress)
        self.filter()

    def filter(self, *_):
        for i in range(self.t.rowCount()):
            self.t.setRowHidden(
                i, self.search.text().casefold() not in self.t.item(i, 0).text().casefold()
            )

    def show_package(self):
        row = self.t.currentRow()
        if row >= 0:
            key = canonicalize_name(self.t.item(row, 0).text())
            self.host.show_package(key)

    def open_cache(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder))

    def purge(self):
        exe = self.host.interpreter
        location = self.folder
        if (
            QMessageBox.question(
                self,
                "确认清理 pip 缓存",
                "将用 pip cache purge 清理共享下载和 wheel 缓存。不会卸载已安装的包，下次安装可能需要重新下载。\n\n"
                + location,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return

        def purge():
            if self.host.cache(exe, "dir").splitlines()[-1].strip() != location:
                raise ValueError("缓存路径已改变，请重新统计。")
            return self.host.cache(exe, "purge")

        self.run(purge, lambda _: self.scan(), "清理 pip 缓存")


class Extension(Plugin):
    def create_page(self):
        return Storage(self.context)
