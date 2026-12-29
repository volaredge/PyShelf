"""Test HTTP Simple indexes without contacting an external package source."""

import functools
import os
import sys
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from pyshelf.services import core, offline, sources
from tests.fixtures import scan, wheel


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class TestHTTP(unittest.TestCase):
    def test_urls(self):
        existing = "https://包仓库.example/simple/"
        self.assertEqual(core.validate_index(existing), existing)
        for authority in ("nexus", "nexus.local:8081", "10.0.0.1:8800", "[::1]:8123"):
            url = "http://" + authority + "/repository/pypi-group/simple/"
            self.assertEqual(core.validate_index(url), url)
            self.assertEqual(core.clean_env(url)["PIP_TRUSTED_HOST"], authority)
        for url in (
            "ftp://host/simple",
            "http://",
            "http://host:0/",
            "http://host:99999/",
            "http://host:xyz/",
            "http://host:/",
            "http://user:pw@host/",
            "http://host/?token=test",
            "http://host/#section",
            "http://*/simple/",
            "http://host other/simple/",
            "http://host\nother/",
            "http://a%20b/",
            "http://a\\b/",
            "http://[::1]bad/",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                core.validate_index(url)

    def test_isolation(self):
        with patch.dict(os.environ, PIP_TRUSTED_HOST="old", PIP_EXTRA_INDEX_URL="http://old/"):
            env = core.clean_env("http://NEXUS:8081/repository/pypi/simple/")
            self.assertEqual(env["PIP_TRUSTED_HOST"], "nexus:8081")
            self.assertNotIn("PIP_EXTRA_INDEX_URL", env)
            self.assertEqual(env["PIP_CONFIG_FILE"], os.devnull)
            self.assertNotIn("PIP_TRUSTED_HOST", core.clean_env("https://nexus/simple/"))
            self.assertEqual(core.clean_env()["PIP_TRUSTED_HOST"], "old")
            self.assertEqual(os.environ["PIP_TRUSTED_HOST"], "old")

    def test_nexus_style_index(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, NO_PROXY="127.0.0.1"):
            root = Path(tmp)
            index_path = "repository/pypi-group/simple/"
            pkg = root / index_path / "pyshelf-demo"
            pkg.mkdir(parents=True)
            wheel(pkg, "2.0")
            filename = next(pkg.glob("*.whl")).name
            (pkg / "index.html").write_text(f'<a href="{filename}">{filename}</a>', encoding="utf8")
            handler = functools.partial(Handler, directory=str(root))
            with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    index = f"http://127.0.0.1:{server.server_port}/{index_path}"
                    self.assertEqual(sources.probe(index, "PyShelf_Demo", 5)[2], "可用")
                    self.assertIn("404", sources.probe(index, "missing", 5)[2])
                    data = scan(sys.executable)
                    data.update(index=index, options=dict(timeout=5, retries=0))
                    folder, plan = offline.download(
                        sys.executable,
                        data,
                        root / "out",
                        "pyshelf-demo==2.0",
                        lambda _: None,
                        lambda: False,
                    )
                    self.assertEqual(plan["files"][0]["file"], filename)
                    self.assertEqual(
                        (Path(folder) / filename).read_bytes(), (pkg / filename).read_bytes()
                    )
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
