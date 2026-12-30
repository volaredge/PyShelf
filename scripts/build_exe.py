"""Create a tested, single-file Windows release without touching project environments."""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
ENV = ROOT / ".venv-build"
LOG = BUILD / "build.log"
REQUIREMENTS = ROOT / "requirements-build.txt"
PY = Path(sys.executable)


def message(text):
    print(text, flush=True)
    with LOG.open("a", encoding="utf-8") as log:
        log.write(str(text) + "\n")


def invoke(cmd, *, timeout=None, env=None):
    """Stream child output to the same log as the progress messages."""
    with LOG.open("a", encoding="utf-8") as log:
        result = subprocess.run(
            [str(x) for x in cmd],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    if result.returncode:
        raise RuntimeError(f"{Path(cmd[0]).name} 退出码 {result.returncode}，请查看构建日志。")


def build_ready():
    try:
        from packaging.requirements import Requirement

        for path in (ROOT / "requirements.txt", REQUIREMENTS):
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line or line.startswith(("#", "-")):
                    continue
                req = Requirement(line)
                if not req.specifier.contains(metadata.version(req.name)):
                    return False
        return True
    except (ModuleNotFoundError, metadata.PackageNotFoundError):
        return False


def prepare(offline):
    """Only install missing build dependencies into the project's dedicated venv."""
    if build_ready():
        return None
    message("构建依赖未就绪，将使用项目独立的 .venv-build 环境。")
    wheelhouse = ROOT / "wheelhouse"
    if offline and not wheelhouse.is_dir():
        raise RuntimeError("离线构建缺少依赖，请在 wheelhouse 中放入构建依赖及其关联 wheel。")
    python = ENV / "Scripts" / "python.exe"
    if not ENV.exists():
        invoke([PY, "-m", "venv", ENV])
    if not (ENV / "pyvenv.cfg").is_file() or not python.is_file():
        raise RuntimeError(".venv-build 不是有效的 venv。请检查目录，或设置 PYSHELF_PYTHON。")
    env = dict(
        os.environ,
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_NO_INPUT="1",
        PIP_USER="0",
        PIP_REQUIRE_VIRTUALENV="1",
    )
    for name in ("PIP_TARGET", "PIP_PREFIX", "PIP_ROOT"):
        env.pop(name, None)
    if offline:
        for key in list(env):
            if key.startswith("PIP_"):
                env.pop(key, None)
        env["PIP_CONFIG_FILE"] = os.devnull
    args = [
        python,
        "-m",
        "pip",
        "--disable-pip-version-check",
        "--no-input",
        "install",
        "--only-binary=:all:",
        "-r",
        REQUIREMENTS,
    ]
    if offline:
        args += ["--no-index", "--no-cache-dir", "--find-links", wheelhouse]
    invoke(args, env=env)
    check = subprocess.run(
        [
            python,
            "-X",
            "utf8",
            "-B",
            Path(__file__).resolve(),
            "--prepared",
            *(["--offline"] if offline else []),
        ],
        cwd=ROOT,
    )
    return check.returncode


def package():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtWidgets import QApplication

    from pyshelf import APP_NAME, __version__
    from pyshelf.ui.style import logo
    from scripts.windows_version import write_resource

    message(f"[2/5] 生成图标，版本 {__version__}，PyInstaller {metadata.version('PyInstaller')}")
    app = QApplication.instance() or QApplication([])
    icon = BUILD / "PyShelf.ico"
    if not logo(256).save(str(icon), "ICO"):
        raise RuntimeError("无法保存应用图标。")
    base = APP_NAME
    version_file = BUILD / "windows-version.txt"
    write_resource(version_file)
    DIST.mkdir(exist_ok=True)
    # Don't delete dist or a running EXE. Publish only after smoke testing.
    with tempfile.TemporaryDirectory(prefix="stage-", dir=BUILD) as stage:
        stage = Path(stage)
        message("[3/5] PyInstaller 正在打包，详细输出写入 build\\build.log ...")
        args = [
            PY,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--onefile",
            "--windowed",
            "--noupx",
            "--log-level",
            "INFO",
            "--name",
            base,
            "--version-file",
            version_file,
            "--icon",
            icon,
            "--paths",
            ROOT,
            "--specpath",
            BUILD,
            "--workpath",
            BUILD / "pyinstaller",
            "--distpath",
            stage,
            "--collect-data",
            "qtawesome",
            "--hidden-import",
            "PySide6.QtSvg",
        ]
        from pyshelf.plugin.manifest import BUILTINS

        # The plugin sources are data files, so PyInstaller cannot see their imports.
        args += [
            "--hidden-import",
            "pyshelf.plugin.builtin",
            "--collect-submodules",
            "pyshelf.ui.pages",
        ]
        for plugin, _ in BUILTINS.values():
            for filename in ("plugin.json", "plugin.py"):
                args += [
                    "--add-data",
                    f"{ROOT / 'plugins' / plugin / filename}{os.pathsep}plugins/{plugin}",
                ]
        for filename in ("plugin.json", "plugin.py"):
            args += [
                "--add-data",
                f"{ROOT / 'examples' / 'environment_summary' / filename}{os.pathsep}examples/environment_summary",
            ]
        for name in (
            "PyQt5",
            "PyQt6",
            "PySide2",
            "numpy",
            "matplotlib",
            "IPython",
            "tkinter",
            "tests",
        ):
            args += ["--exclude-module", name]
        invoke([*args, ROOT / "main.py"])
        candidate = stage / (base + ".exe")
        if not candidate.is_file() or candidate.stat().st_size < 1_000_000:
            raise RuntimeError("没有生成有效的 EXE。")
        message("[4/5] 启动独立 EXE 并执行界面自检 ...")
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        for key in ("QT_QPA_PLATFORM", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
            env.pop(key, None)
        invoke([candidate, "--self-test"], timeout=90, env=env)
        final = DIST / candidate.name
        try:
            candidate.replace(final)
        except PermissionError as exc:
            raise RuntimeError(
                f"无法发布 {final}，请关闭正在运行的 PyShelf 并确认目录可写后重新构建。原文件已保留。"
            ) from exc
        message(f"[5/5] 构建完成  {final}  ({final.stat().st_size / 1048576:.1f} MB)")
    app.quit()


def main():
    parser = argparse.ArgumentParser(description="Build PyShelf for Windows.")
    parser.add_argument(
        "--offline", action="store_true", help="Use installed dependencies or wheelhouse only"
    )
    parser.add_argument("--no-pause", action="store_true", help="Do not pause in build.bat")
    parser.add_argument("--prepared", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    BUILD.mkdir(exist_ok=True)
    if not options.prepared:
        LOG.write_text(f"PyShelf build {datetime.now().isoformat()}\n", encoding="utf-8")
    os.environ.update(
        QT_API="pyside6",
        QT_QPA_PLATFORM="offscreen",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYGAME_HIDE_SUPPORT_PROMPT="1",
    )
    try:
        if os.name != "nt" or sys.version_info < (3, 10) or sys.maxsize < 2**32:
            raise RuntimeError("请使用 Windows 64 位 Python 3.10 或更高版本，推荐 3.12。")
        message(f"[1/5] 检查构建环境  Python {platform.python_version()}  {PY}")
        if options.prepared:
            if not build_ready():
                raise RuntimeError("安装依赖后版本检查未通过，请检查 requirements-build.txt。")
        else:
            rc = prepare(options.offline)
            if rc is not None:
                return rc
        package()
        return 0
    except Exception as exc:
        message(f"构建失败，{exc}")
        with LOG.open("a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        message(f"日志  {LOG}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
