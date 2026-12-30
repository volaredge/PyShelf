"""Check asynchronous startup, version sorting, scrolling and view invalidation."""

import tempfile
import time
from pathlib import Path
from threading import Event, get_ident
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import QPushButton

from pyshelf.app import make_app
from pyshelf.ui.window import Window


def run():
    app = make_app()
    gui = get_ident()

    def wait_until(done):
        limit = time.monotonic() + 10
        while not done():
            app.processEvents()
            time.sleep(0.001)
            assert time.monotonic() < limit

    with tempfile.TemporaryDirectory() as tmp:

        def start(paths=None):
            win = Window(
                QSettings(str(Path(tmp) / "profile.ini"), QSettings.IniFormat), paths=paths
            )
            win.setAttribute(Qt.WA_DontShowOnScreen)
            win.show()
            app.processEvents()
            return win

        gate = Event()
        threads = []

        def slow():
            threads.append(get_ident())
            gate.wait(3)
            return []

        with patch("pyshelf.services.core.discover", side_effect=slow):
            w = start()
            wait_until(lambda: bool(threads))
            assert threads[-1] != gui and w.discovery
            QTimer.singleShot(0, gate.set)
            wait_until(lambda: w.background is None)
            assert gate.is_set() and not w.job
        try:
            d = w.dashboard
            d.plugin_search.setText("版本冲突")
            assert sum(not d.catalog.isRowHidden(i) for i in range(d.catalog.rowCount())) == 1
            d.plugin_search.clear()
            assert w.navigate(0)
            w.packages = {}
            for i in range(1500):
                key = f"demo-{i:04d}"
                w.packages[key] = dict(
                    key=key,
                    name=key,
                    version=f"1.{i}.0",
                    summary="本地库",
                    inherited=i % 2 == 1,
                    latest="",
                    issues=[],
                    origin="公共",
                    path=tmp,
                    used=[],
                    deps=[],
                    source="",
                )
            w.packages["demo-0000"]["used"] = list(w.packages)[1:51]
            w.data = {"packages": w.packages, "venv": True, "shared": True}
            w.fill()
            model = w.package_model
            assert len(model.keys) == 1500 and w.current == "demo-0000"
            assert len(w.scroll.widget().findChildren(QPushButton, "link")) == 20
            next(
                b
                for b in w.scroll.widget().findChildren(QPushButton)
                if b.text().startswith("显示更多")
            ).click()
            assert len(w.scroll.widget().findChildren(QPushButton, "link")) == 40
            original = w.scroll.widget()
            w.search.setText("DEMO_00")
            assert w.scroll.widget() is original and len(model.keys) == 100
            head = w.table.horizontalHeader()
            head.setSortIndicator(1, Qt.DescendingOrder)
            assert model.keys[0] == "demo-0099" and model.keys[-1] == w.current == "demo-0000"
            assert w.table.currentIndex().data(Qt.UserRole) == w.current
            w.scope.setCurrentIndex(2)
            assert len(model.keys) == 50 and w.current == "demo-0099"
            w.search.setText("unmatched")
            assert not w.current and not model.keys and w.empty.isVisible()
            w.go("demo-0002")
            assert (
                w.current == "demo-0002" and w.table.currentIndex().data(Qt.UserRole) == w.current
            )
            w.packages[w.current]["latest"] = "2.0"
            w.checked = True
            w.fill(w.current)
            w.filter_mode(1)
            assert model.keys == ["demo-0002"] and w.upgrade_count == 1
            w.resize(1000, 660)
            app.processEvents()
            assert w.split.sizes()[0] >= 520 and w.split.sizes()[1] >= 294
            w.split.moveSplitter(535, 1)
            assert w.settings.contains("library/split")
        finally:
            w.close()
        gate.clear()
        with patch("pyshelf.services.core.discover", side_effect=slow):
            w = start()
            assert w.discovery
            w.close()
            gate.set()
            wait_until(lambda: w.discovery is None)
            assert not w.isVisible() and not w.job
        print(
            "Background discovery, package model, filtering, sorting, paging and compact layout passed."
        )


if __name__ == "__main__":
    run()
