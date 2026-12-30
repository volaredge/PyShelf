import os
from functools import lru_cache

os.environ["QT_API"] = "pyside6"
import qtawesome as qta
from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

INK, MUTED, BLUE, GREEN, ORANGE = "#18263e", "#4e627e", "#325fea", "#007468", "#a64e0d"
PALETTE = [
    (BLUE, "#eaf0ff"),
    (GREEN, "#e0f6f1"),
    (ORANGE, "#fff0de"),
    ("#7754cd", "#f0ebff"),
    ("#147fa7", "#e2f5fb"),
]


@lru_cache(maxsize=256)
def icon(name, color=MUTED):
    return qta.icon("mdi6." + name, color=color, color_disabled="#a2afc1")


def logo(size=128):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    paint = QPainter(pix)
    paint.setRenderHint(QPainter.Antialiasing)
    paint.scale(size / 64, size / 64)
    paint.setPen(Qt.NoPen)
    paint.setBrush(QColor(BLUE))
    paint.drawRoundedRect(0, 0, 64, 64, 16, 16)
    for y, c in [(32, "#95cfff"), (23, "#cfe4ff"), (14, "white")]:
        paint.setPen(QColor(BLUE))
        paint.setBrush(QColor(c))
        paint.drawPolygon(
            QPolygonF(
                [QPointF(10, y + 9), QPointF(32, y - 1), QPointF(54, y + 9), QPointF(32, y + 19)]
            )
        )
    paint.end()
    return pix


def box(parent=None, vertical=False, pad=0, gap=0):
    layout = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    layout.setContentsMargins(*((pad,) * 4 if isinstance(pad, int) else pad))
    layout.setSpacing(gap)
    return layout


def label(text, size=13, color=INK, bold=False):
    size = max(13, size + 1 if size <= 13 else size)
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(f"color:{color}; font-size:{size}px; font-weight:{'600' if bold else '400'};")
    return w


def button(text, glyph=None, role="", tip=""):
    w = QPushButton(text)
    w.setObjectName(role)
    if glyph:
        w.setIcon(icon(glyph, {"primary": "white", "soft": BLUE}.get(role, "#475c78")))
        w.setIconSize(QSize(18, 18))
    if tip:
        w.setToolTip(tip)
        w.setAccessibleName(tip)
    w.setCursor(Qt.PointingHandCursor)
    w.setMinimumHeight(35)
    return w


def tile(glyph, idx=0, size=42):
    w = QLabel()
    color, bg = PALETTE[idx]
    w.setFixedSize(size, size)
    w.setAlignment(Qt.AlignCenter)
    w.setStyleSheet(f"background:{bg}; border-radius:{int(size * 0.3)}px;")
    w.setPixmap(icon(glyph, color).pixmap(int(size * 0.58), int(size * 0.58)))
    return w


class Stat(QPushButton):
    def __init__(self, title, glyph, idx):
        super().__init__()
        self.setObjectName("stat")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(88)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(title)
        h = box(self, pad=(18, 10, 16, 10), gap=14)
        h.addWidget(tile(glyph, idx, 46))
        v = box(vertical=True, gap=0)
        self.caption = label(title, 13, MUTED)
        v.addWidget(self.caption)
        self.value = label("—", 25, INK, True)
        v.addWidget(self.value)
        h.addLayout(v)
        h.addStretch()
        arr = QLabel()
        arr.setPixmap(icon("chevron-right", "#9bacc3").pixmap(20, 20))
        h.addWidget(arr)
        for w in self.findChildren(QLabel):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)


CSS = """
QWidget { color:#142640; font-size:14px; }
QMainWindow, #canvas { background:#f4f7fc; }
QLabel { background:transparent; border:none; }
#top { background:white; border-bottom:1px solid #dee5f0; }
#rail { background:white; border-right:1px solid #dee5f0; }
#nav { text-align:left; padding:0 10px; border:0; border-radius:8px; min-height:30px; color:#344c6b; }
#nav:hover { background:#f1f5ff; color:#2351ce; }
#nav:checked { background:#e9f0ff; color:#234fda; font-weight:600; }
#nav:disabled { color:#94a4be; }
#panel, #stat { background:white; border:1px solid #dfe6f0; border-radius:12px; }
#stat { padding:0; min-height:84px; max-height:84px; }
#stat:hover { background:#fafcff; border-color:#a3bcfb; }
#stat:checked { background:#f9fbff; border:2px solid #688bf4; }
#rule { background:#e8edf5; border:none; }
QPushButton, QComboBox, QLineEdit { background:white; border:1px solid #d6dfeb;
  border-radius:7px; padding:0 12px; min-height:33px; }
QPushButton:hover,QComboBox:hover { background:#f6f9ff; border-color:#abc1ed; }
QPushButton:pressed { background:#e6eeff; }
QPushButton:focus, QLineEdit:focus,QComboBox:focus { border-color:#638aff; }
QPushButton:disabled { color:#91a0b5; background:#f3f6fa; border-color:#e5eaf3; }
#primary { color:white; background:#325fea; border-color:#325fea; font-weight:600; }
#primary:hover { background:#254ed4; }
#primary:pressed { background:#173fba; }
#primary:disabled, #soft:disabled { color:#93a3ba; background:#edf2fa; border-color:#edf2fa; }
#soft { color:#325fea; background:#ecf2ff; border-color:#ecf2ff; }
#soft:hover { background:#e1eaff; }
#flat { background:transparent; border:none; padding:0 5px; color:#344c6b; min-height:26px; }
#flat:hover { color:#325fea; background:#e7eefa; }
#flat:disabled { color:#9aa8bc; }
QListWidget {background:white;border:none;outline:none;}
QListWidget::item {padding:9px;border-radius:6px;}
QListWidget::item:selected {background:#eaf0ff;color:#234fda;}
QSpinBox {background:white;border:1px solid #d6dfeb;border-radius:6px;min-height:32px;padding:0 8px;}
QCheckBox { spacing:7px; }
QListWidget::indicator { width:16px; height:16px; }
#link { text-align:left; padding:0 7px; background:#f6f8fc; border:0; color:#2a4b77; min-height:29px; }
#link:hover { color:#325fea; background:#e9f0ff; }
#link:disabled { color:#a64e0d; }
QComboBox { padding-left:10px; }
QComboBox::drop-down { border:none; width:26px; }
QComboBox QAbstractItemView { background:white; selection-background-color:#eaf0ff; selection-color:#2149c6; padding:4px; }
QTableView { background:white; border:none; outline:none; gridline-color:#edf1f6;
 selection-background-color:#eaf1ff; selection-color:#2049c8; }
QTableView::item { border:0; border-bottom:1px solid #eff2f8; padding:0 5px; }
QTableView::item:hover { background:#f3f7ff; }
QTableView::item:selected { background:#eaf1ff; color:#2049c8; }
QHeaderView { background:#f7f9fd; border:none; }
QHeaderView::section { background:#f7f9fd; color:#384f6d; border:0; padding:8px 4px; font-size:13px; font-weight:600; }
QScrollArea, QScrollArea > QWidget > QWidget { background:white; border:none; }
QScrollBar:vertical { background:transparent; width:9px; margin:0; }
QScrollBar::handle:vertical { background:#cbd6e6; min-height:28px; border-radius:4px; }
QScrollBar::handle:vertical:hover { background:#a7b7d0; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }
QToolTip { color:white; background:#20314a; padding:5px; border:none; }
QPlainTextEdit { background:#132034; color:#dbe8ff; font-family:Consolas,'Microsoft YaHei UI'; border-radius:7px; padding:8px; }
"""
