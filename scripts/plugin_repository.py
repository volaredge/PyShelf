"""Publish local PyShelf packages and check the GitHub download catalog without loading plugins."""

import argparse
import hashlib
import html
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REPO = ROOT / "plugin-repository"
MARKER = "<!-- catalog -->"


def inspect(path):
    from pyshelf.plugin.manifest import MAX_ARCHIVE, bounded_file, read_manifest

    data = bounded_file(path, MAX_ARCHIVE)
    spec = read_manifest(path, archive=data)
    compile(spec.source, "plugin.py", "exec")
    return spec, data


def location(spec):
    if not re.fullmatch(r"[a-zA-Z0-9_+.!-]+", spec.version):
        raise ValueError("版本号不能包含空格或路径分隔符")
    return Path("packages", spec.id, f"{spec.id}-{spec.version}.pysplugin")


def add(repo, source):
    from pyshelf.plugin.manifest import read_manifest
    from pyshelf.services.system import linked
    from scripts.build_plugin import build

    with TemporaryDirectory() as tmp:
        path = build(source, Path(tmp)) if source.is_dir() else source
        spec, data = inspect(path)
    if spec.compatibility():
        raise ValueError(spec.compatibility())
    target = repo / location(spec)
    if any(linked(p) for p in (repo, repo / "packages", target.parent, target)):
        raise ValueError("仓库路径不能使用链接")
    target.parent.mkdir(parents=True, exist_ok=True)
    for old in target.parent.glob("*.pysplugin"):
        previous = read_manifest(old)
        if Version(previous.version) == Version(spec.version):
            if previous.digest != spec.digest:
                raise ValueError(f"{old.name} 已发布，内容变更请提高版本号")
            return old
    with target.open("xb") as output:
        output.write(data)
    return target


def markdown(value):
    return re.sub(r"([\\`*_\[\]~|])", r"\\\1", html.escape(value))


def catalog(repo):
    items = []
    seen = set()
    for path in sorted((repo / "packages").rglob("*.pysplugin")):
        spec, data = inspect(path)
        rel = path.relative_to(repo).as_posix()
        key = (spec.id, Version(spec.version))
        if rel != location(spec).as_posix() or key in seen:
            raise ValueError(f"安装包路径不匹配或版本重复：{rel}")
        seen.add(key)
        items.append(
            dict(
                id=spec.id,
                name=spec.name,
                version=spec.version,
                group=spec.group,
                description=spec.description,
                requires_pyshelf=spec.requires,
                api_version=spec.api,
                permissions=list(spec.permissions),
                dependencies=spec.dependencies,
                path=rel,
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                content_sha256=spec.digest,
            )
        )
    if not items:
        raise ValueError("仓库中没有插件包")
    items.sort(key=lambda item: Version(item["version"]), reverse=True)
    items.sort(key=lambda item: item["id"])
    return items


def update(repo, check=False):
    items = catalog(repo)
    header, marker, _ = (repo / "README.md").read_text(encoding="utf8").partition(MARKER)
    if not marker:
        raise ValueError("下载页缺少 " + MARKER)
    lines = [
        header + marker,
        "",
        "| 插件 | 菜单 | 功能说明 | PyShelf / SDK | 权限 | 下载 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in items:
        perms = "、".join(item["permissions"]) or "未声明"
        lines.append(
            f"| **{markdown(item['name'])}**<br>`{item['id']}` | {item['group']} "
            f"| {markdown(item['description'])} | `{item['requires_pyshelf']}` / {markdown(item['api_version'])} "
            f"| {perms} | [下载 {item['version']}](./{item['path']}?raw=true) |"
        )
    files = {
        "README.md": "\n".join(lines) + "\n",
        "index.json": json.dumps(
            {"schema_version": 1, "plugins": items}, ensure_ascii=False, indent=2
        )
        + "\n",
        "SHA256SUMS.txt": "".join(f"{i['sha256']}  {i['path']}\n" for i in items),
    }
    for name, text in files.items():
        path = repo / name
        if path.is_file() and path.read_text(encoding="utf8") == text:
            continue
        if check:
            raise ValueError(f"{name} 与安装包不一致，请核对文件后重新生成")
        path.write_text(text, encoding="utf8", newline="\n")
    return len(items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="维护本地插件仓库，默认重建索引，不联网。")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--add", type=Path, help="加入插件源码目录或已有安装包")
    group.add_argument("--check", action="store_true", help="只读校验安装包、索引和下载表")
    args = parser.parse_args()
    try:
        if args.add:
            update(REPO, check=True)
            print(add(REPO, args.add))
        print(f"仓库共 {update(REPO, args.check)} 个安装包")
    except (OSError, BadZipFile, ValueError, SyntaxError) as error:
        parser.exit(1, f"仓库检查失败：{error}\n")
