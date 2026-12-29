"""Read import declarations without importing or running the scanned project."""

import ast
import os
import sys
import tokenize
from collections import defaultdict
from pathlib import Path

from packaging.utils import canonicalize_name

from pyshelf.services.system import linked

ALIASES = {
    "PIL": "Pillow",
    "sklearn": "scikit-learn",
    "cv2": "opencv-python",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "Crypto": "pycryptodome",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "dotenv": "python-dotenv",
    "dateutil": "python-dateutil",
    "win32api": "pywin32",
    "win32com": "pywin32",
    "fitz": "PyMuPDF",
    "serial": "pyserial",
    "jwt": "PyJWT",
    "attr": "attrs",
    "skimage": "scikit-image",
}
COMMON = set(
    """requests numpy pandas flask django fastapi scipy matplotlib seaborn pytest
PySide6 PySide2 PyQt6 PyQt5 qtawesome openpyxl xlsxwriter sqlalchemy pydantic httpx
selenium lxml aiohttp uvicorn rich pillow packaging pip setuptools torch tensorflow
tqdm pyarrow polars redis pymysql psutil paramiko jinja2 click pillow black chardet
cryptography certifi urllib3 regex scrapy openai streamlit plotly sqlalchemy""".split()
)
IGNORE = {
    ".git",
    ".idea",
    ".vscode",
    ".tox",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
    "site-packages",
    ".mypy_cache",
    ".pytest_cache",
    "__pypackages__",
}


def analyse(root, data, log, stop):
    base = Path(root)
    single = base if base.is_file() and base.suffix.lower() in (".py", ".pyw") else None
    if single:
        base = single.parent
    if not base.is_dir():
        raise ValueError("请选择有效项目目录。")
    refs = defaultdict(set)
    errors = []
    local = set()
    files = 0

    def on_error(exc):
        errors.append(str(exc))

    for path, dirs, names in os.walk(base, onerror=on_error):
        if stop():
            raise InterruptedError
        p = Path(path)
        if "pyvenv.cfg" in names:
            dirs.clear()
            continue
        dirs[:] = [
            n
            for n in dirs
            if n.lower() not in IGNORE and not n.startswith(".") and not linked(p / n)
        ]
        if p in (base, base / "src"):
            local.update(dirs)
            local.update(Path(n).stem for n in names if n.endswith((".py", ".pyw")))
        if single:
            dirs.clear()
            names = [single.name]
        for name in names:
            if stop():
                raise InterruptedError
            f = p / name
            if f.suffix.lower() not in (".py", ".pyw") or linked(f):
                continue
            rel = str(f.relative_to(base))
            files += 1
            if files % 100 == 0:
                log(f"已读取 {files} 个源码文件")
            try:
                if f.stat().st_size > 4 * 1024 * 1024:
                    raise ValueError("文件超过 4 MiB")
                with tokenize.open(f) as stream:
                    tree = ast.parse(stream.read(), filename=rel)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        mods = [n.name for n in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                        mods = [node.module]
                    else:
                        continue
                    for mod in mods:
                        key = mod.split(".")[0]
                        if (
                            not (p / (key + ".py")).is_file()
                            and not (p / key / "__init__.py").is_file()
                        ):
                            refs[key].add(rel)
            except (
                ValueError,
                SyntaxError,
                UnicodeError,
                OSError,
                LookupError,
                RecursionError,
            ) as exc:
                errors.append(f"{rel} · {exc}")
    if not files:
        raise ValueError("未发现 .py 或 .pyw 文件，请选择项目根目录。")
    packages = data.get("packages", {})
    mapping = defaultdict(set)
    for key, entry in packages.items():
        for mod in entry.get("modules", []):
            mapping[mod].add(key)
    std = set(data.get("stdlib") or sys.stdlib_module_names)
    rows = []
    for mod in sorted(set(refs) - local - std, key=str.lower):
        keys = mapping.get(mod, set())
        key = canonicalize_name(ALIASES.get(mod, mod))
        known = mod in ALIASES or mod in COMMON or key in packages
        if len(keys) == 1:
            key = next(iter(keys))
            known = True
        elif len(keys) > 1:
            key = ""
            known = False
        rows.append(
            dict(
                module=mod, name=key if known else "", files=sorted(refs[mod]), choices=sorted(keys)
            )
        )
    log(f"读取 {files} 个文件 · 第三方或待确认模块 {len(rows)} 个 · 跳过 {len(errors)} 个")
    for line in errors[:25]:
        log(line)
    return rows, files, errors
