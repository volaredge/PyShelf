"""Run a complete offline transfer in a temporary virtual environment."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyshelf.services import offline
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
