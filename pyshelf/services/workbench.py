"""Discover local Python projects without importing code or starting interpreters."""

import os
import re
import stat
from pathlib import Path

from pyshelf.services.environments import config_for, mode
from pyshelf.services.policy import identity
from pyshelf.services.projects import IGNORE

MARKERS = ("requirements.txt", "pyproject.toml", "setup.cfg", "setup.py", "Pipfile")
LIMIT = 2 * 1024 * 1024


def detect(folder):
    root = Path(folder).resolve()
    if not root.is_dir():
        raise ValueError("请选择有效的项目目录。")
    exe = next(
        (
            p
            for name in (".venv", "venv", "env")
            if (p := root / name / "Scripts" / "python.exe").is_file()
            and (p.parent.parent / "pyvenv.cfg").is_file()
        ),
        None,
    )
    manifest = next((root / n for n in MARKERS[:2] if (root / n).is_file()), None)
    return dict(
        root=str(root),
        name=root.name or str(root),
        tags="",
        note="",
        favorite=False,
        exe=str(exe or ""),
        manifest=str(manifest or ""),
        repo="",
        opened=0,
    )


def discover(folder, existing):
    """Inspect the chosen directory and at most two levels of children."""
    base = Path(folder)
    found = []
    skipped = 0
    seen = set(existing)
    todo = [(base, 0)]
    limited = False
    for i, (root, depth) in enumerate(todo):
        if i >= 1500:
            limited = True
            break
        try:
            if (root / "pyvenv.cfg").is_file():
                continue
            with os.scandir(root) as items:
                names = set()
                dirs = []
                for entry in items:
                    if entry.is_symlink():
                        continue
                    if entry.is_file(follow_symlinks=False):
                        names.add(entry.name.lower())
                    elif (
                        depth < 2
                        and not entry.name.startswith(".")
                        and entry.name.lower() not in IGNORE
                        and entry.is_dir(follow_symlinks=False)
                    ):
                        info = entry.stat(follow_symlinks=False)
                        if (
                            not getattr(info, "st_file_attributes", 0)
                            & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        ):
                            dirs.append(Path(entry.path))
            marked = bool(names.intersection(MARKERS))
            script = any(n.endswith(".py") for n in names)
            if marked or (script and "__init__.py" not in names):
                row = detect(root)
                key = identity(row["root"])
                if key not in seen:
                    seen.add(key)
                    found.append(row)
            if depth == 0 or not (marked or script):
                todo.extend((d, depth + 1) for d in dirs)
        except (OSError, ValueError, RuntimeError):
            skipped += 1
    return sorted(found, key=lambda r: r["name"].casefold()), skipped, limited


def read_manifest(path):
    """TOML is always imported as a new text draft, never overwritten."""
    p = Path(path)
    if not p.is_file():
        raise ValueError("找不到依赖清单，请在项目设置中重新绑定。")
    if p.stat().st_size > LIMIT:
        raise ValueError("清单超过 2 MiB，请单独打开或拆分后再试。")
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() != ".toml":
        return text, p
    try:
        import tomllib
    except ImportError:
        raise ValueError("读取 TOML 请使用 4.3 EXE 或 Python 3.11 及以上版本。") from None
    project = tomllib.loads(text).get("project")
    deps = project.get("dependencies") if isinstance(project, dict) else None
    if not isinstance(deps, list) or not all(
        isinstance(x, str) and "\n" not in x and "\r" not in x for x in deps
    ):
        raise ValueError(
            "没有可读取的 [project].dependencies 静态依赖列表，请选择其他清单或使用项目分析。"
        )
    return "".join(dep + "\n" for dep in deps), None


def describe(row, current="", data=None):
    """Cheap checks of known paths, not a package health assessment."""
    root, exe, manifest = row["root"], row["exe"], row["manifest"]
    issues = []
    if not Path(root).is_dir():
        issues.append("目录失效")
    env = "未绑定"
    bound = bool(exe and Path(exe).is_file())
    if exe and not bound:
        issues.append("解释器失效")
        env = "路径失效"
    elif bound:
        sharing = mode(exe)
        env = ("私有共享" if sharing else "私有隔离") if sharing is not None else "已绑定"
        if data and current and identity(current) == identity(exe):
            if not data["venv"]:
                env = "公共环境"
            env += " · " + data["env"]["python_version"]
        elif sharing is not None:
            cfg = config_for(exe)
            if cfg and not cfg.is_symlink():
                try:
                    with cfg.open("rb") as stream:
                        match = re.search(
                            rb"(?im)^version[ \t]*=[ \t]*(\d+\.\d+)", stream.read(8192)
                        )
                    if match:
                        env += " · " + match[1].decode("ascii")
                except OSError:
                    pass
    if manifest and not Path(manifest).is_file():
        issues.append("清单失效")
    if row["repo"] and not Path(row["repo"]).is_dir():
        issues.append("仓库失效")
    if not exe:
        issues.append("待绑环境")
    return dict(env=env, bound=bound, issues=issues, status=issues[0] if issues else "已配置")
