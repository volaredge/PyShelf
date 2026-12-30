"""Local fixture projects only. No network and no user preferences."""

import sys
import tempfile
import time
import venv
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from pyshelf.app import make_app
from pyshelf.services import workbench
from pyshelf.services.policy import identity
from pyshelf.ui.dialogs.project import ProjectDialog, Review
from tests.full_profile import full_window as Window


def run():
    app = make_app()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base = root / "工作目录"
        first = base / "Team" / "Alpha"
        second = base / "Beta"
        ignored = base / "build" / "test"
        repo = root / "wheels"
        for path in [first, second, ignored, repo]:
            path.mkdir(parents=True)
        (ignored / "setup.py").touch()
        (first / "main.py").write_text(
            'import requests\nraise Exception("never execute")', encoding="utf8"
        )
        req = first / "requirements.txt"
        req.write_text("# 说明\nrequests>=2\n", encoding="utf8")
        (first / "pyproject.toml").touch()
        toml = second / "pyproject.toml"
        toml.write_text(
            '[project]\nname="Beta"\ndependencies=["rich","httpx>=0.26"]', encoding="utf8"
        )
        venv.create(str(first / ".venv"), with_pip=False)
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")):
            rows, skipped, limited = workbench.discover(base, set())
            assert not skipped and not limited and len(rows) == 2, rows
            assert rows[0]["manifest"] == str(req) and Path(rows[0]["exe"]).is_file()
            assert len(workbench.discover(base, {identity(first)})[0]) == 1
            if sys.version_info >= (3, 11):
                assert workbench.read_manifest(toml) == ("rich\nhttpx>=0.26\n", None)

        def wait():
            end = time.monotonic() + 60
            for _ in range(4):
                app.processEvents()
            while w.job or w.background or w.tasks.active():
                assert time.monotonic() < end, w.status.text()
                app.processEvents()
                time.sleep(0.02)
            app.processEvents()

        def start():
            win = Window(
                QSettings(str(root / "ui.ini"), QSettings.IniFormat), paths=[sys.executable]
            )
            win.setAttribute(Qt.WA_DontShowOnScreen)
            win.show()
            return win

        w = start()
        wait()
        assert w.navigate(12)
        p = w.workbench
        with (
            patch.object(QFileDialog, "getExistingDirectory", return_value=str(base)),
            patch.object(Review, "exec", return_value=True),
        ):
            p.discover()
            wait()
        a, b = identity(first), identity(second)
        assert set(p.items) == {a, b}
        assert w.env.currentData() == sys.executable
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(first)):
            p.add()
        assert len(p.items) == 2 and p.selected() == a
        dlg = ProjectDialog(p, p.items[a], True)
        dlg.fields["tags"].setText("自动化")
        dlg.fields["repo"].setText(str(repo))
        dlg.save()
        assert dlg.result()
        p.register([dlg.row], a)
        p.favorite()
        p.search.setText("自动化")
        assert p.visible_keys == [a]
        p.search.clear()
        p.filters.button(1).click()
        assert p.visible_keys == [a]
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            p.launch("open")
        assert not p.active and w.env.currentData() == sys.executable
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            p.launch("open")
            wait()
        assert p.active == a and w.env.currentData() == rows[0]["exe"] and w.data["venv"]
        assert w.projects.root.text() == str(first) and p.isEnabled()
        assert w.editor.path == req
        assert sys.version.split(".")[0] + "." + sys.version.split(".")[1] in p.info[a]["env"]
        p.launch("analyse")
        wait()
        assert w.stack.currentIndex() == 6 and w.projects.rows[0]["module"] == "requests"
        w.navigate(12)
        p.launch("repo")
        wait()
        assert w.stack.currentIndex() == 7 and w.repository.path.text() == str(repo)
        assert not w.prefs.values["repository"] and not w.repository.online.isChecked()
        w.repository.specs.setPlainText("pytest")

        w.navigate(12)
        p.launch("edit")
        assert w.stack.currentIndex() == 11 and w.editor.path == req
        w.editor.input.setText("pytest")
        w.editor.append()
        w.navigate(12)
        p.filters.button(0).click()
        p.refresh(b)
        dlg = ProjectDialog(p, p.items[b], True)
        dlg.fields["exe"].setText(sys.executable)
        dlg.save()
        p.register([dlg.row], b)
        if sys.version_info >= (3, 11):
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
                p.launch("edit")
                wait()
            assert "pytest" in w.editor.text() and w.stack.currentWidget() == p
            assert w.env.currentData() == rows[0]["exe"]
            with patch.object(
                QMessageBox, "question", side_effect=[QMessageBox.Discard, QMessageBox.Yes]
            ):
                p.launch("edit")
                wait()
            assert w.editor.path is None and w.editor.text() == "rich\nhttpx>=0.26\n"
            assert not w.repository.project_path and "dependencies=" in toml.read_text()
            assert not w.repository.specs.toPlainText()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            assert w.close()
        w = start()
        wait()
        w.navigate(12)
        p = w.workbench
        assert p.items[a]["favorite"] and p.items[a]["opened"] and p.items[a]["tags"] == "自动化"
        p.refresh(a)
        assert p.selected() == a
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            p.remove()
        assert a in p.items
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            p.remove()
        assert a not in p.items and req.exists() and repo.is_dir() and Path(rows[0]["exe"]).exists()
        toml.rename(second / "alternate.toml")
        p.refresh()
        assert "清单失效" in p.info[b]["issues"]
        w.close()
    print(
        "Workbench discovery, registration, filtering, interpreter switch, handoffs and persistence passed."
    )


if __name__ == "__main__":
    run()
