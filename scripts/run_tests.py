"""Run Qt suites in separate interpreters so windows and event loops stay isolated."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = [
    ["-m", "unittest", "-v", "tests.test_parallel", "tests.test_pyshelf", "tests.test_offline"],
    ["-m", "unittest", "-v", "tests.test_workspace", "tests.test_http_sources"],
    ["-m", "unittest", "-v", "tests.test_release42"],
    ["-m", "tests.test_workbench"],
    ["-m", "tests.test_release44"],
    ["-m", "tests.test_editor_ui"],
    ["-m", "tests.test_menu"],
    ["-m", "tests.test_dashboard"],
    ["-m", "tests.test_plugin_repository"],
    ["-m", "tests.test_plugins"],
    ["-m", "tests.test_optional"],
    ["-m", "tests.test_responsive"],
    ["-m", "tests.test_release_info"],
    ["-m", "tests.test_workspace_ui"],
    ["-m", "tests.test_manage"],
    ["-m", "tests.test_transfer_ui"],
    ["-m", "tests.test_pages"],
    ["-m", "tests.test_private"],
    ["main.py", "--self-test"],
]


def run():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    failed = []
    for args in SUITES:
        print("Running", *args, flush=True)
        result = subprocess.run([sys.executable, "-X", "utf8", *args], cwd=ROOT, env=env)
        if result.returncode != 0:
            failed.append(" ".join(args))
    if failed:
        print("Failed:", *failed, sep="\n")
        return 1
    print("All suites passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
