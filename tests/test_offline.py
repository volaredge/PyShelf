"""Run a complete offline transfer in a temporary virtual environment."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from packaging.markers import default_environment

from pyshelf.services import offline, repository
from tests.fixtures import make_parent, scan, wheel


class TestTransfer(unittest.TestCase):
    def test_input(self):
        self.assertEqual(
            offline.requirements("foo[bar]>=1,<3\n# line\n requests==2.32.3"),
            ["foo[bar]<3,>=1", "requests==2.32.3"],
        )
        for text in ["", "--index-url https://bad", "foo @ https://bad/file", "-e .", "..\\abc"]:
            with self.assertRaises(ValueError):
                offline.requirements(text)

    def test_vendored_metadata_is_not_a_root(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / "demo-1-py3-none-any.whl"
            with ZipFile(path, "w") as z:
                z.writestr(
                    "demo/_vendor/nested-1.dist-info/METADATA",
                    "Name: nested\nVersion: 1\nRequires-Dist: missing\n",
                )
                z.writestr("demo-1.dist-info/METADATA", "Name: demo\nVersion: 1\n")
            row = repository.inspect(path, lambda: False)
            self.assertEqual(row["name"], "demo")
            plan = dict(files=[row], requests=["demo==1"], base={})
            offline.validate_delta(folder, plan, dict(env=default_environment(), packages={}))
            with ZipFile(path, "a") as z:
                z.writestr("other-1.dist-info/METADATA", "Name: other\nVersion: 1")
            with self.assertRaisesRegex(ValueError, "元数据无效"):
                repository.inspect(path, lambda: False)

    def test_collect_errors_and_do_not_publish(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            wheel(folder, "1.0")
            (folder / "broken-1-py3-none-any.whl").write_bytes(b"bad")
            with ZipFile(folder / "nested-1-py3-none-any.whl", "w") as z:
                z.writestr("nested/vendor/sub-1.dist-info/METADATA", "Name: sub\nVersion: 1")
            with ZipFile(folder / "wrong-1-py3-none-any.whl", "w") as z:
                z.writestr("wrong-1.dist-info/METADATA", "Name: wrong\nVersion: 2")
            logs = []
            with self.assertRaisesRegex(ValueError, "校验通过 1 个 · 失败 3 个"):
                offline.rebuild_bundle(sys.executable, {}, folder, None, logs.append, lambda: False)
            for filename in ("nested-1", "broken-1", "wrong-1"):
                self.assertIn(filename, "\n".join(logs))
            self.assertFalse((folder / offline.MANIFEST).exists())

    def test_rebuild_checks_payload_crc(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            wheel(folder, "1.0")
            f = next(folder.glob("*.whl"))
            f.write_bytes(f.read_bytes().replace(b"VERSION =", b"VERSI0N ="))
            with self.assertRaisesRegex(ValueError, "CRC"):
                offline.rebuild_bundle(
                    sys.executable, {}, folder, None, lambda _: None, lambda: False
                )
            self.assertFalse((folder / offline.MANIFEST).exists())

    def test_rebuild_complete_only(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            make_parent(folder)
            data = dict(
                env=default_environment(), bits=64, packages={"pyshelf-demo": {"version": "2.0"}}
            )
            manifest = folder / offline.MANIFEST

            def recover(text=None):
                return offline.rebuild_bundle(
                    sys.executable, data, folder, text, lambda _: None, lambda: False
                )

            with self.assertRaisesRegex(ValueError, "缺少 2 个依赖"):
                recover("pyshelf-parent\nmissing")
            self.assertFalse(manifest.exists())
            wheel(folder, "2.0")
            with self.assertRaisesRegex(ValueError, "版本不符"):
                recover("pyshelf-demo==1.0")
            with self.assertRaises(InterruptedError):
                offline._publish(folder, {}, lambda: True)
            self.assertFalse(manifest.exists())
            _, plan = recover()
            self.assertEqual(len(plan["requests"]), 2)
            original = manifest.read_bytes()
            with self.assertRaisesRegex(ValueError, "不会被覆盖"):
                recover()
            self.assertEqual(original, manifest.read_bytes())

    def test_roundtrip(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {"PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1", "PIP_NO_CACHE_DIR": "1"},
            ),
        ):
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            wheel(repo, "2.0")
            make_parent(repo)
            os.environ["PIP_FIND_LINKS"] = repo.as_uri()
            dest = root / "离线 依赖"
            src = scan(sys.executable)

            def stop():
                return False

            folder, plan = offline.download(
                sys.executable, src, dest, "pyshelf-parent==1.0", print, stop
            )
            self.assertEqual(len(plan["files"]), 2)
            copied = root / "内网 副本"
            shutil.copytree(folder, copied)
            repo.rename(root / "unused")
            exe = str(root / "env" / "Scripts" / "python.exe")
            subprocess.run([sys.executable, "-m", "venv", str(root / "env")], check=True)
            tgt = scan(exe)
            self.assertNotIn("pyshelf-demo", tgt["packages"])
            os.environ.update(
                PIP_NO_INDEX="0",
                PIP_FIND_LINKS="https://invalid.invalid/",
                PIP_INDEX_URL="https://invalid.invalid/",
            )
            with self.assertRaisesRegex(ValueError, "环境不匹配"):
                offline.inspect_bundle(exe, dict(tgt, bits=16), copied, print, stop)
            f = next(copied.glob("pyshelf_demo*.whl"))
            contents = f.read_bytes()
            f.unlink()
            with self.assertRaisesRegex(ValueError, "不一致"):
                offline.inspect_bundle(exe, tgt, copied, print, stop)
            f.write_bytes(contents + b"changed")
            with self.assertRaisesRegex(ValueError, "不一致"):
                offline.inspect_bundle(exe, tgt, copied, print, stop)
            f.write_bytes(contents)
            _, verified = offline.inspect_bundle(exe, tgt, copied, print, stop)
            self.assertNotIn("pyshelf-parent", scan(exe)["packages"])
            offline.local_pip(exe, copied, verified, print, stop, install=True)
            final = scan(exe)
            self.assertEqual(final["packages"]["pyshelf-parent"]["version"], "1.0")
            self.assertEqual(final["packages"]["pyshelf-demo"]["version"], "2.0")
            self.assertFalse(final["packages"]["pyshelf-parent"]["issues"])
            subprocess.run([exe, "-c", "import pyshelf_parent"], check=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
