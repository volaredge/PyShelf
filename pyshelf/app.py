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

from pyshelf import APP_NAME, __version__
from pyshelf.ui.dialogs.about import AboutDialog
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
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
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


def verify_extension(window, base):
    """Use only the shipped example and a disposable profile for this smoke test."""
    from pathlib import Path
    from zipfile import ZipFile

    source = Path(__file__).resolve().parents[1] / "examples" / "environment_summary"
    path = Path(base) / "sample.pysplugin"
    with ZipFile(path, "w") as pkg:
        for name in ("plugin.py", "plugin.json"):
            pkg.write(source / name, name)
    mgr = window.plugins
    window.show_plugins()
    key = mgr.install(path, lambda s: s.id == "demo.environment-summary")
    if not key or not window.open_feature(key):
        return False
    if window.stack.currentWidget().grid.rowCount() != min(20, len(window.packages)):
        return False
    window.show_plugins()
    spec = mgr.specs[key]
    mgr.toggle(spec, False)
    if window.shown(key) or key in mgr.loaded:
        return False
    mgr.toggle(spec, True)
    if not window.open_feature(key):
        return False
    window.show_plugins()
    mgr.remove(spec)
    return key not in window.rail.items and key not in mgr.specs


def run():
    if "--version" in sys.argv and sys.stdout is not None:
        print(f"{APP_NAME} {__version__}")
        return 0
    app = make_app()
    if "--about" in sys.argv or "--version" in sys.argv:
        AboutDialog().exec()
        return 0
    if "--self-test" in sys.argv:
        from PySide6.QtCore import QTemporaryDir

        test_dir = QTemporaryDir()
        window = Window(settings=QSettings(test_dir.filePath("self.ini"), QSettings.IniFormat))
    else:
        window = Window(safe="--safe-mode" in sys.argv)
    if "--self-test" in sys.argv:
        window.setAttribute(Qt.WA_DontShowOnScreen)

        def verify_ui():
            if window.discovery or window.job:
                QTimer.singleShot(150, verify_ui)
                return
            from pyshelf.ui.dialogs.new_environment import NewEnvironment
            from pyshelf.ui.dialogs.transfer import Transfer

            expected = len(window.packages)
            if expected and "pip" in window.packages:
                window.capture("自检")
                from pyshelf.plugin.manifest import BUILTINS

                if set(window.plugins.specs) != set(BUILTINS) or window.plugins.errors:
                    app.exit(8)
                    return
                if {key for key, btn in window.rail.items.items() if not btn.isHidden()} != {
                    "home",
                    "library",
                    "environments",
                }:
                    app.exit(10)
                    return
                window.plugins.enable_builtins()
                from pyshelf.ui.features import DIAGNOSTICS, HOME

                if (
                    window.stack.currentIndex() != HOME
                    or int(window.dashboard.stats["library"].value.text()) != expected
                ):
                    app.exit(6)
                    return
                for idx in (HOME, DIAGNOSTICS, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 0):
                    if not window.navigate(idx):
                        app.exit(7)
                        return
                    if idx == 10:
                        window.preferences.tabs.setCurrentWidget(window.preferences.menu)
                    if window.stack.currentWidget().grab().isNull():
                        app.exit(5)
                        return
                try:
                    if not verify_extension(window, test_dir.path()):
                        app.exit(9)
                        return
                except Exception as exc:
                    print("Plugin self-test:", exc)
                    app.exit(9)
                    return
                for dialog in (
                    AboutDialog(window),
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
                and window.package_model.rowCount() == expected
                and window.current in window.packages
                and window.stats[0].height() >= 80
                and not window.grab().isNull()
            )
            window.plugins.shutdown()
            window.store.db.close()
            app.exit(0 if passed else 2)

        QTimer.singleShot(300, verify_ui)
        QTimer.singleShot(40000, lambda: app.exit(3))
    window.show()
    return app.exec()
