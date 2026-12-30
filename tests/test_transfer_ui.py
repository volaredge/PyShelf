"""Exercise both dialogs without accessing an external package index."""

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
from pyshelf.ui.dialogs.transfer import Transfer
from tests.fixtures import make_parent, wheel
from tests.full_profile import full_window as Window


def run():
    app = make_app()

    def wait(w):
        end = time.monotonic() + 60
        app.processEvents()
        while w.job and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.03)
        assert not w.job

    def preview(w, name):
        if "--preview" in sys.argv:
            app.processEvents()
            w.grab().scaledToWidth(w.width(), Qt.SmoothTransformation).save("../" + name + ".png")

    def show(w):
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        wait(w)

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(
            os.environ,
            {"PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1", "PIP_NO_CACHE_DIR": "1"},
        ),
    ):
        root = Path(tmp)
        src = root / "source"
        src.mkdir()
        wheel(src, "2.0")
        make_parent(src)
        os.environ["PIP_FIND_LINKS"] = src.as_uri()
        settings = QSettings(str(root / "test.ini"), QSettings.IniFormat)
        host = Window(settings, paths=[sys.executable])
        show(host)
        host.go("pip")
        preview(host, "home")
        dl = Transfer(host, False)
        show(dl)
        dl.path.setText(str(root / "output"))
        dl.specs.setPlainText("pyshelf-parent==1.0")
        preview(dl, "download")
        dl.zipped.setChecked(True)
        dl.action.click()
        wait(dl)
        print(dl.state.text())
        assert (Path(dl.folder) / "PyShelf.json").is_file(), dl.log.toPlainText()
        archive = Path(dl.folder + ".zip")
        assert archive.is_file()
        dl.close()
        import json

        from pyshelf.data.workspace import snapshot
        from pyshelf.services.offline import MANIFEST

        doc = snapshot(host.data)
        doc["packages"] = {"pyshelf-demo": "2.0"}
        diff = Transfer(host, False, doc, "pyshelf-parent==1.0")
        show(diff)
        diff.path.setText(str(root / "delta"))
        diff.action.click()
        wait(diff)
        assert diff.folder, diff.log.toPlainText()
        delta = json.loads((Path(diff.folder) / MANIFEST).read_text(encoding="utf-8"))
        assert len(delta["files"]) == 1 and delta["base"] == doc["packages"]
        diff.close()
        exe = str(root / "env" / "Scripts" / "python.exe")
        subprocess.run([sys.executable, "-m", "venv", str(root / "env")], check=True)
        host.env.setCurrentIndex(host.add_path(exe))
        wait(host)
        assert host.env.currentData() == exe and host.data["venv"]
        imp = Transfer(host, True)
        show(imp)
        imp.path.setText(dl.folder)
        (Path(dl.folder) / MANIFEST).unlink()
        reqfile = root / "requirements.txt"
        reqfile.write_text("pyshelf-parent==1.0", encoding="utf-8")

        def select_original():
            msg = QApplication.activeModalWidget()
            next(btn for btn in msg.buttons() if btn.text() == "读取原清单").click()

        with patch(
            "pyshelf.ui.dialogs.transfer.QFileDialog.getOpenFileName",
            return_value=(str(reqfile), ""),
        ):
            QTimer.singleShot(100, select_original)
            imp.rebuild.click()
            wait(imp)
        assert imp.ready and not imp.modified and "已补建" in imp.state.text(), (
            imp.log.toPlainText()
        )
        assert json.loads((Path(dl.folder) / MANIFEST).read_text(encoding="utf8"))["requests"] == [
            "pyshelf-parent==1.0"
        ]
        imp.invalidate()
        imp.action.click()
        wait(imp)
        assert imp.ready, imp.log.toPlainText()
        preview(imp, "import")
        print(imp.changes)
        imp.path.setText(str(archive))
        assert not imp.ready
        imp.action.click()
        wait(imp)
        assert imp.ready and not imp.modified, imp.log.toPlainText()
        temp = Path(imp.ready[0])
        assert (temp / MANIFEST).is_file() and temp != Path(dl.folder)

        def respond(role):
            msg = QApplication.activeModalWidget()
            for btn in msg.buttons():
                if msg.buttonRole(btn) == role:
                    btn.click()
                    return
            msg.reject()

        QTimer.singleShot(200, lambda: respond(QMessageBox.RejectRole))
        imp.action.click()
        assert not imp.modified
        QTimer.singleShot(200, lambda: respond(QMessageBox.AcceptRole))
        imp.action.click()
        wait(imp)
        print(imp.result_text)
        assert imp.modified and "完成  ·" in imp.result_text, imp.log.toPlainText()
        imp.close()
        assert not temp.exists() and archive.is_file()
        host.scan()
        wait(host)
        assert host.packages["pyshelf-parent"]["version"] == "1.0"
        assert host.packages["pyshelf-demo"]["version"] == "2.0"
        host.close()
        settings.sync()
        print("UI transfer OK")


if __name__ == "__main__":
    run()
