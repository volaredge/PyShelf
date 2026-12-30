"""Offline policy, health assessment and actual Qt file-drop events."""

import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from pyshelf.app import make_app
from pyshelf.services import core, health, offline, sources, updates, workbench
from pyshelf.ui.dialogs.health import HealthDialog
from tests.fixtures import wheel
from tests.full_profile import full_window as Window


def run():
    app = make_app()

    def wait():
        end = time.monotonic() + 45
        for _ in range(5):
            app.processEvents()
        while w.job or w.background or w.drops.pending or w.tasks.active():
            assert time.monotonic() < end, w.status.text()
            app.processEvents()
            time.sleep(0.02)
        app.processEvents()

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        ini = str(root / "settings.ini")

        def start():
            win = Window(QSettings(ini, QSettings.IniFormat), paths=[sys.executable])
            win.setAttribute(Qt.WA_DontShowOnScreen)
            win.show()
            return win

        w = start()
        wait()

        def drop(*paths):
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
            args = (Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            target = w.stack.currentWidget()
            event = QDragEnterEvent(QPoint(4, 4), *args)
            QApplication.sendEvent(w, event)
            assert event.isAccepted(), target
            end = QDropEvent(QPointF(4, 4), *args)
            QApplication.sendEvent(w, end)
            assert end.isAccepted()
            wait()

        p = w.workbench
        w.tasks.toggle()
        internet = w.tasks.submit("network", lambda *_: 1, requires=("download",))
        w.preferences.offline.setChecked(True)
        assert core.offline_only and internet.state == "已取消"
        assert not w.tasks.submit("network", lambda *_: 1, requires=("source",))
        w.tasks.toggle()
        assert not w.check.isEnabled() and not w.install.isEnabled()
        assert (
            w.local.isEnabled()
            and not w.download.isEnabled()
            and not w.repository.online.isEnabled()
        )
        w.check_updates()
        w.manage()
        w.transfer(False)
        assert not w.job and w.offline_badge.isVisible()
        with patch.dict(
            os.environ,
            PIP_FIND_LINKS="https://example.invalid",
            PIP_INDEX_URL="http://example.invalid/",
        ):
            env = core.clean_env()
            assert env["PIP_NO_INDEX"] == "1" and env["PIP_CONFIG_FILE"] == os.devnull
            assert "PIP_FIND_LINKS" not in env and "PIP_INDEX_URL" not in env
        with (
            patch("subprocess.Popen", side_effect=AssertionError("unexpected pip")),
            patch.object(sources, "build_opener", side_effect=AssertionError("unexpected request")),
        ):
            for call in [
                lambda: core.clean_env("http://example.invalid/simple"),
                lambda: sources.probe("http://example.invalid/simple", "pip", 1),
                lambda: offline.run_pip(sys.executable, [], print, lambda: False, False),
                lambda: updates.query(None, None, None, None, None),
            ]:
                try:
                    call()
                except PermissionError:
                    pass
                else:
                    raise AssertionError("network policy bypass")
        pkg = root / "Example"
        pkg.mkdir()
        req = pkg / "requirements.txt"
        req.write_text("pyshelf-missing-test>=1,<3\npackaging==0.1\n# ignore\n", encoding="utf8")
        drop(req)
        assert w.editor.path == req and w.stack.currentIndex() == 11
        with patch.object(p, "add") as add:
            drop(pkg)
            add.assert_called_once_with(str(pkg))
        row = workbench.detect(pkg)
        row["exe"] = sys.executable
        p.register([row])
        with (
            patch.object(w.editor, "text", return_value="unsaved"),
            patch.object(QMessageBox, "question", return_value=QMessageBox.No) as ask,
        ):
            p.check_button.click()
            assert ask.called and not w.job and not p.pending
        reports = []
        with patch.object(p, "show_health", side_effect=lambda *args: reports.append(args)):
            p.check_button.click()
            wait()
            p.repair_button.click()
            wait()
        assert len(reports) == 2 and reports[1][2] and not reports[0][2], w.status.text()
        result = reports[0][1]
        assert any("pyshelf-missing-test" in line for line in result["fixes"])
        assert "no such option" not in result["pip_log"], result["pip_log"]
        dlg = HealthDialog(p, row, result)
        out = pkg / "requirements-repair.txt"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(out), "")):
            dlg.save()
        assert out.read_text(encoding="utf8") == health.repair_text(result)
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(req), "")),
            patch.object(QMessageBox, "warning") as warn,
        ):
            dlg.save()
            assert warn.called
        assert "# ignore" in req.read_text()
        dlg.close()
        single = pkg / "demo.py"
        single.write_text("import requests\nraise RuntimeError('never execute')", encoding="utf8")
        (pkg / "other.py").write_text("import additional")
        drop(single)
        assert [r["module"] for r in w.projects.rows] == ["requests"]
        with patch.object(w, "transfer") as transfer:
            (pkg / "bundle.zip").touch()
            drop(pkg / "bundle.zip")
            transfer.assert_called_once_with(True, folder=str(pkg / "bundle.zip"))
        with (
            patch.object(w.drops, "confirm", return_value=False),
            patch.object(w, "use_interpreter") as use,
        ):
            drop(Path(sys.executable))
            assert not use.called
        src = root / "src"
        src.mkdir()
        wheel(src, "1.0")
        wheel(src, "2.0")
        dest = root / "warehouse"
        dest.mkdir()
        w.prefs.values["repository"] = str(dest)
        with patch.object(w.drops, "confirm", return_value=True):
            drop(next(src.glob("*-2.0-*.whl")))
        assert len(list(dest.glob("*.whl"))) == 1 and w.repository.rows[0]["version"] == "2.0"
        data = dict(
            env=w.data["env"],
            packages={
                "parent": dict(
                    version="1.0", requires=["missing>=2", "addon; extra == 'fast'", "parent"]
                )
            },
        )
        result = health.assess(
            "parent[fast]\nunused; python_version < '2'\nfoo==1\nbar==1\nbar==2\n-r bad.txt\nx @ https://example.invalid/pkg",
            data,
            {"foo": "==2"},
        )
        assert set(result["fixes"]) == {"missing>=2", "addon"}, result
        for hint in ("直接地址", "无法解析声明", "版本锁", "bar"):
            assert any(hint in note for note in result["notes"]), result
        data["packages"]["consumer"] = dict(
            version="1.0", deps=[("missing", "missing<2", "未安装")]
        )
        conflict = health.assess("missing>=2", data, {})
        assert not conflict["fixes"] and "consumer" in conflict["notes"][0]
        assert w.close()
        w = start()
        wait()
        assert core.offline_only and not w.source.isEnabled()
        w.preferences.offline.setChecked(False)
        assert not core.offline_only and w.check.isEnabled()
        w.close()
        print(
            "Network policy, queued tasks, persisted mode, project check, repair, drag/drop and wheel selection passed."
        )


if __name__ == "__main__":
    run()
