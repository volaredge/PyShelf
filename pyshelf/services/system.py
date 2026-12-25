"""Disk usage, pip cache and virtual environment tools."""

import json
import os
import stat
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pyshelf.services import core
from pyshelf.services.environments import mode

DISK_PROBE = r"""
import sys,os,json,csv,stat,io
if sys.path and sys.path[0]=='':
    sys.path.pop(0)
from importlib import metadata
from functools import lru_cache
@lru_cache(maxsize=256)
def norm(p):
    return os.path.normcase(os.path.realpath(p))
root=norm(sys.prefix)
def files(dist,folder):
    # A wheel's RECORD already lists the installed paths. No hash objects needed.
    record=dist.read_text('RECORD')
    if record:
        for row in csv.reader(io.StringIO(record)):
            if row and row[0]:
                yield os.path.join(folder,row[0])
    else:
        for f in dist.files or ():
            yield dist.locate_file(f)
rows=[]
for dist in metadata.distributions():
    try:
        folder=str(dist.locate_file(''))
        if sys.prefix!=sys.base_prefix:
            if os.path.commonpath([root,norm(folder)])!=root:
                continue
        size=count=missing=0
        for path in files(dist,folder):
            try:
                info=os.stat(path,follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    continue
                size+=info.st_size
                count+=1
            except (OSError,ValueError):
                missing+=1
        rows.append([dist.metadata['Name'],size,count,missing,folder])
    except Exception:
        pass
print('DISK:'+json.dumps(rows))
"""


def command(exe, args, timeout=150):
    p = subprocess.run(
        [exe, "-X", "utf8", *args],
        cwd=str(Path(exe).parent),
        env=core.clean_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if p.returncode:
        raise ValueError(core.sanitize((p.stderr or p.stdout).strip()[-1200:]))
    return p.stdout.strip()


def cache(exe, action):
    return command(exe, ["-m", "pip", "--disable-pip-version-check", "cache", action])


def measure(exe):
    with ThreadPoolExecutor(max_workers=2) as pool:
        cache_info = pool.submit(_measure_cache, exe)
        rows = _measure_packages(exe)
        return rows, *cache_info.result()


def _measure_packages(exe):
    raw = command(exe, ["-c", DISK_PROBE])
    rows = json.loads(next(s[5:] for s in reversed(raw.splitlines()) if s.startswith("DISK:")))
    return sorted(rows, key=lambda x: -x[1])


def _measure_cache(exe):
    folder = err = ""
    size = count = 0
    try:
        folder = cache(exe, "dir").splitlines()[-1].strip()
        if not Path(folder).is_absolute() or Path(folder).parent == Path(folder):
            raise ValueError("无法识别缓存目录")
        pending = [folder]
        while pending:
            try:
                entries = os.scandir(pending.pop())
            except FileNotFoundError:
                # pip creates its cache lazily and can purge it during a scan.
                continue
            with entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                    elif stat.S_ISREG(info.st_mode):
                        size += info.st_size
                        count += 1
    except Exception as exc:
        err = str(exc)
    return folder, size, count, err


def linked(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()


def display(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n:.1f} PB"


def discover_venvs(root):
    root = Path(root)
    result = []
    visited = 0
    for path, dirs, files in os.walk(root):
        p = Path(path)
        visited += 1
        if visited > 12000:
            return result, True
        if "pyvenv.cfg" in files and (p / "Scripts" / "python.exe").is_file():
            result.append(str(p / "Scripts" / "python.exe"))
            dirs[:] = []
            continue
        dirs[:] = (
            [
                n
                for n in dirs
                if n.lower()
                not in {".git", "node_modules", "__pycache__", "site-packages", "windows"}
                and not linked(p / n)
            ]
            if len(p.relative_to(root).parts) < 6
            else []
        )
    return result, False


def create_env(exe, folder, shared=False):
    path = Path(folder)
    if not path.is_absolute() or not path.parent.is_dir() or path.exists() or linked(path):
        raise ValueError("请在选定的目录中新建一个不存在的子目录。")
    path.mkdir(exist_ok=False)
    args = ["-m", "venv"]
    if shared:
        args.append("--system-site-packages")
    command(exe, [*args, str(path)], timeout=300)
    result = path / "Scripts" / "python.exe"
    if not result.is_file():
        raise ValueError("创建后未找到 Scripts/python.exe。")
    if mode(result) != shared:
        raise ValueError("新环境的公共包配置与所选模式不符，请检查 pyvenv.cfg。")
    return str(result)
