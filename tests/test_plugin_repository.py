"""Check the published files without executing any code from the download directory."""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.plugin_repository import MARKER, REPO, add, catalog, update


class RepositoryTests(unittest.TestCase):
    def test_published_catalog(self):
        self.assertGreater(update(REPO, check=True), 0)

    def test_publish_and_verify(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "README.md").write_text(MARKER, encoding="utf8")
            src = root / "source"
            src.mkdir()
            entry = src / "plugin.py"
            entry.write_text("raise RuntimeError('must never run')", encoding="utf8")

            def publish(version):
                manifest = dict(id="demo.sample", name="A|B", version=version, api_version="1.0")
                (src / "plugin.json").write_text(json.dumps(manifest), encoding="utf8")
                return add(root, src)

            old = publish("1.9")
            original = old.read_bytes()
            self.assertEqual(add(root, old), old)
            entry.write_text("# different", encoding="utf8")
            with self.assertRaises(ValueError):
                publish("1.9.0")
            self.assertEqual(old.read_bytes(), original)
            publish("1.10")
            self.assertEqual([p["version"] for p in catalog(root)], ["1.10", "1.9"])
            self.assertEqual(update(root), 2)
            self.assertIn(r"A\|B", (root / "README.md").read_text(encoding="utf8"))
            update(root, check=True)
            old.write_bytes(original + b"changed")
            with self.assertRaises(ValueError):
                update(root, check=True)
            old.rename(old.with_name("wrong.pysplugin"))
            with self.assertRaises(ValueError):
                catalog(root)


if __name__ == "__main__":
    unittest.main()
