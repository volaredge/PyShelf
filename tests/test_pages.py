"""Exercise real project pages against local metadata and isolated fixtures."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt

from pyshelf.app import make_app
from pyshelf.data.workspace import Store, read_snapshot, snapshot
from pyshelf.services import offline
from pyshelf.services.system import cache, create_env, discover_venvs
from pyshelf.ui.dialogs.transfer import Transfer
from tests.fixtures import make_parent, scan, wheel
from tests.full_profile import full_window as Window


def run():
    app = make_app()

    def wait():
        limit = time.monotonic() + 100
        for i in range(4):
            app.processEvents()
        while (w.job or w.background) and time.monotonic() < limit:
            app.processEvents()
            time.sleep(0.04)
        assert not w.job and not w.background
        app.processEvents()

    def preview(widget, name, width=None):
        app.processEvents()
        if "--preview" in sys.argv:
            widget.grab().scaledToWidth(width or widget.width(), Qt.SmoothTransformation).save(
                "../v3-" + name + ".png"
            )

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        settings = QSettings(str(root / "fixture.ini"), QSettings.IniFormat)
        w = Window(settings, paths=[sys.executable])
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        wait()
        assert w.packages, w.log_box.toPlainText()
        if "pyside6" in w.packages:
            w.go("pyside6")
        preview(w, "main")
        w.resize(1000, 660)
        preview(w, "compact")
        w.resize(1290, 810)
        doc = snapshot(w.data)
        (root / "snapshot.json").write_text(json.dumps(doc), encoding="utf-8")
        assert read_snapshot(root / "snapshot.json")["target"] == doc["target"]
        key = w.capture("测试前快照")
        other = Store(root)
        assert other.get(key)["packages"] == doc["packages"]
        other.db.close()
        w.record("依赖变更", "成功", "临时环境测试")
        for idx in (1, 2, 3, 4, 5):
            print("page", idx, flush=True)
            w.navigate(idx)
            wait()
            page = w.stack.currentWidget()
            if idx == 1:
                page.focus("requests" if "requests" in w.packages else w.current)
                wait()
                page.view.zoom(1.1)
                page.fit()
            if idx == 2:
                target = snapshot(w.data)
                for k in ("requests", "urllib3", "certifi", "idna", "pandas", "openpyxl"):
                    target["packages"].pop(k, None)
                target["packages"]["pip"] = "23.2.1"
                target["packages"]["pyshelf-example"] = "1.0"
                k = w.store.add(target, "内网快照 · 测试")
                page.refresh(0, k)
                assert page.specs()
                dlg = Transfer(w, False, page.baseline, "\n".join(page.specs()))
                assert dlg.targets.currentData()["packages"] == target["packages"]
                dlg.setAttribute(Qt.WA_DontShowOnScreen)
                dlg.show()
                preview(dlg, "delta")
                dlg.close()
            if idx == 4:
                assert page.t.rowCount() > 0
            if idx == 5:
                assert page.t.rowCount() > 0
            preview(w, str(idx))
            print("OK", idx, flush=True)
        w.navigate(0)
        w.close()
        settings.sync()

        with patch.dict(
            os.environ,
            {
                "PIP_CONFIG_FILE": os.devnull,
                "PIP_NO_INDEX": "1",
                "PIP_CACHE_DIR": str(root / "testcache"),
            },
        ):
            repo = root / "repo"
            repo.mkdir()
            wheel(repo, "1.0")
            make_parent(repo)
            os.environ["PIP_FIND_LINKS"] = repo.as_uri()
            exe = create_env(sys.executable, root / "内网 venv")
            assert exe in discover_venvs(root)[0]
            assert Path(cache(exe, "dir")) == root / "testcache"
            cache(exe, "purge")
            subprocess.run([exe, "-m", "pip", "install", "pyshelf-demo==1.0"], check=True)
            target = scan(exe)
            source = scan(sys.executable)

            def stop():
                return False

            folder, plan = offline.download(
                sys.executable,
                source,
                root / "out",
                "pyshelf-parent==1.0",
                print,
                stop,
                snapshot(target),
            )
            assert len(plan["files"]) == 1 and plan["base"] == {"pyshelf-demo": "1.0"}
            try:
                offline.inspect_bundle(exe, dict(target, packages={}), folder, print, stop)
            except ValueError as exc:
                assert "增量" in str(exc)
            else:
                raise AssertionError("stale snapshot accepted")
            offline.inspect_bundle(exe, target, folder, print, stop)
            offline.local_pip(exe, Path(folder), plan, print, stop, True)
            final = scan(exe)
            assert not final["packages"]["pyshelf-parent"]["issues"]
            print(
                "Snapshot, history, graph, disk, isolated cache, virtualenv and delta transfer OK"
            )


if __name__ == "__main__":
    run()
