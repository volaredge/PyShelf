"""Portable, pinned wheel bundles. No third-party package code is imported here."""

import hashlib
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from email.parser import BytesParser
from pathlib import Path
from threading import Event
from zipfile import ZipFile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

from pyshelf.services.core import clean_env, sanitize

MANIFEST = "PyShelf.json"
# --no-index alone would still allow direct URLs. Also isolate pip config, reject
# URL requirements and block Python network connections during offline operations.
OFFLINE_PIP = """
import sys
if sys.path and sys.path[0] == '':
    sys.path.pop(0)
def no_network(event,args):
    if event in ('socket.connect','socket.getaddrinfo','socket.gethostbyname','socket.sendto'):
        raise PermissionError('PyShelf offline mode')
sys.addaudithook(no_network)
from pip._internal.cli.main import main
sys.exit(main(sys.argv[1:]))
"""


def requirements(text):
    specs = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.partition("#")[0].strip()
        if not s:
            continue
        try:
            req = Requirement(s)
            if req.url or req.marker or not s.isascii():
                raise ValueError
        except Exception:
            raise ValueError(
                f"第 {i} 行不支持。每行填写包名和可选版本，例如 requests==2.32.3。"
                "不支持路径、URL、环境标记和 pip 选项。"
            ) from None
        if str(req) not in specs:
            specs.append(str(req))
    if not specs:
        raise ValueError("请至少填写一个需要下载的包。")
    return specs


def target(data):
    env = data["env"]
    return {
        k: env[k]
        for k in ("sys_platform", "implementation_name", "python_version", "platform_machine")
    } | {"bits": data["bits"]}


def describe(t):
    system = "Windows" if t["sys_platform"] == "win32" else t["sys_platform"]
    impl = "CPython" if t["implementation_name"] == "cpython" else t["implementation_name"]
    return f"{impl} {t['python_version']} · {system} · {t['platform_machine']} · {t['bits']} 位"


def _wheel(path, name, version, stop):
    if stop():
        raise InterruptedError
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            if stop():
                raise InterruptedError
            digest.update(block)
    with ZipFile(path) as z:
        metas = [x for x in z.infolist() if x.filename.endswith(".dist-info/METADATA")]
        if len(metas) != 1 or metas[0].file_size > 16 * 1024 * 1024:
            raise ValueError("wheel 元数据无效：" + path.name)
        meta = BytesParser().parsebytes(z.read(metas[0]), headersonly=True)
        if canonicalize_name(meta["Name"]) != name or Version(meta["Version"]) != version:
            raise ValueError("文件名与版本信息不一致：" + path.name)
        for spec in meta.get_all("Requires-Dist", []):
            if Requirement(str(spec)).url:
                raise ValueError(f"{name} 声明了 URL 依赖，无法保证完全离线安装。")
    return dict(
        file=path.name,
        name=name,
        version=str(version),
        size=path.stat().st_size,
        sha256=digest.hexdigest(),
    )


def wheels(folder, stop, workers=4):
    jobs = []
    seen = set()
    total = 0
    for path in sorted(folder.glob("*.whl")):
        if stop():
            raise InterruptedError
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"请使用本地常规文件：{path.name}")
        name, version, _, _ = parse_wheel_filename(path.name)
        if name in seen:
            raise ValueError(f"{name} 存在多个版本，请选择未经混合的原始下载目录。")
        seen.add(name)
        jobs.append((path, name, version))
        total += path.stat().st_size
    if not jobs:
        raise ValueError("未找到 .whl 文件。请选择包含 PyShelf.json 和安装包的完整目录。")
    if len(jobs) == 1 or total < 4 * 1024 * 1024:
        return [_wheel(*job, stop) for job in jobs]

    # Keep manifest order independent of completion order, even on a slow transfer disk.
    aborted = Event()

    def cancelled():
        return aborted.is_set() or stop()

    rows = [None] * len(jobs)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="wheel-check") as pool:
        try:
            for start in range(0, len(jobs), 16):
                pending = {
                    pool.submit(_wheel, *job, cancelled): i
                    for i, job in enumerate(jobs[start : start + 16], start)
                }
                for task in as_completed(pending):
                    rows[pending[task]] = task.result()
                    if stop():
                        raise InterruptedError
        except Exception:
            aborted.set()
            raise
    return rows


TARGET_PIP = """
import sys,json,os
if sys.path and sys.path[0] == '':
    sys.path.pop(0)
from pip._vendor.packaging import markers
original=markers.default_environment
target=json.loads(os.environ.pop("PYSHELF_TARGET"))
def environment():
    value=original()
    value.update(target)
    return value
markers.default_environment=environment
from pip._internal.cli.main import main
sys.exit(main(sys.argv[1:]))
"""


def run_pip(exe, args, log, stop, offline, index="", markers=None):
    env = clean_env("" if offline else index)
    base = [exe, "-X", "utf8"]
    if offline:
        for key in list(env):
            if key.upper().startswith("PIP_"):
                del env[key]
        env["PIP_CONFIG_FILE"] = os.devnull
        base += ["-c", OFFLINE_PIP]
    elif markers:
        base += ["-c", TARGET_PIP]
        env["PYSHELF_TARGET"] = json.dumps(markers)
    else:
        base += ["-m", "pip"]
    cmd = base + ["--disable-pip-version-check", "--no-input", "--no-color"] + args
    if stop():
        raise InterruptedError
    with subprocess.Popen(
        cmd,
        cwd=str(Path(exe).parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        while True:
            try:
                out = proc.communicate(timeout=0.25)[0]
                break
            except subprocess.TimeoutExpired:
                if stop():
                    proc.kill()
                    proc.communicate()
                    raise InterruptedError
        msg = sanitize(out.decode("utf-8", "replace").replace("\r", "").strip())
        if msg:
            log(msg)
        if stop():
            raise InterruptedError
        if proc.returncode:
            raise ValueError(
                "本地 pip 校验或安装失败，请查看记录。"
                if offline
                else "下载失败。请检查软件源、版本约束和是否提供匹配的 wheel。"
            )


def local_pip(exe, folder, plan, log, stop, install=False):
    extras = {}
    for spec in plan["requests"]:
        req = Requirement(spec)
        extras.setdefault(canonicalize_name(req.name), set()).update(req.extras)
    rows = plan["files"]
    if extras.keys() - {p["name"] for p in rows} - set(plan.get("base", {})):
        raise ValueError("缺少指定的主包。")
    lines = []
    for item in rows:
        name = item["name"]
        opts = extras.get(name) if not install else None
        if opts:
            name += "[" + ",".join(sorted(opts)) + "]"
        lines.append(f"{name}=={item['version']} --hash=sha256:{item['sha256']}")
    # Regenerate a strict lock file from inspected local filenames and digests.
    # Never pass an untrusted requirements file from a transfer disk to pip.
    with tempfile.TemporaryDirectory(prefix="pyshelf-lock-") as tmp:
        lock = Path(tmp) / "locked.txt"
        lock.write_text("\n".join(lines) + "\n", encoding="utf-8")
        args = [
            "install",
            "--no-index",
            "--no-cache-dir",
            "--only-binary=:all:",
            "--find-links",
            folder.resolve().as_uri(),
            "--require-hashes",
            "-r",
            str(lock),
        ]
        if install:
            args += ["--no-deps"]
        elif plan.get("base"):
            args += ["--dry-run", "--no-deps", "--ignore-installed"]
        else:
            args += ["--ignore-installed", "--dry-run"]
        run_pip(exe, args, log, stop, True)


def marker_target(t, full):
    return dict(
        python_version=t["python_version"],
        python_full_version=full,
        platform_machine=t["platform_machine"],
        sys_platform=t["sys_platform"],
        platform_system="Windows",
        os_name="nt",
        implementation_name="cpython",
        platform_python_implementation="CPython",
        implementation_version=full,
    )


def target_flags(t, full):
    if t["implementation_name"] != "cpython" or t["sys_platform"] != "win32":
        raise ValueError("跨环境下载仅支持 Windows CPython。")
    platform = (
        "win32"
        if t["bits"] == 32
        else ("win_arm64" if t["platform_machine"].lower() == "arm64" else "win_amd64")
    )
    return [
        "--platform",
        platform,
        "--implementation",
        "cp",
        "--python-version",
        full,
        "--abi",
        "cp" + t["python_version"].replace(".", ""),
    ]


def resolve_delta(report, specs, installed, markers):
    """Traverse root requirements. Keep compatible installed transitive dependencies."""
    candidates = {
        canonicalize_name(x["metadata"]["name"], validate=True): x["metadata"]
        for x in report["install"]
    }
    todo = [Requirement(s) for s in specs]
    chosen, base, seen = {}, {}, set()
    while todo:
        req = todo.pop()
        key = canonicalize_name(req.name, validate=True)
        if req.url:
            raise ValueError("增量下载不接受 URL 依赖。")
        if (
            key not in chosen
            and key in installed
            and not req.extras
            and req.specifier.contains(installed[key], prereleases=True)
        ):
            base[key] = installed[key]
            continue
        meta = candidates[key]
        chosen[key] = str(Version(meta["version"]))
        base.pop(key, None)
        for extra in {""} | req.extras:
            if (key, extra) in seen:
                continue
            seen.add((key, extra))
            for raw in meta.get("requires_dist", []):
                dep = Requirement(raw)
                if not dep.marker or dep.marker.evaluate(environment=dict(markers, extra=extra)):
                    todo.append(dep)
    return chosen, base


def validate_delta(folder, plan, data):
    base = plan.get("base", {})
    available = {n: p["version"] for n, p in data["packages"].items()}
    for name, version in base.items():
        if name not in available or Version(available[name]) != Version(version):
            raise ValueError(f"增量包需要目标上已有 {name}=={version}，请重新导出快照。")
    available.update({p["name"]: p["version"] for p in plan["files"]})
    metadata = {}
    for row in plan["files"]:
        with ZipFile(folder / row["file"]) as z:
            entry = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
            metadata[row["name"]] = BytesParser().parsebytes(z.read(entry), headersonly=True)
    queue = [Requirement(s) for s in plan["requests"]] + [Requirement(k) for k in metadata]
    seen = set()
    while queue:
        req = queue.pop()
        key = canonicalize_name(req.name)
        if key not in available or not req.specifier.contains(available[key], prereleases=True):
            raise ValueError(f"内网环境无法满足 {req}，请下载完整离线包。")
        if key not in metadata:
            if key not in base:
                raise ValueError(f"未记录的外部依赖 {key}，请重新下载。")
            continue
        for extra in req.extras | {""}:
            if (key, extra) in seen:
                continue
            seen.add((key, extra))
            for raw in metadata[key].get_all("Requires-Dist", []):
                dep = Requirement(str(raw))
                if not dep.marker or dep.marker.evaluate(
                    environment=dict(data["env"], extra=extra)
                ):
                    queue.append(dep)


def download(
    exe, data, parent, text, log, stop, destination_env=None, wheelhouse=None, online=True
):
    specs = requirements(text)
    opts = data.get("options", {})
    destination = Path(parent).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    env = destination_env["target"] if destination_env else target(data)
    cross = bool(destination_env)
    full = destination_env["python"] if cross else data["env"]["python_full_version"]
    flags = target_flags(env, full) if cross else []
    markers = marker_target(env, full) if cross else None
    base = {}
    prefix = (
        "PyShelf-"
        + canonicalize_name(Requirement(specs[0]).name)[:28]
        + "-py"
        + env["python_version"]
        + "-"
    )
    folder = Path(
        tempfile.mkdtemp(prefix=prefix + datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=destination)
    )
    log("下载位置：" + str(folder))
    with tempfile.TemporaryDirectory(prefix="pyshelf-request-") as tmp:
        f = Path(tmp) / "packages.txt"
        f.write_text("\n".join(specs) + "\n", encoding="utf-8")
        if cross and destination_env.get("packages"):
            log("正在解析目标环境，跳过已满足要求的包…")
            report = Path(tmp) / "resolve.json"
            run_pip(
                exe,
                [
                    "install",
                    "--ignore-installed",
                    "--dry-run",
                    "--report",
                    str(report),
                    "--only-binary=:all:",
                    *flags,
                    "-r",
                    str(f),
                ],
                log,
                stop,
                False,
                data.get("index", ""),
                markers,
            )
            chosen, base = resolve_delta(
                json.loads(report.read_text(encoding="utf-8")),
                specs,
                destination_env["packages"],
                markers,
            )
            if not chosen:
                raise ValueError("目标快照已满足全部要求，无需下载。")
            f.write_text("".join(f"{k}=={v}\n" for k, v in chosen.items()), encoding="utf-8")
            flags += ["--no-deps"]
            log(f"将下载 {len(chosen)} 个包，复用目标环境已有的 {len(base)} 个包。")
        if wheelhouse:
            flags += ["--find-links", wheelhouse.resolve().as_uri()]
        if not online:
            flags += ["--no-index", "--no-cache-dir"]
        log("通过当前 pip 源下载 wheel 和关联依赖…" if online else "仅使用本地仓库，不访问网络…")
        run_pip(
            exe,
            [
                "download",
                "--only-binary=:all:",
                "--dest",
                str(folder),
                *flags,
                "--timeout",
                str(opts.get("timeout", 30)),
                "--retries",
                str(opts.get("retries", 2)),
                "-r",
                str(f),
            ],
            log,
            stop,
            not online,
            data.get("index", ""),
            markers,
        )
    log("正在计算 SHA-256，并验证离线依赖是否齐全…")
    plan = dict(
        format=1, target=env, requests=specs, files=wheels(folder, stop, opts.get("hashers", 4))
    )
    if cross:
        plan.update(format=2, base=base, python=full)
        check = dict(
            env=dict(data["env"], **markers), packages={k: dict(version=v) for k, v in base.items()}
        )
        validate_delta(folder, plan, check)
    else:
        local_pip(exe, folder, plan, log, stop)
    if stop():
        raise InterruptedError
    (folder / MANIFEST).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(folder), plan


def inspect_bundle(exe, data, directory, log, stop):
    folder = Path(directory).resolve()
    manifest = folder / MANIFEST
    if not manifest.is_file():
        raise ValueError("请选择含 PyShelf.json 的子文件夹，请勿只复制单个 wheel。")
    if manifest.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("清单文件过大。")
    plan = json.loads(manifest.read_text(encoding="utf-8"))
    if plan.get("format") not in (1, 2):
        raise ValueError("不支持的离线清单版本。")
    if plan["target"] != target(data):
        raise ValueError(
            "环境不匹配。离线包为 "
            + describe(plan["target"])
            + "，当前为 "
            + describe(target(data))
            + "。"
        )
    plan["requests"] = requirements("\n".join(plan["requests"]))
    log("正在核对文件清单和 SHA-256…")
    rows = wheels(folder, stop, data.get("options", {}).get("hashers", 4))
    if rows != plan["files"]:
        raise ValueError("文件与清单不一致，可能有缺失、损坏或多余的 wheel。请重新复制完整目录。")
    plan["files"] = rows
    if plan["format"] == 2 or plan.get("base"):
        validate_delta(folder, plan, data)
    log("正在禁用索引和缓存，校验目标环境与安装文件…")
    local_pip(exe, folder, plan, log, stop)
    return str(folder), plan
