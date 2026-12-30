"""Offline software information. Project links are selectable text only."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel

from pyshelf import APP_NAME, software_info
from pyshelf.ui.style import BLUE, INK, MUTED, box, label, logo
from pyshelf.ui.widgets import action, card


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于 " + APP_NAME)
        self.setMinimumWidth(490)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        info = software_info()
        content = box(self, True, 22, 18)
        header = box(gap=14)
        mark = QLabel()
        pix = logo(104)
        pix.setDevicePixelRatio(2)
        mark.setPixmap(pix)
        header.addWidget(mark)
        titles = box(vertical=True, gap=3)
        titles.addWidget(label(info["name"], 23, INK, True))
        titles.addWidget(label(info["description"], 13, MUTED))
        header.addLayout(titles, 1)
        content.addLayout(header)
        body = card(content, pad=18, gap=14)
        self.lines = [info["name"] + " · " + info["description"]]
        for title, key in (
            ("软件版本", "version"),
            ("作者", "author"),
            ("开源许可", "license"),
            ("项目地址", "homepage"),
            ("版权", "copyright"),
        ):
            row = box(gap=14)
            heading = label(title, 13, MUTED)
            heading.setMinimumWidth(75)
            row.addWidget(heading)
            text = label(info[key], 14, BLUE if key == "version" else INK, key == "version")
            text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            text.setAccessibleName(title + " " + info[key])
            row.addWidget(text, 1)
            body.addLayout(row)
            self.lines.append(title + "    " + info[key])
        footer = box(gap=10)
        self.copy_button = action(footer, "复制软件信息", "content-copy", self.copy_info, "soft")
        footer.addStretch()
        action(footer, "关闭", None, self.accept, "primary").setDefault(True)
        content.addLayout(footer)

    def copy_info(self):
        QApplication.clipboard().setText("\n".join(self.lines))
        self.copy_button.setText("已复制")
