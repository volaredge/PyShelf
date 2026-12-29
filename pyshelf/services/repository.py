"""Flat local wheelhouse with per-file baselines and portable bundle export."""

import os
import shutil
import tempfile
from pathlib import Path

from packaging.utils import parse_wheel_filename

from pyshelf.services import offline
from pyshelf.services.system import linked


def inspect(path, stop):
    if linked(path) or not path.is_file():
        raise ValueError("跳过链接或非常规文件")
    name, version, _, tags = parse_wheel_filename(path.name)
    row = offline._wheel(path, name, version, stop)
    row["tags"] = ", ".join(sorted(map(str, tags)))
    return row


def catalog(folder, known, log, stop):
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError("仓库目录不可用，请检查路径。")
    rows = []
    for path in sorted(folder.glob("*.whl")):
        if stop():
            raise InterruptedError
        try:
            row = inspect(path, stop)
            saved = known.get(path.name)
            status = "已校验" if saved == row["sha256"] else "哈希变化" if saved else "待登记"
        except InterruptedError:
            raise
        except Exception as exc:
            row = dict(file=path.name, name=path.name, version="—", tags=str(exc), size=0)
            status = "无效文件"
        row["state"] = status
        rows.append(row)
        log(path.name + " · " + status)
    for name in known.keys() - {r["file"] for r in rows}:
        rows.append(
            dict(
                file=name,
                name=name,
                version="—",
                tags="已登记的文件不在仓库中",
                state="缺失",
                size=0,
            )
        )
    return rows


def ingest(src, folder, known, log, stop):
    dest = Path(folder).resolve()
    selected = isinstance(src, (tuple, list))
    root = None if selected else Path(src).resolve()
    if not dest.is_dir() or (root is not None and not root.is_dir()):
        raise ValueError("请选择可访问的源目录和仓库。")
    results = {}
    skipped = 0
    batches = ((Path(f).parent, [], [Path(f).name]) for f in src) if selected else os.walk(root)
    for path, dirs, files in batches:
        p = Path(path)
        dirs[:] = [
            d
            for d in dirs
            if not linked(p / d) and (p / d) != dest and d not in {".git", ".venv", "node_modules"}
        ]
        for name in files:
            if stop():
                raise InterruptedError
            if not name.lower().endswith(".whl"):
                continue
            f = p / name
            try:
                row = inspect(f, stop)
                sha = row["sha256"]
                target = dest / name
                if known.get(name, sha) != sha:
                    raise ValueError("与原登记哈希不同，保留原记录")
                if linked(target):
                    raise ValueError("目标是链接")
                if target.exists():
                    if f != target and inspect(target, stop)["sha256"] != sha:
                        raise ValueError("同名不同内容，未覆盖")
                else:
                    with tempfile.TemporaryDirectory(dir=dest, prefix=".import-") as temp:
                        staged = Path(temp) / name
                        shutil.copyfile(f, staged)
                        if inspect(staged, stop)["sha256"] != sha:
                            raise ValueError("复制后校验失败")
                        if target.exists():
                            raise ValueError("目标已存在")
                        staged.rename(target)
                results[name] = sha
                log("已登记 · " + name)
            except InterruptedError:
                raise
            except Exception as exc:
                skipped += 1
                log(f"跳过 {name} · {exc}")
    log(f"已核验 {len(results)} 个，跳过 {skipped} 个")
    return results, skipped


def bundle(exe, data, folder, known, parent, specs, log, stop, online=False):
    """Only expose verified wheels to pip. Resolve all dependencies before export."""
    if not known:
        raise ValueError("请先导入可信 wheel，建立校验记录。")
    with tempfile.TemporaryDirectory(prefix="pyshelf-verified-") as tmp:
        count = 0
        for name, digest in known.items():
            if stop():
                raise InterruptedError
            if Path(name).name != name:
                raise ValueError("文件名无效")
            src = Path(folder) / name
            if not src.is_file() or linked(src):
                continue
            dest = Path(tmp) / name
            try:
                os.link(src, dest)
            except OSError:
                shutil.copyfile(src, dest)
            if inspect(dest, stop)["sha256"] != digest:
                raise ValueError("哈希变化，已停止使用 " + name)
            count += 1
        if not count:
            raise ValueError("仓库没有可用的已登记文件。")
        log(f"已校验 {count} 个文件，正在解析目标环境依赖")
        folder, plan = offline.download(
            exe, data, parent, specs, log, stop, wheelhouse=Path(tmp), online=online
        )
        for row in plan["files"]:
            expected = known.get(row["file"])
            if (not online or expected) and expected != row["sha256"]:
                (Path(folder) / offline.MANIFEST).unlink(missing_ok=True)
                raise ValueError("所选文件与仓库哈希不一致，导出已中止。")
        return folder, plan
