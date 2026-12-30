"""Default navigation and one-at-a-time activation of every bundled extension."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QPushButton

from pyshelf.app import make_app
from pyshelf.plugin.manifest import BUILTINS
from pyshelf.ui.window import Window


def run():
    app = make_app()
    with TemporaryDirectory() as tmp:

        def start(**kw):
            w = Window(QSettings(str(Path(tmp) / "local.ini"), QSettings.IniFormat), paths=[], **kw)
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()
            app.processEvents()
            return w

        def visible(w):
            return [key for key, b in w.rail.items.items() if b.isVisible()]

        fixed = ["home", "library", "environments"]
        w = start()
        m = w.plugins
        assert not m.errors and len(m.specs) == len(BUILTINS) == 14
        assert visible(w) == fixed and not m.loaded
        assert w.dashboard.catalog.rowCount() == 14
        assert not any(b.isVisible() for b in w.rail.groups.values())
        assert all(f.description and f.description != "暂无说明" for f in w.catalog)
        assert all(w.by_key[k].description in b.toolTip() for k, b in w.rail.items.items())
        assert not any(b.isVisible() for b in [w.download, w.local, w.task_button])
        w.dashboard.catalog.cellWidget(0, 3).findChild(QPushButton).click()
        app.processEvents()
        assert visible(w) == fixed + ["workbench"]
        assert w.open_feature("workbench")
        w.show_plugins()
        m.toggle(m.by_key["workbench"], False)
        for pid, (key, index) in BUILTINS.items():
            s = m.specs[pid]
            assert not w.open_feature(pid), key
            m.toggle(s, True)
            app.processEvents()
            assert visible(w) == fixed + [key], (key, visible(w))
            assert w.enabled(key) and not m.loaded
            if key in ("download", "import"):
                with patch.object(w, "run_transfer", return_value=True) as run_transfer:
                    assert w.open_feature(pid)
                    run_transfer.assert_called_once_with(key == "import", None, "", "")
            else:
                assert w.open_feature(pid), (key, m.failures)
                if index is not None:
                    assert w.stack.currentIndex() == index
                else:
                    assert w.preferences.tabs.currentWidget() is w.preferences.rules
            assert set(m.loaded) == {pid}
            assert w.show_plugins()
            m.toggle(s, False)
            assert visible(w) == fixed and not m.loaded
        center = w.preferences.plugin_center
        center.search.setText("反向引用")
        assert center.selected().key == "graph" and len(center.rows) == 1
        center.search.clear()
        m.toggle(m.by_key["editor"], True)
        assert w.open_feature("editor")
        w.editor.replace("requests==2.32.3")
        w.show_plugins()
        m.rescan()
        assert w.open_feature("editor") and "requests" in w.editor.text()
        w.editor.saved = w.editor.text()
        w.close()
        w = start()
        assert visible(w) == fixed + ["editor"] and not w.plugins.loaded
        w.close()
        w = start(safe=True)
        assert visible(w) == fixed and not w.plugins.loaded and w.show_plugins()
        w.close()
        w = start(bundled=Path(tmp) / "missing")
        assert visible(w) == fixed and w.navigate(0) and w.navigate(3) and w.show_plugins()
        w.close()
        print("Default sidebar, 14 optional plugins, descriptions, drafts and persistence passed.")


if __name__ == "__main__":
    run()
