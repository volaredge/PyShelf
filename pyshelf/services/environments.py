"""Creation and reversible configuration of standard Windows virtual environments."""

import os
import re
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

SHARE = re.compile(
    rb"(?im)^([ \t]*include-system-site-packages[ \t]*=[ \t]*)(true|false)([ \t]*\r?)$"
)


def config_for(exe):
    path = Path(exe)
    if path.parent.name.lower() != "scripts" or path.name.lower() not in (
        "python.exe",
        "python3.exe",
    ):
        return None
    cfg = path.parent.parent / "pyvenv.cfg"
    return cfg if cfg.is_file() else None


def mode(exe):
    cfg = config_for(exe)
    if not cfg:
        return None
    try:
        if cfg.is_symlink() or cfg.stat().st_size > 1024 * 1024:
            return None
        pairs = SHARE.findall(cfg.read_bytes())
        return pairs[0][1].lower() == b"true" if len(pairs) == 1 else None
    except OSError:
        return None


def set_mode(exe, enabled):
    cfg = config_for(exe)
    if not cfg or mode(exe) is None or not Path(exe).is_file():
        raise ValueError("仅支持含标准 pyvenv.cfg 的 Windows venv。")
    raw = cfg.read_bytes()
    new, n = SHARE.subn(lambda m: m[1] + (b"true" if enabled else b"false") + m[3], raw)
    if n != 1 or new == raw:
        raise ValueError("配置已变化或目标模式已经生效，请刷新后重试。")
    backup = cfg.with_name(
        "pyvenv.cfg.pyshelf-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".bak"
    )
    with backup.open("xb") as f:
        f.write(raw)
    temp = None
    try:
        with NamedTemporaryFile(
            dir=cfg.parent, delete=False, prefix=".pyshelf-", suffix=".tmp"
        ) as f:
            temp = Path(f.name)
            f.write(new)
        if cfg.is_symlink() or cfg.read_bytes() != raw:
            raise ValueError("配置已被其他程序更改，未覆盖原文件。")
        os.replace(temp, cfg)
    finally:
        if temp and temp.exists():
            temp.unlink(missing_ok=True)
    return str(backup)


def validate_path(parent, name):
    name = name.strip()
    root = Path(parent.strip())
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("请选择有效的项目目录。")
    if (
        not name
        or name in (".", "..")
        or Path(name).name != name
        or name.endswith(".")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or Path(name).is_reserved()
    ):
        raise ValueError("请输入合法的新文件夹名称，例如 .venv。")
    path = root / name
    if path.exists() or path.is_symlink():
        raise ValueError("目录已存在，请换一个名称。已有环境可以直接登记并设置公共包引用。")
    return path
