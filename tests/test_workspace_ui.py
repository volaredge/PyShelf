"""Exercise queue scheduling, project handoff, preferences and predictable cancellation."""

import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from pyshelf.app import make_app
from pyshelf.services import policy
from pyshelf.ui.dialogs.packages import Manager, SourceDialog
from pyshelf.ui.dialogs.transfer import Transfer
from tests.fixtures import make_parent, wheel
from tests.full_profile import full_window as Window


def run():
    app = make_app()

    def wait(w):
        end = time.monotonic() + 45
        for _ in range(4):
            app.processEvents()
        while w.job or w.background or w.tasks.active():
            app.processEvents()
            assert time.monotonic() < end, w.log_box.toPlainText()
            time.sleep(0.015)
        app.processEvents()

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(os.environ, {"PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1"}),
    ):
        base = Path(tmp)
        (base / "app.py").write_text(
            "from PIL import Image\nimport pymysql\nimport unknown_private\n"
        )
        repo = base / "repo"
        repo.mkdir()
        wheel(repo, "2.0")
        make_parent(repo)
        os.environ["PIP_FIND_LINKS"] = repo.as_uri()
        w = Window(
            QSettings(str(base / "settings.ini"), QSettings.IniFormat), paths=[sys.executable]
        )
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        wait(w)
        for size in [(1000, 660), (1290, 810)]:
            w.resize(*size)
            for i in (0, 6, 7, 8, 9, 10):
                w.navigate(i)
                app.processEvents()
                assert not w.stack.currentWidget().grab().isNull()
        p = w.preferences
        p.fields["workers"].setValue(1)
        p.fields["downloadDir"].setText(tmp)
        p.save()
        assert w.settings.value("workers", type=int) == 1
        p.network.name.setText("本地测试")
        p.network.url.setText("https://example.invalid/simple")
        p.network.save()
        assert w.prefs.sources["本地测试"] == "https://example.invalid/simple"
        network = p.network
        index = "http://nexus:8081/repository/pypi-group/simple/"
        network.name.setText("内网 Nexus")
        network.url.setText(index)
        assert "明文" in network.hint.text()
        network.save()
        assert network.t.item(network.t.currentRow(), 1).text() == "HTTP"
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.No):
            network.use()
        assert w.index == ""
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes):
            network.use()
        assert w.index == w.data["index"] == w.settings.value("index") == index
        assert "HTTP 明文" in w.source.text()
        dlg = SourceDialog(w)
        assert dlg.sources.currentText() == "内网 Nexus"
        dlg.sources.setCurrentIndex(dlg.sources.count() - 1)
        dlg.address.setText("http://10.0.0.20:8081/simple/")
        dlg.save()
        assert dlg.index == "http://10.0.0.20:8081/simple/"
        w.apply_source("")
        assert not w.data["index"]
        w.navigate(6)
        w.projects.root.setText(tmp)
        w.projects.scan()
        wait(w)
        assert len(w.projects.rows) == 3 and "unknown_private" not in w.projects.specs_text()
        row = next(i for i, r in enumerate(w.projects.rows) if r["module"] == "unknown_private")
        w.projects.t.item(row, 1).setText("pyshelf-demo")
        w.projects.t.item(row, 0).setCheckState(Qt.Checked)
        assert "pyshelf-demo" in w.projects.specs_text()
        w.navigate(8)
        w.templates.draft(w.projects.specs_text())
        w.templates.name.setText("test")
        w.templates.save()
        assert "pyshelf-demo" in w.prefs.read("templates", "all")["test"]
        w.navigate(0)
        w.go("pip")

        def ok():
            dlg = QApplication.activeModalWidget()
            assert isinstance(dlg, QDialog)
            dlg.accept()

        QTimer.singleShot(80, ok)
        w.edit_rule()
        assert w.prefs.locks(sys.executable)["pip"] == "==" + w.packages["pip"]["version"]
        assert policy.violation(w.locks, "pip", None)
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.Ok):
            assert not w.guard(w, [{"name": "pip", "version": "1.0"}])
        w.navigate(10)
        assert w.preferences.locks.rowCount() == 1
        w.preferences.view_lock()
        assert w.current == "pip"
        w.locks["pyshelf-demo"] = "==1.0"
        mgr = Manager(w, initial="pyshelf-parent")
        mgr.begin()
        wait(w)
        assert not mgr.plan and not mgr.modified
        mgr.close()
        w.navigate(9)
        tasks = w.tasks
        tasks.toggle()
        e = tasks.submit("暂停检查", lambda log, stop: None)
        assert e.state == "等待中"
        tasks.t.setCurrentCell(0, 0)
        tasks.abort()
        assert e.state == "已取消"
        tasks.toggle()
        calls = []

        def once(log, stop):
            calls.append(True)
            if len(calls) == 1:
                raise ValueError("demo")
            log("retry complete")

        e = tasks.submit("重试", once)
        wait(w)
        assert e.state == "失败"
        tasks.t.setCurrentCell(0, 0)
        tasks.repeat()
        wait(w)
        assert len(calls) == 2 and tasks.entries[0].state == "完成"

        def slow(log, stop):
            while not stop():
                time.sleep(0.01)
            raise InterruptedError

        e = tasks.submit("取消", slow)
        tasks.t.setCurrentCell(0, 0)
        tasks.abort()
        wait(w)
        assert e.state == "已取消"
        dlg = Transfer(w, False, specs="pyshelf-parent")
        dlg.path.setText(tmp)
        dlg.zipped.setChecked(True)
        dlg.background_download()
        w.navigate(0)
        wait(w)
        job = tasks.entries[0]
        assert job.state == "完成" and Path(job.folder) == base, job.logs
        [archive] = base.glob("*.zip")
        assert (archive.with_suffix("") / "PyShelf.json").is_file()
        from pyshelf.services import repository

        known, _ = repository.ingest(repo, repo, {}, lambda *_: None, lambda: False)
        w.prefs.values["repository"] = str(repo)
        w.prefs.save("wheels", policy.identity(repo), known)
        w.navigate(7)
        wait(w)
        assert len(w.repository.rows) == 2
        w.repository.specs.setPlainText("pyshelf-parent")
        w.repository.resolve(True)
        seen = []

        def dismiss():
            dlg = getattr(w, "transfer_dialog", None)
            if not dlg or dlg.job or not dlg.ready:
                if dlg and not dlg.job and "未完成" in dlg.state.text():
                    dlg.reject()
                    return
                QTimer.singleShot(80, dismiss)
                return
            seen.append(dlg.ready[1]["files"])
            with patch.object(QMessageBox, "warning", return_value=QMessageBox.Ok) as warning:
                dlg.begin()
                assert warning.called and not dlg.modified
            dlg.reject()

        QTimer.singleShot(100, dismiss)
        end = time.monotonic() + 45
        while not seen and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        assert seen and len(seen[0]) == 2
        w.close()
        print(
            "Queue, cancellation, retry, templates, project mapping, version rules, background download and settings passed."
        )


if __name__ == "__main__":
    run()
