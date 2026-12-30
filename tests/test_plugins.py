"""Independent plugin discovery, loading, policy, error and removal tests."""

import json
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PySide6.QtCore import QSettings, Qt

from pyshelf.app import make_app
from pyshelf.plugin.manifest import read_manifest
from pyshelf.ui.window import Window
from scripts.build_plugin import build

ENTRY = """from pyshelf.sdk import Plugin
from PySide6.QtWidgets import QLabel

class Extension(Plugin):
    def on_enable(self):
        self.context.subscribe('example',lambda n: self.context.save('count',n))
        self.context.provide('answer',42)
    def create_page(self):
        return QLabel('Works')
    def on_disable(self):
        self.context.save('disabled',True)
    def on_unload(self):
        self.context.save('unloaded',True)
"""


def run():
    app = make_app()
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        folder = base / "plugins"
        folder.mkdir()

        def sample(name, code=ENTRY, **params):
            path = folder / name
            path.mkdir(exist_ok=True)
            metadata = (
                dict(id="demo." + name, name=name, version="1.0.0", api_version="1.0") | params
            )
            (path / "plugin.json").write_text(json.dumps(metadata), encoding="utf8")
            (path / "plugin.py").write_text(code, encoding="utf8")
            return path

        def start(**kw):
            win = Window(QSettings(str(base / "test.ini"), QSettings.IniFormat), paths=[], **kw)
            win.setAttribute(Qt.WA_DontShowOnScreen)
            win.show()
            app.processEvents()
            return win

        source = sample("preview")
        sample("dependent", dependencies={"demo.preview": ">=1"})
        sample("missing", dependencies={"demo.other": ">=1"})
        sample("future", api_version="99")
        sample("broken", "raise RuntimeError('load failed')")
        sample("online", permissions=["network"])
        sample("cyclea", dependencies={"demo.cycleb": ""})
        sample("cycleb", dependencies={"demo.cyclea": ""})
        sample("invalid", id="pyshelf.graph")
        bad = BytesIO()
        with ZipFile(bad, "w") as z:
            z.writestr("../extra", "data")
        (folder / "bad.pysplugin").write_bytes(bad.getvalue())
        w = start()
        try:
            m = w.plugins
            assert not m.loaded and len(m.errors) == 2, m.errors
            assert {k for k, b in w.rail.items.items() if b.isVisible()} == {
                "home",
                "library",
                "environments",
            }
            assert not w.open_feature("pyshelf.graph")
            assert not m.loaded
            m.enable_builtins()
            assert not (base / "extra").exists()
            assert m.status(m.specs["demo.future"])[0] == "不兼容"
            assert w.show_plugins()
            assert not w.open_feature("demo.preview")
            assert not w.shown("demo.preview")
            for pid in ("preview", "dependent", "missing", "broken", "online", "cyclea", "cycleb"):
                m.toggle(m.specs["demo." + pid], True)
            assert w.shown("demo.preview") and not m.loaded
            assert not w.enabled("demo.missing") and not w.enabled("demo.cyclea")
            assert w.open_feature("demo.dependent")
            assert w.stack.currentWidget().text() == "Works"
            assert m.loaded["demo.dependent"][1].service("demo.preview", "answer") == 42
            m.emit("example", 3)
            assert w.prefs.read("plugin.demo.preview", "count") == 3
            w.show_plugins()
            m.toggle(m.specs["demo.preview"], False)
            assert not m.loaded and not w.shown("demo.dependent")
            assert w.prefs.read("plugin.demo.preview", "disabled") and w.prefs.read(
                "plugin.demo.preview", "unloaded"
            )
            m.emit("example", 7)
            assert w.prefs.read("plugin.demo.preview", "count") == 3
            assert not w.open_feature("demo.broken")
            assert "load failed" in m.failures["demo.broken"]
            assert w.open_feature("pyshelf.history")
            assert w.open_feature("pyshelf.graph")
            w.show_plugins()
            m.toggle(m.specs["pyshelf.history"], False)
            w.navigate(13)
            assert not w.shown("history") and w.dashboard.panels["history"].isHidden()
            w.show_plugins()
            m.toggle(m.specs["pyshelf.history"], True)
            assert w.open_feature("demo.online")
            w.show_plugins()
            w.preferences.offline.setChecked(True)
            assert not w.enabled("demo.online") and "demo.online" not in m.loaded
            m.toggle(m.specs["demo.preview"], True)
            (source / "plugin.py").write_text(ENTRY + "\n# changed", encoding="utf8")
            m.rescan()
            assert w.preferences.tabs.currentWidget() is w.preferences.plugin_center
            assert not w.enabled("demo.preview") and not m.trusted(m.specs["demo.preview"])
            path = build(Path("examples/environment_summary"), base / "dist")
            s = read_manifest(path)
            assert not m.install(path, lambda _: False)
            assert s.id not in m.specs
            with patch.object(w.preferences.plugin_center, "confirm", return_value=True):
                w.drops.dispatch([path])
            assert w.open_feature(s.id) and w.stack.currentWidget().grid.rowCount() == 0
            assert w.rail.items[s.id].isVisible()
        finally:
            w.close()
        w = start()
        try:
            assert w.open_feature(s.id)
            w.show_plugins()
            backup = w.plugins.remove(w.plugins.specs[s.id])
            assert backup.is_file() and s.id not in w.rail.items
            assert not w.enabled(s.id)
        finally:
            w.close()
        w = start(safe=True)
        assert not w.open_feature("pyshelf.graph") and not w.plugins.loaded
        assert w.show_plugins() and not w.preferences.plugin_center.add.isEnabled()
        w.close()
        w = start(bundled=base / "empty")
        assert not w.shown("history") and w.navigate(0) and w.navigate(13)
        assert w.show_plugins() and not w.plugins.loaded
        w.close()
        # A 4.8 menu distinguishes visibility from disabling the page.
        legacy = {
            "graph": {"enabled": False, "visible": True},
            "history": {"enabled": True, "visible": False},
            "storage": {"enabled": False, "visible": False},
        }
        w = start()
        w.prefs.save("menu", "features", legacy)
        w.close()
        w = start()
        try:
            for key, controls in legacy.items():
                assert w.enabled(key) == controls["enabled"]
                assert w.shown(key) == controls["visible"]
            assert not w.open_feature("pyshelf.graph")
            assert not w.open_feature("pyshelf.storage")
            assert not w.plugins.loaded
            assert w.open_feature("pyshelf.history")
            assert w.show_plugins()
            menu = w.preferences.menu
            menu.controls["graph"]["enabled"].setChecked(True)
            menu.save()
            assert w.open_feature("pyshelf.graph")
        finally:
            w.close()
        w = start()
        try:
            assert w.enabled("graph") and not w.shown("history") and not w.enabled("storage")
        finally:
            w.close()
        assert not any(k.startswith("_pyshelf_") for k in sys.modules)
        print(
            "Lazy plugins, trust, install, events, dependency checks, errors, removal and safe mode passed."
        )


if __name__ == "__main__":
    run()
