"""Environment discovery, read-only scan protocol and dependency analysis."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

# Run in the target environment. It does not need PySide6 or packaging.
PROBE = r"""
import sys
if sys.path and sys.path[0] == '':
    sys.path.pop(0)
import os, json, platform, sysconfig, struct, site
from functools import lru_cache
from importlib import metadata
v = sys.implementation.version
impl_version = '%s.%s.%s' % (v.major, v.minor, v.micro)
if v.releaselevel != 'final':
    impl_version += v.releaselevel[0] + str(v.serial)
env = dict(
    os_name=os.name, sys_platform=sys.platform, platform_system=platform.system(),
    platform_machine=platform.machine(), platform_release=platform.release(),
    platform_version=platform.version(), implementation_name=sys.implementation.name,
    implementation_version=impl_version, python_version='%s.%s' % sys.version_info[:2],
    python_full_version=platform.python_version(),
    platform_python_implementation=platform.python_implementation(), extra=''
)
venv = sys.prefix != sys.base_prefix
@lru_cache(maxsize=256)
def norm(p):
    return os.path.normcase(os.path.realpath(p))
def inside(p, root):
    if not root:
        return False
    try:
        return os.path.commonpath([norm(p),norm(root)]) == norm(root)
    except (ValueError,OSError):
        return False
base_exe = getattr(sys,'_base_executable',None) or sys.executable
base_sites=site.getsitepackages([sys.base_prefix,sys.base_exec_prefix])
visible={norm(x) for x in sys.path if x}
shared=venv and any(norm(x) in visible for x in base_sites if os.path.basename(x).lower()=='site-packages')
user_site=site.getusersitepackages()
@lru_cache(maxsize=256)
def location(path):
    inherited=bool(venv and not inside(path,sys.prefix))
    origin=('私有' if venv and not inherited else '用户' if inside(path,user_site)
            else '公共' if inside(path,sys.base_prefix) else '外部')
    return inherited, origin
rows, errors = [], []
for d in metadata.distributions():
    try:
        m = d.metadata
        name, version = m['Name'], m['Version']
        path=str(d.locate_file(''))
        if not name or not version:
            errors.append(path)
            continue
        inherited, origin = location(path)
        rows.append(dict(name=str(name), version=str(version),origin=origin,inherited=inherited,
            summary=str(m.get('Summary') or '')[:800], path=path,
            requires=m.get_all('Requires-Dist') or [],
            modules=(d.read_text('top_level.txt') or '').splitlines(),
            source=bool(d.read_text('direct_url.json'))))
    except Exception as exc:
        errors.append(str(exc))
print('PYSHELF:' + json.dumps(dict(stdlib=sorted(getattr(sys,'stdlib_module_names',())),env=env, rows=rows, errors=errors,
    exe=sys.executable, root=sysconfig.get_path('purelib'), bits=struct.calcsize('P')*8,
    venv=venv,shared=shared,prefix=sys.prefix,base_prefix=sys.base_prefix,base_exe=base_exe), ensure_ascii=True))
"""

INDEXES = {
    "pip 默认": "",
    "PyPI 官方": "https://pypi.org/simple",
    "清华镜像": "https://pypi.tuna.tsinghua.edu.cn/simple",
}


CUSTOM_INDEX = "自定义 HTTP / HTTPS 源"


def validate_index(url):
    if not url:
        return ""
    error = "请输入有效的 HTTP 或 HTTPS 地址，不能包含账号、密码、查询参数或片段。"
    try:
        parsed = urlsplit(url)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise ValueError(error) from None
    if (
        parsed.scheme not in ("http", "https")
        or not host
        or parsed.username is not None
        or port == 0
        or parsed.netloc.endswith(":")
        or any(c in "\\?#" or c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
    ):
        raise ValueError(error)
    # Only a single literal host may reach pip's trusted-host list. Never allow
    # wildcards, encoded delimiters or a second origin in the authority.
    if parsed.scheme == "https":
        return url
    if ":" in host:
        if not re.fullmatch(r"\[[0-9a-fA-F:.]+\](?::[0-9]+)?", parsed.netloc):
            raise ValueError(error)
    elif not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._-]*(?::[0-9]+)?", parsed.netloc):
        raise ValueError(error)
    return url


def http_host(index):
    """Return the selected HTTP authority including its explicit port, if any."""
    if not index.lower().startswith("http://"):
        return ""
    return urlsplit(validate_index(index)).netloc.lower()


# One GUI process owns one network policy. Worker threads consult it before I/O.
OFFLINE_MESSAGE = "完全离线模式已阻止联网操作。可在设置中心的「网络与安全」中切换。"
offline_only = False


def require_online():
    if offline_only:
        raise PermissionError(OFFLINE_MESSAGE)


def clean_env(index=""):
    env = os.environ.copy()
    for key in (
        "PYTHONHOME",
        "PYTHONPATH",
        "QT_PLUGIN_PATH",
        "QT_QPA_PLATFORM_PLUGIN_PATH",
        "QML2_IMPORT_PATH",
        "PIP_TARGET",
        "PIP_PREFIX",
        "PIP_ROOT",
        "VIRTUAL_ENV",
    ):
        env.pop(key, None)
    env.update(
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        PIP_NO_INPUT="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_PROGRESS_BAR="off",
        PIP_NO_COLOR="1",
    )
    if index:
        require_online()
    if index or offline_only:
        for name in list(env):
            if name.upper().startswith("PIP_"):
                del env[name]
        env.update(
            PIP_CONFIG_FILE=os.devnull,
            PIP_INDEX_URL=validate_index(index),
            PIP_NO_INPUT="1",
            PIP_DISABLE_PIP_VERSION_CHECK="1",
            PIP_PROGRESS_BAR="off",
            PIP_NO_COLOR="1",
        )
        if offline_only:
            env.pop("PIP_INDEX_URL", None)
            env["PIP_NO_INDEX"] = "1"
        trusted = http_host(index)
        if trusted:
            env["PIP_TRUSTED_HOST"] = trusted
    return env


def discover():
    paths = []

    def add(p):
        if not p:
            return
        path = Path(p).absolute()
        if "windowsapps" in str(path).lower() or not path.is_file():
            return
        if path not in paths and (
            not getattr(sys, "frozen", False) or path != Path(sys.executable)
        ):
            paths.append(path)

    launcher = shutil.which("py.exe")
    if launcher:
        try:
            result = subprocess.run(
                [launcher, "-0p"],
                capture_output=True,
                timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env=clean_env(),
            )
            for line in result.stdout.decode("utf-8", "replace").splitlines():
                match = re.search(r"([a-z]:\\.*?python(?:[0-9.]+)?\.exe)\s*$", line, re.I)
                if match:
                    add(match[1])
        except (OSError, subprocess.TimeoutExpired):
            pass
    add(shutil.which("python.exe"))
    for base in [
        Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Python",
        Path(os.getenv("ProgramFiles", "C:/Program Files")),
        Path("C:/"),
    ]:
        for path in sorted(base.glob("Python*/python.exe"), reverse=True):
            add(path)
    if not getattr(sys, "frozen", False):
        add(sys.executable)
    return [str(p) for p in paths]


def parse_scan(output):
    record = next((s[8:] for s in reversed(output.splitlines()) if s.startswith("PYSHELF:")), "")
    if not record:
        raise ValueError("解释器没有返回有效数据，请选择 Python 3.8 或更高版本。")
    data = json.loads(record)
    packages = {}
    for item in data.pop("rows"):
        key = canonicalize_name(item["name"])
        item.setdefault("inherited", False)
        item.setdefault("origin", "公共")
        item["fallback"] = ""
        if key in packages:
            if item["inherited"] and not packages[key]["inherited"]:
                packages[key]["fallback"] = packages[key]["fallback"] or item["version"]
                continue
            data["errors"].append("重复记录，采用搜索路径中的首项：" + key)
            continue
        item.update(key=key, deps=[], used=[], issues=[], latest="")
        packages[key] = item
    for item in packages.values():
        for raw in item["requires"]:
            try:
                req = Requirement(raw)
                if req.marker and not req.marker.evaluate(environment=data["env"]):
                    continue
            except Exception:
                data["errors"].append(f"{item['name']} 无法解析依赖项 {raw[:120]}")
                continue
            key = canonicalize_name(req.name)
            child = packages.get(key)
            problem = ""
            if not child:
                problem = "未安装"
            else:
                if item["key"] not in child["used"]:
                    child["used"].append(item["key"])
                try:
                    if req.specifier and not req.specifier.contains(
                        Version(child["version"]), prereleases=True
                    ):
                        problem = "已装 " + child["version"]
                except InvalidVersion:
                    data["errors"].append("无法比较版本：" + child["name"])
            desc = req.name + str(req.specifier)
            if problem:
                item["issues"].append(f"{desc} · {problem}")
            item["deps"].append((key, desc, problem))
    data["packages"] = dict(sorted(packages.items()))
    return data


def update_map(output, packages):
    result = {}
    rows = json.loads(output)
    if not isinstance(rows, list):
        raise ValueError("pip 返回了意外的版本信息。")
    for row in rows:
        key = canonicalize_name(row["name"])
        if key in packages and Version(row["latest_version"]) > Version(packages[key]["version"]):
            result[key] = str(Version(row["latest_version"]))
    return result


def upgrade_spec(item):
    name = canonicalize_name(item["name"], validate=True)
    if item["source"]:
        raise ValueError("本地、可编辑或 URL 安装的包需从原来源更新。")
    ver = Version(item["latest"])
    if ver <= Version(item["version"]):
        raise ValueError("目标版本需高于已安装版本。")
    return f"{name}=={ver}"


def arguments(kind, item=None):
    prefix = ["-X", "utf8"]
    if kind == "scan":
        return prefix + ["-c", PROBE]
    pip = prefix + [
        "-m",
        "pip",
        "--disable-pip-version-check",
        "--no-input",
        "--retries",
        "1",
        "--timeout",
        "12",
    ]
    if kind == "updates":
        return pip + ["list", "--outdated", "--format=json", "--no-color"]
    if kind == "upgrade":
        return pip + ["install", "--upgrade", upgrade_spec(item)]
    if kind == "uninstall":
        name = canonicalize_name(item["name"], validate=True)
        if item.get("inherited"):
            raise ValueError("当前环境仅引用此包，不能卸载公共版本。")
        if name == "pip":
            raise ValueError("无法从工具内卸载 pip。")
        return pip + ["uninstall", "-y", name]
    raise ValueError(kind)


def export_text(packages):
    return "".join(
        f"{canonicalize_name(p['name'], validate=True)}=={Version(p['version'])}\n"
        for p in packages.values()
    )


def sanitize(message):
    return re.sub(r"(?i)(https?://)[^/\s]+@", r"\1***@", message)


def conflicts(data, changes):
    """Check constraints declared by installed packages that will stay in place."""
    proposed = {canonicalize_name(x["name"]): Version(x["version"]) for x in changes}
    issues = set()
    for key, item in data["packages"].items():
        if key in proposed:
            try:
                if Version(item["version"]) != proposed[key]:
                    continue
            except InvalidVersion:
                continue
        for name, desc, _ in item["deps"]:
            if name not in proposed:
                continue
            req = Requirement(desc)
            if req.specifier and not req.specifier.contains(proposed[name], prereleases=True):
                issues.add(f"{item['name']} 需要 {desc}，计划安装 {proposed[name]}")
    return sorted(issues)


def describe_changes(data, changes):
    lines = []
    for p in changes:
        key = canonicalize_name(p["name"], validate=True)
        version = p["version"]
        old = data["packages"].get(key)
        before = old["version"] if old else ""
        if not before:
            action = "新增"
        elif Version(before) == Version(version):
            action = "已有"
        else:
            action = "降级" if Version(version) < Version(before) else "升级"
        lines.append(
            f"{action}    {key}    "
            + (before + " → " if before and before != version else "")
            + version
        )
    return lines
