"""Qt bootstrap and optional executable smoke test."""

import ctypes
import os
import sys

from PySide6.QtCore import (
    QSettings,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
)

from pyshelf.ui.dialogs.packages import Manager, SourceDialog
from pyshelf.ui.style import (
    BLUE,
    CSS,
    INK,
    logo,
)
from pyshelf.ui.window import Window


def make_app():
    if getattr(sys, "frozen", False) and os.name == "nt":
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    font = app.font()
    if os.name == "nt":
        font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"])
        # Let Windows align glyphs to physical pixels at the current screen DPI.
        font.setHintingPreference(QFont.PreferFullHinting)
        font.setStyleStrategy(QFont.PreferAntialias | QFont.PreferQuality)
    font.setPixelSize(14)
    palette = app.palette()
    for role, color in [
        (QPalette.Window, "#f4f7fc"),
        (QPalette.Base, "white"),
        (QPalette.Text, INK),
        (QPalette.WindowText, INK),
        (QPalette.Button, "white"),
        (QPalette.ButtonText, INK),
        (QPalette.Highlight, BLUE),
        (QPalette.HighlightedText, "white"),
        (QPalette.PlaceholderText, "#61748c"),
    ]:
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(CSS)
    app.setFont(font)
    app.setWindowIcon(QIcon(logo()))
    return app


def run():
    app = make_app()
    if "--self-test" in sys.argv:
        from PySide6.QtCore import QTemporaryDir

        test_dir = QTemporaryDir()
        window = Window(settings=QSettings(test_dir.filePath("self.ini"), QSettings.IniFormat))
    else:
        window = Window()
    if "--self-test" in sys.argv:
        window.setAttribute(Qt.WA_DontShowOnScreen)

        def verify_ui():
            if window.job:
                QTimer.singleShot(150, verify_ui)
                return
            from pyshelf.ui.dialogs.new_environment import NewEnvironment
            from pyshelf.ui.dialogs.transfer import Transfer

            expected = len(window.packages)
            if expected and "pip" in window.packages:
                window.capture("自检")
                from pyshelf.ui.features import DIAGNOSTICS, HOME

                if (
                    window.stack.currentIndex() != HOME
                    or int(window.dashboard.stats["library"].value.text()) != expected
                ):
                    app.exit(6)
                    return
                for idx in (HOME, DIAGNOSTICS, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 0):
                    window.navigate(idx)
                    if idx == 10:
                        window.preferences.tabs.setCurrentWidget(window.preferences.menu)
                    if window.stack.currentWidget().grab().isNull():
                        app.exit(5)
                        return
                for dialog in (
                    Transfer(window, False),
                    Transfer(window, True),
                    Manager(window),
                    Manager(window, True),
                    SourceDialog(window),
                    NewEnvironment(window),
                ):
                    dialog.setAttribute(Qt.WA_DontShowOnScreen)
                    dialog.show()
                    if dialog.grab().isNull():
                        app.exit(4)
                        return
                    dialog.close()
            passed = (
                expected > 0
                and window.table.rowCount() == expected
                and window.current in window.packages
                and window.stats[0].height() >= 80
                and not window.grab().isNull()
            )
            window.store.db.close()
            app.exit(0 if passed else 2)

        QTimer.singleShot(300, verify_ui)
        QTimer.singleShot(40000, lambda: app.exit(3))
    window.show()
    return app.exec()
