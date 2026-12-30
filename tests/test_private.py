"""Check standard venv isolation, public visibility, shadowing and fallback."""

import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QPushButton

from pyshelf.app import make_app
from pyshelf.services import core
from pyshelf.services.environments import mode, set_mode, validate_path
from pyshelf.services.system import command, create_env, measure
from pyshelf.ui.dialogs.new_environment import NewEnvironment
from tests.fixtures import scan, wheel
from tests.full_profile import full_window as Window


def run():
    app = make_app()

    def show(widget):
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        widget.show()
        app.processEvents()

    def wait():
        limit = time.monotonic() + 60
        for _ in range(3):
            app.processEvents()
        while (host.job or host.background) and time.monotonic() < limit:
            app.processEvents()
            time.sleep(0.03)
        assert not host.job
        app.processEvents()

    def shot(widget, name):
        app.processEvents()
        if "--preview" in sys.argv:
            widget.grab().scaledToWidth(widget.width(), Qt.SmoothTransformation).save(
                "../private-" + name + ".png"
            )

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(
            os.environ,
            {
                "PIP_CONFIG_FILE": os.devnull,
                "PIP_NO_INDEX": "1",
                "PIP_NO_CACHE_DIR": "1",
                "PYTHONNOUSERSITE": "",
            },
        ),
    ):
        root = Path(tmp)
        repo = root / "repo"
        repo.mkdir()
        wheel(repo, "2.0")
        os.environ["PIP_FIND_LINKS"] = repo.as_uri()
        os.environ["PYTHONUSERBASE"] = str(root / "base")
        usersite = Path(
            command(sys.executable, ["-c", "import site;print(site.getusersitepackages())"])
        )
        assert usersite.is_relative_to(root)
        usersite.mkdir(parents=True)
        pkg = usersite / "pyshelf_demo-1.0.dist-info"
        pkg.mkdir()
        (pkg / "METADATA").write_text("Metadata-Version: 2.1\nName: pyshelf-demo\nVersion: 1.0\n\n")
        (usersite / "pyshelf_demo.py").write_text('VERSION="1.0"\n')
        host = Window(
            QSettings(str(root / "state.ini"), QSettings.IniFormat), paths=[sys.executable]
        )
        show(host)
        wait()
        try:
            host.navigate(3)
            dlg = NewEnvironment(host)
            show(dlg)
            dlg.parent_dir.setText(str(root))
            dlg.name.setText("private")
            assert dlg.group.checkedId() == 0
            shot(dlg, "wizard")
            dlg.submit()
            assert dlg.shared and dlg.folder == root / "private"
            exe = create_env(dlg.exe, dlg.folder, shared=dlg.shared)
            host.stack.widget(3).register([exe])
            host.env.setCurrentIndex(host.add_path(exe))
            wait()
            assert mode(exe) and host.data["shared"], host.log_box.toPlainText()
            assert host.packages["pyshelf-demo"]["inherited"]
            assert host.packages["packaging"]["origin"] == "公共"
            assert host.packages["pip"]["origin"] == "私有"
            assert host.packages["pip"]["fallback"]
            print(
                "public",
                sum(x["inherited"] for x in host.packages.values()),
                "private",
                sum(not x["inherited"] for x in host.packages.values()),
                flush=True,
            )
            shot(host, "env")
            host.stack.widget(3).public_packages()
            assert host.scope.currentIndex() == 2
            host.go("packaging")
            shot(host, "list")
            assert any(
                b.text() == "公共包只读" and not b.isEnabled()
                for b in host.scroll.widget().findChildren(QPushButton)
            )
            try:
                core.arguments("uninstall", host.packages["packaging"])
            except ValueError:
                pass
            else:
                raise AssertionError("inherited uninstall enabled")
            assert command(exe, ["-c", "import pyshelf_demo as d;print(d.VERSION)"]) == "1.0"
            print(
                "public import",
                command(exe, ["-c", "import packaging; print(packaging.__file__)"]),
                flush=True,
            )
            command(exe, ["-m", "pip", "install", "pyshelf-demo==2.0"])
            data = scan(exe)
            assert data["packages"]["pyshelf-demo"]["fallback"] == "1.0"
            assert not data["packages"]["pyshelf-demo"]["inherited"]
            assert command(exe, ["-c", "import pyshelf_demo as d;print(d.VERSION)"]) == "2.0"
            assert command(dlg.exe, ["-c", "import pyshelf_demo as d;print(d.VERSION)"]) == "1.0"
            assert len(measure(exe)[0]) < len(data["packages"])
            command(exe, core.arguments("uninstall", data["packages"]["pyshelf-demo"]))
            assert command(exe, ["-c", "import pyshelf_demo as d;print(d.VERSION)"]) == "1.0"
            original = (root / "private" / "pyvenv.cfg").read_bytes()
            backup = set_mode(exe, False)
            assert Path(backup).read_bytes() == original and mode(exe) is False
            isolated = scan(exe)
            assert not isolated["shared"] and "pyshelf-demo" not in isolated["packages"]
            assert "packaging" not in isolated["packages"]
            host.scan()
            wait()
            assert not host.data["shared"]
            set_mode(exe, True)
            assert "packaging" in scan(exe)["packages"]
            for invalid in ["..", "../name", "private", "CON", "a:b"]:
                try:
                    validate_path(tmp, invalid)
                except ValueError:
                    continue
                raise AssertionError("invalid path accepted")
            print("All private environment tests OK")
        finally:
            host.close()


if __name__ == "__main__":
    run()
