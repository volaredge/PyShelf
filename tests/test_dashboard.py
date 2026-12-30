"""Verify startup, real navigation, group controls, offline and scan transitions."""

import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest

from pyshelf.app import make_app
from pyshelf.services import workbench
from pyshelf.ui.features import DIAGNOSTICS, GROUPS, HOME
from pyshelf.ui.pages.dashboard import findings
from tests.full_profile import full_window as Window


def run():
    app = make_app()
    with TemporaryDirectory() as folder:
        base = Path(folder)

        def start(paths):
            w = Window(QSettings(str(base / "settings.ini"), QSettings.IniFormat), paths=paths)
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()
            app.processEvents()
            return w

        def wait():
            deadline = time.monotonic() + 40
            while w.job or w.background or w.tasks.active():
                assert time.monotonic() < deadline
                app.processEvents()
                time.sleep(0.02)
            app.processEvents()

        def click(t, i):
            QTest.mouseClick(
                t.viewport(), Qt.LeftButton, Qt.NoModifier, t.visualItemRect(t.item(i, 0)).center()
            )
            app.processEvents()

        w = start([])
        d = w.dashboard
        assert w.stack.currentIndex() == HOME and d.pick.isVisible()
        assert d.stats["library"].value.text() == "—" and d.ring.counts is None
        assert not d.quick["import"].isEnabled() and not d.reload.isEnabled()
        assert not w.rail.scroll.verticalScrollBar().maximum()
        assert tuple(w.rail.groups) == GROUPS
        w.rail.groups["项目工作区"].click()
        assert w.nav.button(12).isHidden()
        w.resize(1000, 660)
        app.processEvents()
        assert w.rail.compact and w.nav.button(12).isVisible()
        w.resize(1290, 810)
        app.processEvents()
        assert w.nav.button(12).isHidden()
        assert w.close()

        w = start([sys.executable])
        wait()
        d = w.dashboard
        assert w.nav.button(12).isHidden()
        assert int(d.stats["library"].value.text()) == len(w.packages) > 0
        assert d.stats["environments"].value.text() == "1"
        assert d.no_projects.isVisible() and d.history.rowCount()
        for i in range(5):
            root = base / f"Demo{i}"
            root.mkdir()
            item = workbench.detect(root)
            item.update(exe=sys.executable, opened=100 + i)
            w.workbench.register([item])
        with patch.object(
            workbench, "describe", side_effect=AssertionError("homepage checked the disk")
        ):
            d.refresh()
        assert d.stats["workbench"].value.text() == "5" and d.projects.rowCount() == 4
        assert d.projects.item(0, 0).text().strip() == "Demo4"
        w.workbench.search.setText("nonexistent")
        w.workbench.filters.button(1).click()
        click(d.projects, 1)
        assert w.stack.currentIndex() == 12 and w.nav.button(12).isVisible()
        assert w.workbench.items[w.workbench.selected()]["name"] == "Demo3"
        assert not w.job
        w.navigate(HOME)
        w.record("保存快照", "成功", "one")
        w.record("保存快照", "成功", "two")
        assert w.open_feature("pyshelf.history")
        w.stack.currentWidget().search.setText("xyz")
        w.navigate(HOME)
        app.processEvents()
        click(d.history, 1)
        assert w.stack.currentIndex() == 5 and w.stack.widget(5).detail.toPlainText().endswith(
            "one"
        )

        w.navigate(HOME)
        w.search.setText("never-match")
        d.stats["library"].click()
        assert w.stack.currentIndex() == 0 and not w.search.text()
        w.navigate(HOME)
        w.packages["pip"]["deps"] = [
            ("absent", "absent>=1", "未安装"),
            ("pip", "pip==1", "已装 25"),
        ]
        w.locks = {"pip": "==0.1"}
        w.data["errors"] = ["test warning"]
        d.refresh()
        assert all(n >= 1 for n in d.ring.counts)
        assert int(d.stats["diagnostics"].value.text()) == len(findings(w.data, w.locks))
        d.categories[1].click()
        assert w.stack.currentIndex() == DIAGNOSTICS
        assert w.diagnostics.rows and all(row[0] == 1 for row in w.diagnostics.rows)
        w.diagnostics.view.click()
        assert w.stack.currentIndex() == 0
        w.navigate(HOME)
        d.stats["diagnostics"].click()
        assert w.diagnostics.category.currentIndex() == 0
        w.diagnostics.rescan.click()
        wait()
        assert "test warning" not in w.data["errors"]
        w.rail.items["rules"].click()
        assert w.preferences.tabs.currentWidget() is w.preferences.rules
        w.preferences.offline.setChecked(True)
        w.navigate(HOME)
        assert w.rail.items["download"].isHidden() and d.quick["import"].isEnabled()
        with patch.object(w, "transfer") as transfer:
            d.quick["import"].click()
            w.rail.items["import"].click()
            assert transfer.call_count == 2
            transfer.assert_called_with(True)
        with patch.object(w.workbench, "add") as add:
            d.quick["workbench"].click()
            add.assert_called_once()
        w.navigate(10)
        m = w.preferences.menu
        w.preferences.tabs.setCurrentWidget(m)
        m.group.setCurrentText("项目工作区")
        m.change_group("visible", False)
        m.group.setCurrentText("依赖管理")
        m.change_group("enabled", False)
        m.controls["library"]["enabled"].setChecked(False)
        assert w.shown("workbench") and w.enabled("diagnostics")
        m.apply.click()
        assert w.rail.groups["项目工作区"].isHidden()
        assert not w.rail.items["rules"].isEnabled() and not w.preferences.tabs.isTabEnabled(2)
        w.navigate(HOME)
        assert d.stats["workbench"].isHidden() and d.panels["diagnostics"].isHidden()
        assert not w.navigate(DIAGNOSTICS) and not w.find_shortcut.isEnabled()
        assert w.close()
        w = start([])
        assert w.stack.currentIndex() == HOME and not w.enabled("library") and not w.shown("editor")
        assert w.rail.items["download"].isHidden()
        w.close()
        print(
            "Dashboard, history, recent projects, filtered details, menu groups and offline mode passed."
        )


if __name__ == "__main__":
    run()
