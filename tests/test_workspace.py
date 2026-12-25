"""Functional checks for static analysis, policies, diagnostics and local wheel reuse."""

import os
import ssl
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from pyshelf.services import core, offline, policy, projects, repository, sources
from tests.fixtures import make_parent, scan, wheel


def quiet(*_):
    return False


class WorkspaceTests(unittest.TestCase):
    def test_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(
                "import os,sys,custom,guessme, bs4\nfrom PIL import Image\nfrom . import sibling\nraise AssertionError()"
            )
            (root / "custom.py").write_text("import sklearn,cv2")
            (root / "bad.py").write_text("import ???")
            (root / ".venv").mkdir()
            (root / ".venv" / "unused.py").write_text("import flask")
            rows, n, errors = projects.analyse(tmp, {}, quiet, quiet)
            self.assertEqual(n, 3)
            self.assertEqual(len(errors), 1)
            self.assertEqual(
                {r["module"]: r["name"] for r in rows},
                {
                    "sklearn": "scikit-learn",
                    "cv2": "opencv-python",
                    "bs4": "beautifulsoup4",
                    "guessme": "",
                    "PIL": "pillow",
                },
            )

    def test_public_impact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "pyvenv.cfg"
            cfg.write_text(f"home = {sys.base_prefix}\ninclude-system-site-packages = true\n")
            exe = str(root / "Scripts" / "python.exe")
            local = root / "Lib" / "site-packages"
            pkg = local / "app-1.dist-info"
            pkg.mkdir(parents=True)
            (pkg / "METADATA").write_text(
                "Metadata-Version: 2.1\nName: app\nVersion: 1\nRequires-Dist: demo<2\n"
            )
            data = dict(
                base_prefix=sys.base_prefix,
                env={},
                packages={"demo": dict(name="demo", version="1", requires=[])},
            )
            locks = {policy.identity(exe): {"demo": "==1"}}

            def check(ver):
                return policy.inspect_shared(data, [dict(name="demo", version=ver)], [exe], locks)

            notes, blocked = check("2")
            self.assertIn("demo<2", notes[0])
            self.assertIn("已锁定", blocked[0])
            self.assertIn("将缺少", check(None)[0][0])
            override = local / "demo-1.dist-info"
            override.mkdir()
            (override / "METADATA").write_text("Name: demo\nVersion: 1\n")
            self.assertEqual(check("2"), ([], []))

    def test_constraints(self):
        rules = {"pyshelf-demo": "==1.0"}
        self.assertTrue(policy.violation(rules, "PyShelf_demo", "2"))
        self.assertTrue(policy.violation(rules, "pyshelf-demo", None))
        self.assertFalse(policy.violation(rules, "pyshelf-demo", "1"))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_parent(folder)
            wheel(folder, "2.0")
            lock = folder / "constraints.txt"
            lock.write_text(policy.constraints(rules))
            env = core.clean_env()
            env["PIP_CONFIG_FILE"] = os.devnull
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--dry-run",
                    "--ignore-installed",
                    "--no-index",
                    "--find-links",
                    tmp,
                    "-c",
                    str(lock),
                    "pyshelf-parent",
                ],
                capture_output=True,
                env=env,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(b"pyshelf-demo", proc.stdout + proc.stderr)

    def test_probes(self):
        url = "https://example.invalid/simple"
        with patch.object(sources, "build_opener") as opener:
            call = opener.return_value.open
            call.return_value.__enter__.return_value.read.return_value = b'<a href="wheel">'
            self.assertEqual(sources.probe(url, "pip", 4)[2], "可用")
            self.assertEqual(call.call_args.args[0].full_url, url + "/pip/")
            for problem, expected in [
                (URLError(ssl.SSLError()), "TLS"),
                (TimeoutError(), "超时"),
                (HTTPError(url, 404, "", {}, None), "404"),
            ]:
                call.side_effect = problem
                self.assertIn(expected, sources.probe(url, "pip", 4)[2])

    def test_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, dest = root / "in", root / "warehouse"
            src.mkdir()
            dest.mkdir()
            make_parent(src)
            wheel(src, "1.0")
            wheel(src, "2.0")
            known, skipped = repository.ingest(src, dest, {}, quiet, quiet)
            self.assertEqual((len(known), skipped), (3, 0))
            self.assertEqual(repository.ingest(src, dest, known, quiet, quiet), (known, 0))
            data = scan(sys.executable)
            args = (
                sys.executable,
                data,
                dest,
                known,
                root / "export",
                "pyshelf-parent",
                quiet,
                quiet,
            )
            folder, plan = repository.bundle(*args)
            result = {r["name"]: r["version"] for r in plan["files"]}
            self.assertEqual(result, {"pyshelf-parent": "1.0", "pyshelf-demo": "2.0"})
            offline.inspect_bundle(sys.executable, data, folder, quiet, quiet)
            bad = next(dest.glob("pyshelf_demo-2*"))
            with bad.open("ab") as f:
                f.write(b"changed")
            self.assertTrue(
                any(p["state"] == "哈希变化" for p in repository.catalog(dest, known, quiet, quiet))
            )
            with self.assertRaisesRegex(ValueError, "哈希变化"):
                repository.bundle(*args)
            self.assertEqual(repository.ingest(src, dest, known, quiet, quiet)[1], 1)
