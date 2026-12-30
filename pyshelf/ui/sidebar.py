"""Grouped sidebar. Page IDs stay stable for shortcuts and existing handoffs."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QFrame, QLabel, QScrollArea, QWidget

from pyshelf import __version__
from pyshelf.services import core
from pyshelf.ui.features import GROUPS
from pyshelf.ui.style import BLUE, MUTED, box, button, icon, label


class Sidebar(QFrame):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setObjectName("rail")
        self.pages = QButtonGroup(self)
        self.items = {}
        self.groups = {}
        self.arrows = {}
        self.compact = False
        self.closed = set(host.settings.value("nav/collapsed", [], type=list)).intersection(GROUPS)
        self.setStyleSheet("""
            QPushButton#section { text-align:left; padding:0 8px; background:transparent;
                border:0; min-height:22px; color:#526986; font-size:13px; font-weight:600; }
            QPushButton#section:hover { background:#f2f6fc; color:#284cc0; }
            QPushButton#section:checked { color:#2456ce; background:#ecf2ff; }
            QPushButton#nav { min-height:27px; padding:0 10px; }
            QPushButton#nav:focus { border:1px solid #adc5f7; }
        """)
        outer = box(self, True, (0, 9, 1, 8), 4)
        top = box(vertical=True, pad=(10, 4, 10, 5), gap=4)
        outer.addLayout(top)
        for key in ("home", "library", "environments"):
            self.add_entry(top, host.by_key[key])
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area = QWidget()
        self.scroll.setWidget(area)
        outer.addWidget(self.scroll, 1)
        body = box(area, True, (10, 0, 8, 0), 0)
        for group in GROUPS:
            header = button(group, role="section")
            header.setCheckable(True)
            header.setAccessibleName("展开或收起" + group)
            header.clicked.connect(lambda _, name=group: self.toggle(name))
            arrow = QLabel()
            arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
            box(header, pad=(0, 0, 7, 0)).addWidget(arrow, 0, Qt.AlignRight | Qt.AlignVCenter)
            self.groups[group] = header
            self.arrows[group] = arrow
            body.addWidget(header)
            for f in host.catalog:
                if f.group == group:
                    self.add_entry(body, f)
        body.addStretch()
        bottom = box(vertical=True, pad=(10, 0, 10, 0), gap=4)
        outer.addLayout(bottom)
        # Keep the gear as the sole settings entry, outside the sidebar.
        host.settings_button.setCheckable(True)
        self.pages.addButton(host.settings_button, 10)
        self.version = label(f"  PyShelf   {__version__}", 12, MUTED, True)
        bottom.addWidget(self.version)
        self.pages.idClicked.connect(host.navigate)

    def add_entry(self, layout, feature):
        b = button("  " + feature.title, feature.icon, "nav", feature.title)
        b.setAccessibleName(feature.title)
        b.setAccessibleDescription(feature.description)
        b.setToolTip(feature.title + "\n" + feature.description)
        self.items[feature.key] = b
        layout.addWidget(b)
        if feature.page is not None:
            b.setCheckable(True)
            self.pages.addButton(b, feature.page)
        elif feature.key == "rules":
            b.clicked.connect(self.host.show_rules)
        else:
            b.clicked.connect(lambda: self.host.transfer(feature.key == "import"))

    def toggle(self, name):
        self.closed.symmetric_difference_update({name})
        self.host.settings.setValue("nav/collapsed", sorted(self.closed))
        self.arrange()

    def visible_entry(self, key):
        return self.host.shown(key) and not (key == "download" and core.offline_only)

    def arrange(self):
        h = self.host
        self.compact = h.width() < 1160 or h.prefs.values["compact"]
        self.setFixedWidth(62 if self.compact else 164)
        self.version.setVisible(not self.compact and h.height() >= 755)
        active = h.pages[h.stack.currentIndex()].group
        visible = {k for k in self.items if self.visible_entry(k)}
        self.setVisible(bool(visible))
        for key, b in self.items.items():
            f = h.by_key[key]
            b.setVisible(key in visible and (self.compact or f.group not in self.closed))
            b.setText("" if self.compact else "  " + f.title)
            b.setFixedHeight(
                30 if self.compact or h.height() < 790 else 32 if h.height() < 890 else 36
            )
        for name, header in self.groups.items():
            header.setVisible(not self.compact and any(h.by_key[k].group == name for k in visible))
            header.setFixedHeight(24 if h.height() < 860 else 28)
            selected = active == name and name in self.closed
            header.setChecked(selected)
            self.arrows[name].setPixmap(
                icon(
                    "chevron-right" if name in self.closed else "chevron-down",
                    BLUE if selected else MUTED,
                ).pixmap(16, 16)
            )

    def select(self, index):
        feature = self.host.pages[index]
        if not self.compact and feature.group in self.closed and self.visible_entry(feature.key):
            self.toggle(feature.group)
        for group, header in self.groups.items():
            header.setChecked(group == feature.group and group in self.closed)
        if feature.group in GROUPS and self.visible_entry(feature.key):
            self.scroll.widget().layout().activate()
            self.scroll.ensureWidgetVisible(self.pages.button(index), 0, 4)

    def sync(self):
        h = self.host
        for key, available in (
            ("import", h.local.isEnabled()),
            ("download", h.download.isEnabled()),
            ("rules", h.enabled("rules") and h.page_available(10)),
        ):
            if key in self.items:
                self.items[key].setEnabled(available)
