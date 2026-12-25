"""Exercise the bounded worker pools without contacting any external index."""

import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from pyshelf.services import core, offline, system, updates


def packages(count):
    return {"pip": {"version": "24"}, **{f"pkg-{n}": {"version": "1"} for n in range(count - 1)}}


class ParallelTests(unittest.TestCase):
    def test_batch_limits(self):
        for n, expected in [(23, 1), (24, 2), (36, 3), (48, 4), (500, 4), (3000, 1)]:
            self.assertEqual(len(updates.batches(sys.executable, packages(n))), expected)
        for version in ("21.0", "invalid"):
            items = packages(64)
            items["pip"]["version"] = version
            self.assertEqual(
                updates.batches(sys.executable, items),
                [[sys.executable, *core.arguments("updates")]],
            )

    def test_update_groups_concurrent_and_disjoint(self):
        items = packages(65)
        barrier = threading.Barrier(4, timeout=8)
        progress = []

        def fetch(cmd, env, stop):
            barrier.wait()
            excluded = {arg.split("=", 1)[1] for arg in cmd if arg.startswith("--exclude=")}
            return [
                {"name": name, "latest_version": "100"} for name in items.keys() - excluded
            ], "notice"

        with patch.object(updates, "_fetch", fetch):
            result, err = updates.query(
                sys.executable, items, {}, threading.Event(), lambda i, n: progress.append((i, n))
            )
        self.assertCountEqual([row["name"] for row in json.loads(result)], items.keys())
        self.assertEqual(err, "notice")
        self.assertEqual(progress, [(i, 4) for i in range(5)])

    def test_failing_group_stops_other_workers(self):
        stop = threading.Event()
        barrier = threading.Barrier(4, timeout=8)

        def fetch(cmd, env, flag):
            if barrier.wait() == 0:
                raise ValueError("failed group")
            self.assertTrue(flag.wait(5))
            raise InterruptedError

        with (
            patch.object(updates, "_fetch", fetch),
            self.assertRaisesRegex(ValueError, "failed group"),
        ):
            updates.query(sys.executable, packages(100), {}, stop, lambda *_: None)
        self.assertTrue(stop.is_set())

    def test_cancel_running_process(self):
        stop = threading.Event()
        timer = threading.Timer(0.4, stop.set)
        timer.start()
        try:
            with self.assertRaises(InterruptedError):
                updates._fetch(
                    [sys.executable, "-c", "import time;time.sleep(8);print('[]')"],
                    os.environ.copy(),
                    stop,
                )
        finally:
            timer.cancel()

    def test_cache_not_created_yet(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = str(Path(tmp) / "missing")
            with patch.object(system, "cache", return_value=folder):
                self.assertEqual(system._measure_cache("python"), (folder, 0, 0, ""))

    def test_disk_tasks_overlap(self):
        barrier = threading.Barrier(2, timeout=8)

        def cache(exe):
            barrier.wait()
            return "cache", 31, 2, ""

        def scan(exe):
            barrier.wait()
            return [["demo", 32, 1, 0, "here"]]

        with (
            patch.object(system, "_measure_cache", cache),
            patch.object(system, "_measure_packages", scan),
        ):
            self.assertEqual(
                system.measure("python"), ([["demo", 32, 1, 0, "here"]], "cache", 31, 2, "")
            )

    def test_wheel_checks_order_integrity_and_cancellation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ["beta", "alpha", "delta", "gamma"]:
                with ZipFile(folder / f"{name}-1-py3-none-any.whl", "w") as z:
                    z.writestr(f"{name}-1.dist-info/METADATA", f"Name: {name}\nVersion: 1\n")
                    z.writestr("payload", bytes(1024 * 1024))
            worker = offline._wheel
            barrier = threading.Barrier(4, timeout=8)

            def check(*args):
                barrier.wait()
                return worker(*args)

            with patch.object(offline, "_wheel", check):
                rows = offline.wheels(folder, lambda: False)
            self.assertEqual([row["name"] for row in rows], ["alpha", "beta", "delta", "gamma"])
            for row in rows:
                self.assertEqual(
                    row["sha256"], hashlib.sha256((folder / row["file"]).read_bytes()).hexdigest()
                )
            with self.assertRaises(InterruptedError):
                offline.wheels(
                    folder, lambda: threading.current_thread() != threading.main_thread()
                )
            with ZipFile(folder / rows[0]["file"], "a") as z:
                z.writestr("bad.dist-info/METADATA", "Name: bad\nVersion: 2\n")
            with self.assertRaisesRegex(ValueError, "元数据无效"):
                offline.wheels(folder, lambda: False)
