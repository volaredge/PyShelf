"""Parse data only. Do not import or extract files during discovery."""

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from packaging.specifiers import SpecifierSet
from packaging.version import Version

from pyshelf import SERIES, __version__
from pyshelf.services.system import linked

API = "1.0"
GROUPS = {
    "projects": "项目工作区",
    "packages": "依赖管理",
    "environment": "环境管理",
    "offline": "离线部署",
    "tools": "更多工具",
}
BUILTINS = {
    "pyshelf.workbench": ("workbench", 12),
    "pyshelf.projects": ("projects", 6),
    "pyshelf.editor": ("editor", 11),
    "pyshelf.templates": ("templates", 8),
    "pyshelf.graph": ("graph", 1),
    "pyshelf.rules": ("rules", None),
    "pyshelf.diagnostics": ("diagnostics", 14),
    "pyshelf.snapshots": ("snapshots", 2),
    "pyshelf.download": ("download", None),
    "pyshelf.import": ("import", None),
    "pyshelf.repository": ("repository", 7),
    "pyshelf.tasks": ("tasks", 9),
    "pyshelf.storage": ("storage", 4),
    "pyshelf.history": ("history", 5),
}
LIMITS = {"plugin.json": 32768, "plugin.py": 1024 * 1024}
MAX_ARCHIVE = 2 * 1024 * 1024
ID = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_-]*){1,5}")
PERMISSIONS = {
    "environment.read",
    "history.read",
    "cache.manage",
    "task.submit",
    "logs.view",
    "network",
}


@lru_cache(maxsize=256)
def supports_release(requirement):
    """Compare old major.minor constraints to the series and dated ones to the release."""
    for spec in SpecifierSet(requirement):
        dated = re.match(r"^v?\d{4}(?:\.|$)", spec.version, re.IGNORECASE)
        if not spec.contains(__version__ if dated else SERIES, prereleases=True):
            return False
    return True


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    group: str
    icon: str
    description: str
    permissions: tuple
    dependencies: dict
    requires: str
    api: str
    path: Path
    digest: str
    source: bytes
    builtin: bool

    @property
    def key(self):
        return BUILTINS[self.id][0] if self.builtin else self.id

    def compatibility(self):
        if self.api != API:
            return f"插件需要 SDK {self.api}，当前为 {API}"
        if not supports_release(self.requires):
            return f"插件要求 PyShelf {self.requires}，当前为 {__version__}"
        return ""


def bounded_file(path, limit):
    if linked(path) or not path.is_file():
        raise ValueError("插件文件不能是链接或特殊文件")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("文件为空或超出大小限制")
    return data


def unpack(data):
    if len(data) > MAX_ARCHIVE:
        raise ValueError("插件包超过 2 MiB")
    with ZipFile(BytesIO(data)) as z:
        if sorted(z.namelist()) != sorted(LIMITS):
            raise ValueError("插件包根目录只能包含 plugin.json 和 plugin.py")
        files = {}
        for name, limit in LIMITS.items():
            info = z.getinfo(name)
            if info.file_size > limit or info.compress_type not in (0, 8) or info.flag_bits & 1:
                raise ValueError("文件过大、已加密或压缩方式不支持")
            with z.open(info) as f:
                files[name] = f.read(limit + 1)
            if not files[name] or len(files[name]) > limit:
                raise ValueError("插件内容无效")
        return files


def read_manifest(path, builtin_id=None, archive=None):
    path = Path(path)
    if linked(path):
        raise ValueError("请使用本机普通文件或目录")
    if archive is not None or path.is_file():
        files = unpack(archive if archive is not None else bounded_file(path, MAX_ARCHIVE))
    else:
        files = {name: bounded_file(path / name, n) for name, n in LIMITS.items()}
    raw = files["plugin.json"]
    source = files["plugin.py"]
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("plugin.json 需要一个对象")

    def field(name, default="", limit=80):
        value = data.get(name, default)
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > limit
            or not value.isprintable()
        ):
            raise ValueError("无效的插件字段 " + name)
        return value.strip()

    pid = field("id")
    if not ID.fullmatch(pid) or (builtin_id and pid != builtin_id):
        raise ValueError("请使用有效的点分插件 ID")
    if not builtin_id and pid.startswith("pyshelf."):
        raise ValueError("pyshelf.* 是内置插件的保留名称")
    version = field("version")
    Version(version)
    requires = field("requires_pyshelf", ">=5.0,<6")
    SpecifierSet(requires)
    perms = data.get("permissions", [])
    deps = data.get("dependencies", {})
    group = field("group", "tools")
    glyph = field("icon", "puzzle-outline")
    if group not in GROUPS or not re.fullmatch("[a-z0-9-]+", glyph):
        raise ValueError("未知菜单分组或图标")
    if not isinstance(perms, list) or not all(
        isinstance(p, str) and p in PERMISSIONS for p in perms
    ):
        raise ValueError("存在未支持的权限声明")
    if not isinstance(deps, dict) or len(deps) > 32:
        raise ValueError("依赖项必须是 ID 到版本范围的映射，最多 32 项")
    for name, spec in deps.items():
        if not ID.fullmatch(name) or not isinstance(spec, str):
            raise ValueError("插件依赖声明无效")
        SpecifierSet(spec)
    if field("entry", "plugin:Extension") != "plugin:Extension":
        raise ValueError("SDK 1.0 入口必须为 plugin:Extension")
    digest = hashlib.sha256(len(raw).to_bytes(4, "big") + raw + source).hexdigest()
    return Manifest(
        pid,
        field("name", limit=24),
        version,
        GROUPS[group],
        glyph,
        field("description", "暂无说明", 500),
        tuple(perms),
        deps,
        requires,
        field("api_version"),
        path,
        digest,
        source,
        bool(builtin_id),
    )
