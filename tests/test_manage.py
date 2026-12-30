"""GUI integration, confined to a fresh venv and a local index."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from pyshelf.app import make_app
from pyshelf.services import core
from pyshelf.ui.dialogs.packages import Manager, SourceDialog, remove_package
from tests.fixtures import make_parent, wheel
from tests.full_profile import full_window as Window


def run():
    app = make_app()

    def wait(w):
        until = time.monotonic() + 70
        app.processEvents()
        while (w.proc if isinstance(w, Manager) else w.job) and time.monotonic() < until:
            app.processEvents()
            time.sleep(0.025)
        assert not (w.proc if isinstance(w, Manager) else w.job)

    def show(w):
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        wait(w)

    def respond(allow):
        def handle():
            msg = QApplication.activeModalWidget()
            if isinstance(msg, QMessageBox):
                role = QMessageBox.AcceptRole if allow else QMessageBox.RejectRole
                for btn in msg.buttons():
                    if msg.buttonRole(btn) == role:
                        btn.click()
                        return
                msg.reject()

        QTimer.singleShot(120, handle)

    def shot(w, name):
        if "--preview" in sys.argv:
            app.processEvents()
            w.grab().scaledToWidth(w.width(), Qt.SmoothTransformation).save("../" + name + ".png")

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(
            os.environ,
            {"PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1", "PIP_NO_CACHE_DIR": "1"},
        ),
    ):
        root = Path(tmp)
        repo = root / "packages"
        repo.mkdir()
        os.environ["PIP_FIND_LINKS"] = repo.as_uri()
        for version in ("1.0", "2.0"):
            wheel(repo, version)
        make_parent(repo)
        exe = str(root / "env" / "Scripts" / "python.exe")
        settings = QSettings(str(root / "test.ini"), QSettings.IniFormat)
        host = Window(settings, paths=[sys.executable])
        show(host)
        source = SourceDialog(host)
        source.setAttribute(Qt.WA_DontShowOnScreen)
        source.show()
        app.processEvents()
        source.sources.setCurrentText("清华镜像")
        source.save()
        assert source.index == core.INDEXES["清华镜像"]
        env = core.clean_env(source.index)
        assert (
            "PIP_FIND_LINKS" not in env
            and env["PIP_INDEX_URL"] == source.index
            and env["PIP_CONFIG_FILE"] == os.devnull
        )
        assert core.clean_env()["PIP_FIND_LINKS"] == repo.as_uri()
        for bad in [
            "http://",
            "https://me:key@example.com/simple",
            "--bad",
            "file:///tmp/pip",
        ]:
            try:
                core.validate_index(bad)
            except ValueError:
                continue
            raise AssertionError("accepted invalid URL")
        if "pyside6" in host.packages:
            host.go("pyside6")
        shot(host, "layout2")
        host.resize(1000, 660)
        shot(host, "compact2")
        subprocess.run([sys.executable, "-m", "venv", str(root / "env")], check=True)
        host.env.setCurrentIndex(host.add_path(exe))
        wait(host)
        assert host.env.currentData() == exe and host.data["venv"]
        dlg = Manager(host, initial="pyshelf-parent\npyshelf-demo==1.0")
        show(dlg)
        dlg.next.click()
        wait(dlg)
        assert len(dlg.plan) == 2, dlg.output.toPlainText()
        shot(dlg, "plan2")
        respond(False)
        dlg.next.click()
        assert not dlg.modified
        respond(True)
        dlg.next.click()
        wait(dlg)
        assert dlg.modified and "已应用" in dlg.result_text, dlg.output.toPlainText()
        dlg.close()
        host.scan()
        wait(host)
        assert host.packages["pyshelf-demo"]["version"] == "1.0"
        assert core.conflicts(host.data, [{"name": "pyshelf-demo", "version": "0.5"}])
        host.check.click()
        wait(host)
        assert host.batch.isEnabled(), host.log_box.toPlainText()
        batch = Manager(host, batch=True)
        show(batch)
        batch.select_all(True)
        batch.next.click()
        wait(batch)
        assert len(batch.plan) == 1, batch.output.toPlainText()
        shot(batch, "batch2")
        respond(True)
        batch.next.click()
        wait(batch)
        assert "已应用" in batch.result_text, batch.output.toPlainText()
        batch.close()
        host.scan()
        wait(host)
        assert host.packages["pyshelf-demo"]["version"] == "2.0"
        host.go("pyshelf-demo")
        assert "pyshelf-parent" in host.packages[host.current]["used"]
        respond(False)
        remove_package(host)
        assert not host.job
        respond(True)
        remove_package(host)
        wait(host)
        assert "pyshelf-demo" not in host.packages, host.log_box.toPlainText()
        assert host.packages["pyshelf-parent"]["issues"]
        print("Install, cancel, version, batch, uninstall, conflict detection OK")
        host.close()
        settings.sync()


if __name__ == "__main__":
    run()
