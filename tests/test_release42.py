"""Exercise local packages, ZIP integrity and requirements round-trips without a network."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from packaging.markers import default_environment

from pyshelf.services import bundles, offline, specs
from tests.fixtures import wheel


def never():
    return False


def quiet(_):
    pass


class EditorTests(unittest.TestCase):
    def test_roundtrip(self):
        text = "# 分组\nfoo[bar]>=1,<3  # 说明\n# PySide6==6.8.1\n\n-r local.txt\n"
        lines = specs.parse(text)
        self.assertEqual(specs.dump(lines), text)
        self.assertFalse(lines[2].active)
        self.assertEqual(lines[1].name, "foo[bar]")
        self.assertEqual(lines[1].version, "1,<3")
        self.assertIsNone(lines[4].requirement())
        pinned = specs.arrange(lines, "pin", {"foo": {"version": "2.0"}})
        self.assertIn("foo[bar]==2.0  # 说明", specs.dump(pinned))
        self.assertIn("# PySide6==6.8.1", specs.dump(pinned))

    def test_group_sort_and_constraints(self):
        seq = specs.parse("Zoo\nabc>=2\nABC>=2\n# 其他\nabc<4\n")
        seq = specs.arrange(seq, "dedup", {})
        seq = specs.arrange(seq, "sort", {})
        self.assertEqual(specs.dump(seq), "abc>=2\nZoo\n# 其他\nabc<4\n")
        seq = specs.arrange(seq, "pin", {"abc": {"version": "1"}})
        self.assertEqual(specs.dump(seq), "abc>=2\nZoo\n# 其他\nabc==1\n")
        self.assertEqual(specs.dump(specs.arrange(seq, "unpin", {})), "abc\nZoo\n# 其他\nabc\n")


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "中文 目录"
        self.dest = self.root / "out"
        self.folder.mkdir()
        self.dest.mkdir()
        self.data = dict(env=default_environment(), bits=64, packages={})
        wheel(self.folder, "2.0")
        self.plan = dict(
            format=1,
            target=offline.target(self.data),
            requests=["pyshelf-demo"],
            files=offline.wheels(self.folder, never),
        )
        self.doc = json.dumps(self.plan).encode()
        (self.folder / offline.MANIFEST).write_bytes(self.doc)
        self.file = self.plan["files"][0]["file"]
        self.contents = (self.folder / self.file).read_bytes()

    def test_pack_unpack(self):
        (self.folder / "private.txt").write_text("ignore")
        path, plan = bundles.pack(self.folder, quiet, never)
        second, _ = bundles.pack(self.folder, quiet, never)
        self.assertNotEqual(path, second)
        self.assertEqual(plan, self.plan)
        with ZipFile(path) as z:
            self.assertEqual(set(z.namelist()), {offline.MANIFEST, self.file})
        bundles.unpack(path, self.dest, self.data, quiet, never)
        self.assertEqual(offline.wheels(self.dest, never), self.plan["files"])
        self.assertEqual((self.dest / offline.MANIFEST).read_bytes(), self.doc)
        with self.assertRaises(InterruptedError):
            bundles.pack(self.folder, quiet, lambda: True)
        (self.folder / self.file).write_bytes(self.contents + b"tampered")
        with self.assertRaisesRegex(ValueError, "不一致"):
            bundles.pack(self.folder, quiet, never)
        self.assertEqual(len(list(self.root.glob("*.zip"))), 2)

    def test_reject_unsafe_or_incomplete(self):
        link = ZipInfo("link.whl")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        for item in (
            "../escape.whl",
            "C:/file.whl",
            "a\\b.whl",
            "other.txt",
            "CON",
            "PYSHELF.JSON",
            link,
            None,
        ):
            with self.subTest(item=item):
                path = self.root / "bad.zip"
                with ZipFile(path, "w") as z:
                    z.writestr(offline.MANIFEST, self.doc)
                    if item:
                        z.writestr(self.file, self.contents)
                        z.writestr(item, b"bad")
                with self.assertRaises(ValueError):
                    bundles.unpack(path, self.dest, self.data, quiet, never)
                self.assertFalse(any(self.dest.iterdir()))
                self.assertFalse((self.root / "escape.whl").exists())

    def test_nested_and_altered(self):
        path = self.root / "nested.zip"
        with ZipFile(path, "w") as z:
            z.writestr("a/", b"")
            z.writestr("a/" + offline.MANIFEST, self.doc)
            z.writestr("a/" + self.file, self.contents)
        with self.assertRaises(InterruptedError):
            bundles.unpack(path, self.dest, self.data, quiet, lambda: True)
        with self.assertRaisesRegex(ValueError, "不匹配"):
            bundles.unpack(path, self.dest, dict(self.data, bits=32), quiet, never)
        bundles.unpack(path, self.dest, self.data, quiet, never)
        self.assertEqual((self.dest / self.file).read_bytes(), self.contents)
        other = self.root / "other"
        other.mkdir()
        with ZipFile(path, "w") as z:
            z.writestr(offline.MANIFEST, self.doc)
            z.writestr(self.file, b"x" * len(self.contents))
        with self.assertRaisesRegex(ValueError, "哈希"):
            bundles.unpack(path, other, self.data, quiet, never)
        self.assertFalse((other / offline.MANIFEST).exists())
