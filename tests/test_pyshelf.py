"""Offline integration test. Creates a disposable venv and local wheels."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from pyshelf.app import make_app
from pyshelf.services import core
from tests.fixtures import wheel
from tests.full_profile import full_window as Window


class TestShelf(unittest.TestCase):
    def test_metadata(self):
        def row(name, reqs):
            return dict(name=name, version="1.0", requires=reqs, source=False)

        data = dict(
            env={"python_version": "3.12", "extra": ""},
            errors=[],
            rows=[
                row(
                    "Foo.Bar",
                    [
                        "lib_x>=2",
                        "missing",
                        'ignored; python_version < "3.8"',
                        'skipped; extra == "dev"',
                    ],
                ),
                row("lib-X", []),
            ],
        )
        pkgs = core.parse_scan("PYSHELF:" + json.dumps(data))["packages"]
        self.assertEqual(pkgs["lib-x"]["used"], ["foo-bar"])
        self.assertEqual(len(pkgs["foo-bar"]["issues"]), 2)
        self.assertEqual(core.export_text(pkgs), "foo-bar==1.0\nlib-x==1.0\n")
        self.assertEqual(core.sanitize("https://x:y@host/a"), "https://***@host/a")
        with self.assertRaises(ValueError):
            core.upgrade_spec(dict(name="--bad", version="1", latest="2", source=False))
        with self.assertRaises(ValueError):
            core.upgrade_spec(dict(name="foo", version="1", latest="2", source=True))

    def test_flow(self):
        app = QApplication.instance() or make_app()
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(
                os.environ,
                {
                    "PIP_CONFIG_FILE": os.devnull,
                    "PIP_NO_INDEX": "1",
                    "PIP_FIND_LINKS": Path(d).as_uri(),
                    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                    "PIP_NO_CACHE_DIR": "1",
                },
            ),
        ):
            folder = Path(d)
            python = str(folder / "env" / "Scripts" / "python.exe")
            subprocess.run([sys.executable, "-m", "venv", str(folder / "env")], check=True)
            for v in ["1.0", "2.0"]:
                wheel(folder, v)
            subprocess.run([python, "-m", "pip", "install", "pyshelf-demo==1.0"], check=True)
            settings = QSettings(str(folder / "test.ini"), QSettings.IniFormat)
            w = Window(settings=settings, paths=[python])
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()

            def wait():
                end = time.monotonic() + 45
                app.processEvents()
                while w.job and time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.02)
                self.assertFalse(w.job, w.log_box.toPlainText())

            wait()
            key = "pyshelf-demo"
            self.assertIn(key, w.packages, w.log_box.toPlainText())
            w.search.setText("pyshelf_demo")
            self.assertEqual(w.current, key)
            w.check.click()
            wait()
            self.assertEqual(w.packages[key]["latest"], "2.0", w.log_box.toPlainText())
            w.stats[1].click()
            self.assertEqual(w.mode, 1)
            self.assertEqual(w.current, key)
            w.check.click()
            w.stop.click()
            wait()
            self.assertEqual(w.packages[key]["latest"], "2.0")
            target = folder / "requirements.txt"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                w.save()
            self.assertIn("pyshelf-demo==1.0", target.read_text())

            def respond(role):
                dlg = QApplication.activeModalWidget()
                if isinstance(dlg, QMessageBox):
                    for b in dlg.buttons():
                        if dlg.buttonRole(b) == role:
                            b.click()
                            return
                if dlg:
                    dlg.reject()

            for role in (QMessageBox.RejectRole, QMessageBox.AcceptRole):
                QTimer.singleShot(100, lambda r=role: respond(r))
                w.confirm_upgrade()
                wait()
                actual = w.packages[key]["version"]
                self.assertEqual(
                    actual,
                    "2.0" if role == QMessageBox.AcceptRole else "1.0",
                    w.log_box.toPlainText(),
                )
            w.check.click()
            w.close()
            wait()
            app.processEvents()
            self.assertFalse(w.isVisible())
            print(w.log_box.toPlainText())
            settings.sync()


if __name__ == "__main__":
    unittest.main(verbosity=2)
