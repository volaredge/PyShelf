"""Portable PyShelf ZIPs. Only manifest-listed, flat wheels enter the workspace."""

import hashlib
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path, PureWindowsPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from packaging.utils import parse_wheel_filename

from pyshelf.services import offline

MAX_MANIFEST = 8 * 1024**2
MAX_CONTENT = 32 * 1024**3
MAX_ENTRIES = 10002


def _parse(blob):
    try:
        plan = json.loads(blob.decode("utf-8-sig"))
        if plan["format"] not in (1, 2) or not isinstance(plan["files"], list) or not plan["files"]:
            raise ValueError
        offline.requirements("\n".join(plan["requests"]))
        offline.describe(plan["target"])
        names = set()
        for row in plan["files"]:
            name = row["file"]
            _safe(name)
            parse_wheel_filename(name)
            if name.casefold() in names:
                raise ValueError
            names.add(name.casefold())
        return plan
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("ZIP 清单内容无效，请使用完整的 PyShelf 离线包。") from exc


def _safe(part):
    if (
        not part
        or part in (".", "..")
        or part[-1] in " ."
        or any(c in '/\\:*?"<>|' or ord(c) < 32 for c in part)
        or PureWindowsPath(part).is_reserved()
    ):
        raise ValueError("ZIP 中含有不安全的路径。")


def _copy(source, dest, stop, expected):
    digest = hashlib.sha256()
    size = 0
    while True:
        if stop():
            raise InterruptedError
        block = source.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > expected["size"]:
            raise ValueError("文件大小超过清单记录。")
        digest.update(block)
        dest.write(block)
    if size != expected["size"] or digest.hexdigest() != expected["sha256"]:
        raise ValueError("哈希或文件大小与清单不一致：" + expected["file"])


def pack(directory, log, stop):
    folder = Path(directory).resolve()
    manifest = folder / offline.MANIFEST
    if not manifest.is_file() or manifest.is_symlink() or manifest.stat().st_size > MAX_MANIFEST:
        raise ValueError("请选择含有效 PyShelf.json 的离线包目录。")
    blob = manifest.read_bytes()
    plan = _parse(blob)
    rows = offline.wheels(folder, stop, log=log)
    if rows != plan["files"]:
        raise ValueError("文件与清单不一致，未生成 ZIP。请检查缺失、多余或已变化的 wheel。")
    if len(rows) + 1 > MAX_ENTRIES or sum(row["size"] for row in rows) + len(blob) > MAX_CONTENT:
        raise ValueError("离线包过大，请分批打包。")
    log(f"正在打包 {len(rows)} 个已校验的 wheel…")
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".pyshelf-pack-") as tmp:
        dest = Path(tmp) / "bundle.zip"
        # Wheels are compressed already. Stream them without recompressing.
        with ZipFile(dest, "x", compression=ZIP_STORED) as archive:
            archive.writestr(offline.MANIFEST, blob, compress_type=ZIP_DEFLATED)
            for row in rows:
                path = folder / row["file"]
                if path.is_symlink():
                    raise ValueError("不支持符号链接。")
                with (
                    path.open("rb") as source,
                    archive.open(path.name, "w", force_zip64=True) as writer,
                ):
                    _copy(source, writer, stop, row)
        for i in range(10000):
            if stop():
                raise InterruptedError
            suffix = "" if i == 0 else f"-{i}"
            output = folder.parent / (folder.name + suffix + ".zip")
            try:
                if os.name == "nt":
                    dest.rename(output)
                else:
                    os.link(dest, output)
                break
            except FileExistsError:
                continue
        else:
            raise ValueError("同名 ZIP 过多，请更换目录。")
    log(f"ZIP 已生成 · {output}")
    return output, plan


def download(exe, data, parent, specs, log, stop, target, archive):
    result = offline.download(exe, data, parent, specs, log, stop, target)
    if archive:
        pack(result[0], log, stop)
    return result


def _members(archive):
    items = archive.infolist()
    if len(items) > MAX_ENTRIES or sum(e.file_size for e in items) > MAX_CONTENT:
        raise ValueError("ZIP 内容过大，请分批导入。")
    entries = {}
    prefixes = set()
    seen = set()
    for entry in items:
        mode = stat.S_IFMT(entry.external_attr >> 16)
        if (
            mode not in (0, stat.S_IFREG, stat.S_IFDIR)
            or entry.flag_bits & 1
            or entry.orig_filename != entry.filename
            or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
        ):
            raise ValueError("ZIP 含链接、加密项或不支持的条目。")
        parts = entry.filename.removesuffix("/").split("/")
        for part in parts:
            _safe(part)
        key = entry.filename.casefold()
        if key in seen:
            raise ValueError("ZIP 中包含重名文件。")
        seen.add(key)
        if entry.is_dir():
            if len(parts) != 1 or entry.file_size:
                raise ValueError("ZIP 目录结构无效。")
            prefixes.add(parts[0])
            continue
        if len(parts) > 2 or mode == stat.S_IFDIR:
            raise ValueError("ZIP 仅允许一层离线包目录。")
        prefixes.add("/".join(parts[:-1]))
        entries[parts[-1]] = entry
    if len(prefixes) != 1 or offline.MANIFEST not in entries:
        raise ValueError("请选择只含一份 PyShelf.json 和配套 wheel 的 ZIP。")
    info = entries.pop(offline.MANIFEST)
    if info.file_size > MAX_MANIFEST:
        raise ValueError("ZIP 清单过大。")
    blob = archive.read(info)
    plan = _parse(blob)
    if set(entries) != {row["file"] for row in plan["files"]}:
        raise ValueError("ZIP 文件与清单不一致，存在缺失或多余文件。")
    return entries, blob, plan


def unpack(path, directory, data, log, stop):
    """Directory belongs to the caller and must be a fresh temporary folder."""
    directory = Path(directory)
    if any(directory.iterdir()):
        raise ValueError("解包目录必须为空。")
    if stop():
        raise InterruptedError
    with ZipFile(path) as archive:
        entries, blob, plan = _members(archive)
        if plan["target"] != offline.target(data):
            raise ValueError("环境不匹配。ZIP 目标为 " + offline.describe(plan["target"]))
        if (
            sum(e.file_size for e in entries.values()) + len(blob)
            > shutil.disk_usage(directory).free
        ):
            raise ValueError("临时目录可用空间不足。")
        log(f"正在临时解包并校验 {len(entries)} 个文件…")
        for row in plan["files"]:
            entry = entries[row["file"]]
            if entry.file_size != row["size"]:
                raise ValueError("ZIP 文件大小与清单不一致。")
            with archive.open(entry) as source, (directory / row["file"]).open("xb") as dest:
                _copy(source, dest, stop, row)
        if stop():
            raise InterruptedError
        (directory / offline.MANIFEST).write_bytes(blob)
