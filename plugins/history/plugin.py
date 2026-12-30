"""Persistent operation history."""

from PySide6.QtWidgets import QCheckBox, QLineEdit, QPlainTextEdit

from pyshelf.sdk import BLUE, GREEN, INK, ORANGE, Plugin, PluginPage, action, box, card, put, table


class History(PluginPage):
    def __init__(self, host):
        super().__init__(host, "操作历史", "记录保存在本机。选择任意一行查看环境和结果详情。")
        host.bind_feature(
            action(self.heading, "本次日志", "text-box-outline", host.show_logs), "logs"
        )
        action(self.heading, "刷新", "refresh", self.refresh)
        v = card(self.v, weight=1)
        bar = box(gap=14)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("搜索操作、包名、环境路径或错误信息")
        self.search.textChanged.connect(self.refresh)
        bar.addWidget(self.search, 1)
        self.only = QCheckBox("仅当前环境")
        self.only.toggled.connect(self.refresh)
        bar.addWidget(self.only)
        v.addLayout(bar)
        self.t = table(["时间", "操作", "结果", "详情"], [174, 142, 86, 0])
        self.t.currentCellChanged.connect(self.show_detail)
        v.addWidget(self.t, 1)
        self.detail = QPlainTextEdit(readOnly=True)
        self.detail.setFixedHeight(112)
        self.detail.setStyleSheet("background:#f1f5fc;color:#314964;")
        v.addWidget(self.detail)

    def refresh(self, *_):
        self.rows = self.host.history(
            self.search.text(), self.host.interpreter if self.only.isChecked() else ""
        )
        self.t.setRowCount(0)
        self.t.setRowCount(len(self.rows))
        for i, (_, time, name, status, exe, msg) in enumerate(self.rows):
            for j, text in enumerate((time, name, status, msg.replace("\n", "  "))):
                put(
                    self.t,
                    i,
                    j,
                    text,
                    ({"成功": GREEN, "失败": ORANGE}.get(status, BLUE) if j == 2 else INK),
                )
        if self.rows:
            self.t.setCurrentCell(0, 0)
        else:
            self.detail.setPlainText("没有匹配的操作。")

    def show_detail(self, row, *_):
        if 0 <= row < len(self.rows):
            _, time, name, status, exe, msg = self.rows[row]
            self.detail.setPlainText(f"{time}    {name}    {status}\n{exe}\n{msg}")

    def open_params(self, record_id=None):
        if record_id is None:
            return
        self.only.setChecked(False)
        self.search.clear()
        for i, row in enumerate(self.rows):
            if row[0] == record_id:
                self.t.setCurrentCell(i, 0)
                self.t.scrollToItem(self.t.currentItem())
                break


class Extension(Plugin):
    def create_page(self):
        return History(self.context)
