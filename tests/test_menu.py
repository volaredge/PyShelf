"""Run with python -m tests.test_menu. All settings live in a disposable directory."""

import tempfile
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QLabel, QPushButton

from pyshelf.app import make_app
from pyshelf.ui.features import normalize
from pyshelf.ui.pages.projects import send
from tests.full_profile import full_window as Window


def run():
    app = make_app()
    assert normalize({"settings": {"enabled": False}, "logs": "bad"}) == normalize()
    with tempfile.TemporaryDirectory() as tmp:

        def start():
            w = Window(QSettings(str(Path(tmp) / "settings.ini"), QSettings.IniFormat), paths=[])
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()
            app.processEvents()
            return w, w.preferences.menu

        w, m = start()
        assert w.features == normalize(catalog=w.catalog) and not m.apply.isEnabled()
        assert not any(
            "作者" in widget.text() for widget in w.findChildren(QLabel) if widget.isVisible()
        )
        assert w.table.fontInfo().pixelSize() >= 14
        assert w.status.fontInfo().pixelSize() >= 13
        w.settings_button.click()
        w.preferences.tabs.setCurrentWidget(m)
        assert not m.controls["settings"]["enabled"].isEnabled()
        m.controls["graph"]["enabled"].click()
        assert w.enabled("graph")
        m.undo.click()
        assert not m.apply.isEnabled()
        repository = w.repository
        w.tasks.toggle()
        entry = w.tasks.submit("等待下载", lambda *_: None, requires=("download",))
        for key in ["home", "library", "source", "tasks", "logs", "settings"]:
            m.controls[key]["visible"].click()
        for key in ["graph", "download", "repository", "import"]:
            m.controls[key]["enabled"].click()
        m.apply.click()
        assert entry.state == "等待中" and "继续队列" in m.note.text()
        m.controls["tasks"]["visible"].click()
        m.apply.click()
        assert entry.state == "已取消"
        w.tasks.toggle()
        m.controls["tasks"]["visible"].click()
        m.apply.click()
        assert not w.nav.button(1).isEnabled() and not w.nav.button(1).isHidden()
        assert w.nav.button(0).isHidden() and w.find_shortcut.isEnabled()
        assert not w.navigate(1) and w.stack.currentIndex() == 10
        assert w.task_button.isHidden() and w.source.isHidden() and w.log_button.isHidden()
        assert not w.preferences.tabs.isTabVisible(1)
        assert not repository.online.isEnabled()
        assert not w.top_rule.isHidden()
        w.search_library()
        assert w.stack.currentIndex() == 0
        assert w.navigate(6)
        send(w.projects, "repository", "numpy")
        assert not repository.specs.toPlainText() and w.stack.currentIndex() == 6
        assert w.navigate(9) and not w.tasks.retry.isEnabled()
        w.tasks.repeat()
        assert len(w.tasks.entries) == 1
        w.close()
        w, m = start()
        assert w.stack.currentIndex() == 3 and not w.enabled("download")
        w.settings_button.click()
        assert w.stack.currentIndex() == 10
        for key, switches in m.controls.items():
            for control in switches.values():
                if control.isEnabled():
                    control.setChecked(False)
        m.apply.click()
        assert w.rail.isHidden() and w.settings_button.isEnabled()
        assert not w.find_shortcut.isEnabled() and w.top_rule.isHidden()
        assert not w.navigate(0)
        assert not w.tasks.submit("被阻止", lambda *_: None, requires=("projects",))
        w.close()
        w, m = start()
        assert w.stack.currentWidget() == w.preferences and w.preferences.tabs.currentWidget() == m
        assert w.rail.isHidden()
        next(b for b in m.findChildren(QPushButton) if b.text() == "恢复默认").click()
        m.apply.click()
        assert w.features == normalize(catalog=w.catalog) and w.rail.isVisible()
        assert w.preferences.tabs.isTabVisible(1) and w.preferences.tabs.isTabEnabled(1)
        for i in w.pages:
            assert w.nav.button(i).isVisible() and w.nav.button(i).isEnabled()
        w.close()
        print("Menu controls, navigation, queue, persistence and recovery passed.")


if __name__ == "__main__":
    run()
