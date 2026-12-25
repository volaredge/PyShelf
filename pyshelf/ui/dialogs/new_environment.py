"""Creation and reversible configuration of standard Windows virtual environments."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QMessageBox,
    QRadioButton,
    QSizePolicy,
)

from pyshelf.services.environments import config_for, validate_path
from pyshelf.ui.style import BLUE, INK, MUTED, box, button, icon, label, tile


class NewEnvironment(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.setWindowTitle("PyShelf  ·  新建私有环境")
        self.setStyleSheet(
            "QDialog{background:white;} QRadioButton{font-size:14px;font-weight:600;color:#243b5d;}"
        )
        self.resize(655, 570)
        self.setMinimumWidth(570)
        v = box(self, True, (22, 20, 22, 18), 11)
        h = box(gap=11)
        h.addWidget(tile("layers-outline", 0, 46))
        names = box(vertical=True, gap=4)
        names.addWidget(label("新建私有环境", 18, INK, True))
        names.addWidget(label("为项目单独安装依赖，选择是否复用基础 Python 的包。", 12, MUTED))
        h.addLayout(names, 1)
        v.addLayout(h)
        v.addWidget(label("基础 Python", 13, INK, True))
        self.base = QComboBox()
        self.base.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        bases = [host.data.get("base_exe") or host.env.currentData()]
        bases += [host.env.itemData(i) for i in range(host.env.count())]
        for path in dict.fromkeys(bases):
            if path and Path(path).is_file() and not config_for(path):
                self.base.addItem(icon("language-python", BLUE), path, path)
        arrow = QLabel(self.base)
        arrow.setPixmap(icon("chevron-down").pixmap(17, 17))
        arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
        box(self.base, pad=(0, 0, 8, 0)).addWidget(arrow, 0, Qt.AlignRight | Qt.AlignVCenter)
        self.base.currentIndexChanged.connect(self.show_path)
        v.addWidget(self.base)
        paths = box(gap=10)
        left = box(vertical=True, gap=5)
        left.addWidget(label("项目目录", 13, INK, True))
        line = box(gap=6)
        self.parent_dir = QLineEdit(host.settings.value("venvParent", ""))
        self.parent_dir.setPlaceholderText("选择项目所在目录")
        line.addWidget(self.parent_dir, 1)
        folder = button("浏览", "folder-open-outline")
        folder.clicked.connect(self.pick)
        line.addWidget(folder)
        left.addLayout(line)
        paths.addLayout(left, 3)
        right = box(vertical=True, gap=5)
        right.addWidget(label("环境名称", 13, INK, True))
        self.name = QLineEdit(".venv")
        right.addWidget(self.name)
        paths.addLayout(right, 1)
        v.addLayout(paths)
        self.preview = label("", 12, MUTED)
        self.preview.setWordWrap(True)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        v.addWidget(self.preview)
        self.name.textChanged.connect(self.show_path)
        self.parent_dir.textChanged.connect(self.show_path)
        self.group = QButtonGroup(self)
        self.choices = []
        for idx, (title, desc) in enumerate(
            [
                (
                    "引用公共环境的包",
                    "直接使用基础 Python 的可见包，无需复制。私有版本优先，公共包后续变更也会影响此环境。",
                ),
                ("完全隔离", "只使用新环境内安装的第三方包。适合需要固定依赖版本的项目。"),
            ]
        ):
            panel = QFrame()
            body = box(panel, True, (14, 11, 14, 11), 5)
            radio = QRadioButton(title)
            self.group.addButton(radio, idx)
            self.choices.append(panel)
            body.addWidget(radio)
            tip = label(desc, 12, MUTED)
            tip.setWordWrap(True)
            body.addWidget(tip)
            v.addWidget(panel)
            radio.toggled.connect(self.update_cards)
        self.group.button(0).setChecked(True)
        self.switch = QCheckBox("创建完成后切换到新环境")
        self.switch.setChecked(True)
        v.addWidget(self.switch)
        actions = box(gap=9)
        actions.addStretch()
        cancel = button("取消")
        cancel.clicked.connect(self.reject)
        create = button("创建私有环境", "plus", "primary")
        create.clicked.connect(self.submit)
        actions.addWidget(cancel)
        actions.addWidget(create)
        v.addLayout(actions)
        self.show_path()

    def update_cards(self, *args):
        for idx, frame in enumerate(self.choices):
            on = self.group.button(idx).isChecked()
            frame.setStyleSheet(
                "QFrame{border-radius:9px;background:"
                + (
                    "#f1f5ff;border:1px solid #83a3ff;"
                    if on
                    else "#fafbfd;border:1px solid #dbe4f1;"
                )
                + "} QLabel{border:none;background:transparent;}"
            )

    def show_path(self, *args):
        self.base.setToolTip(self.base.currentData() or "")
        path = self.parent_dir.text().strip()
        text = (
            str(Path(path) / self.name.text().strip() / "Scripts" / "python.exe")
            if path
            else "将在项目目录下新建独立的环境文件夹。"
        )
        self.preview.setText(text)
        self.preview.setToolTip(text)

    def pick(self):
        path = QFileDialog.getExistingDirectory(self, "选择项目目录", self.parent_dir.text())
        if path:
            self.parent_dir.setText(str(Path(path)))

    def submit(self):
        self.exe = self.base.currentData()
        try:
            if not self.exe:
                raise ValueError("请先添加基础 Python 解释器。")
            self.folder = validate_path(self.parent_dir.text(), self.name.text())
        except ValueError as exc:
            QMessageBox.warning(self, "检查环境设置", str(exc))
            return
        self.shared = self.group.checkedId() == 0
        self.accept()
