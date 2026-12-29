"""Portable, pinned wheel bundles. No third-party package code is imported here."""

import hashlib
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

from pyshelf.services.core import clean_env, require_online, sanitize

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


def _metadata(archive, filename, name, version):
    """Nested .dist-info directories belong to vendored components."""
    entries = [
        e
        for e in archive.infolist()
        if e.filename.count("/") == 1 and e.filename.endswith(".dist-info/METADATA")
    ]
    if len(entries) != 1 or entries[0].file_size > 16 * 1024 * 1024:
        raise ValueError("wheel 元数据无效，应有且仅有一份有效的根目录 METADATA：" + filename)
    entry = entries[0]
    package, _, release = entry.filename.removesuffix(".dist-info/METADATA").rpartition("-")
    meta = BytesParser().parsebytes(archive.read(entry), headersonly=True)
    if (
        not release
        or canonicalize_name(package) != name
        or Version(release) != version
        or len(meta.get_all("Name", [])) != 1
        or len(meta.get_all("Version", [])) != 1
        or canonicalize_name(meta["Name"], validate=True) != name
        or Version(meta["Version"]) != version
    ):
        raise ValueError("文件名与版本信息不一致：" + filename)
    for spec in meta.get_all("Requires-Dist", []):
        if Requirement(str(spec)).url:
            raise ValueError(f"{name} 声明了 URL 依赖，无法保证完全离线安装。")
    return meta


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
        _metadata(z, path.name, name, version)
    return dict(
        file=path.name,
        name=name,
        version=str(version),
        size=path.stat().st_size,
        sha256=digest.hexdigest(),
    )


def wheels(folder, stop, workers=4, log=None, *, verify_payload=False):
    paths = sorted(folder.glob("*.whl"))
    if not paths:
        raise ValueError("未找到 .whl 文件，请选择直接包含 wheel 文件的目录。")
    errors = {}
    jobs = []
    total = 0
    for path in paths:
        if stop():
            raise InterruptedError
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError("请使用本地常规文件")
            name, version, _, _ = parse_wheel_filename(path.name)
            total += path.stat().st_size
            jobs.append((path, name, version))
        except (OSError, ValueError) as exc:
            errors[path.name] = str(exc)

    def check(job):
        try:
            row = _wheel(*job, stop)
            if verify_payload:
                # Rebuilt manifests have no previous digest. Check ZIP payload CRCs too.
                with ZipFile(job[0]) as archive:
                    for entry in archive.infolist():
                        if stop():
                            raise InterruptedError
                        if not entry.is_dir():
                            with archive.open(entry) as stream:
                                while stream.read(1024 * 1024):
                                    if stop():
                                        raise InterruptedError
            return row, None
        except InterruptedError:
            raise
        except Exception as exc:
            return None, str(exc) or type(exc).__name__

    rows = []
    seen = {}

    def collect(results):
        for job, (row, problem) in zip(jobs, results):
            if stop():
                raise InterruptedError
            filename = job[0].name
            if problem:
                errors[filename] = problem
            elif row["name"] in seen:
                errors[filename] = "与 " + seen[row["name"]] + " 重复，每个包只保留一个版本和平台"
            else:
                rows.append(row)
                seen[row["name"]] = filename

    if len(jobs) < 2 or total < 4 * 1024 * 1024:
        collect(map(check, jobs))
    else:
        with ThreadPoolExecutor(max_workers=max(1, min(8, workers))) as pool:
            collect(pool.map(check, jobs))
    summary = f"共 {len(paths)} 个 wheel · 校验通过 {len(rows)} 个 · 失败 {len(errors)} 个"
    if log:
        log(summary)
    if errors:
        details = [f"{key} · {errors[key]}" for key in sorted(errors)]
        if log:
            for line in details:
                log(line)
        raise ValueError(
            summary
            + "\n"
            + "\n".join(details[:5])
            + ("\n其余错误见校验日志。" if len(details) > 5 else "")
        )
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
    if not offline:
        require_online()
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


def validate_delta(folder, plan, data, stop=lambda: False):
    """Use only bundled wheels and the exact base recorded by an incremental download."""
    base = plan.get("base", {})
    for name, version in base.items():
        installed = data["packages"].get(name)
        if not installed or Version(installed["version"]) != Version(version):
            raise ValueError(f"增量包需要目标上已有 {name}=={version}，请重新导出快照。")
    available = dict(base)
    available.update({p["name"]: p["version"] for p in plan["files"]})
    metadata = {}
    for row in plan["files"]:
        if stop():
            raise InterruptedError
        with ZipFile(folder / row["file"]) as z:
            metadata[row["name"]] = _metadata(z, row["file"], row["name"], Version(row["version"]))
    queue = [Requirement(s) for s in plan["requests"]] + [Requirement(k) for k in metadata]
    seen = set()
    missing, conflicts = set(), set()
    while queue:
        if stop():
            raise InterruptedError
        req = queue.pop()
        key = canonicalize_name(req.name)
        if key not in available:
            missing.add(key)
            continue
        if not req.specifier.contains(available[key], prereleases=True):
            conflicts.add(f"{req}（已有 {available[key]}）")
        if key not in metadata:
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

    if missing or conflicts:
        issues = []
        if missing:
            issues.append(f"缺少 {len(missing)} 个依赖：" + "、".join(sorted(missing)))
        if conflicts:
            issues.append("版本不符：" + "、".join(sorted(conflicts)))
        raise ValueError("。".join(issues) + "。请补齐匹配的 wheel 后再校验。")


def _publish(folder, plan, stop):
    """Publish a complete manifest without replacing an existing trust baseline."""
    manifest = folder / MANIFEST
    content = json.dumps(plan, ensure_ascii=False, indent=2).encode("utf-8")
    if len(content) > 8 * 1024 * 1024:
        raise ValueError("清单文件过大，请分批制作离线包。")
    with tempfile.TemporaryDirectory(dir=folder, prefix=".pyshelf-") as tmp:
        candidate = Path(tmp) / MANIFEST
        candidate.write_bytes(content)
        if stop():
            raise InterruptedError
        if os.name == "nt":
            candidate.rename(manifest)
        else:
            os.link(candidate, manifest)


def rebuild_bundle(exe, data, directory, text, log, stop):
    """Recover a trusted full wheel set for the selected interpreter, offline only."""
    folder = Path(directory).resolve()
    if not folder.is_dir():
        raise ValueError("请选择已有的 wheel 目录。")
    if (folder / MANIFEST).exists():
        raise ValueError("已有 PyShelf.json，请直接校验并预览。原清单不会被覆盖。")
    specs = requirements(text) if text is not None else None
    log("正在计算现有文件的 SHA-256 并读取主包元数据…")
    rows = wheels(folder, stop, data.get("options", {}).get("hashers", 4), log, verify_payload=True)
    if specs is None:
        specs = [f"{r['name']}=={r['version']}" for r in rows]
    plan = dict(format=1, target=target(data), requests=specs, files=rows)
    log("正在离线校验依赖完整性和当前解释器兼容性…")
    validate_delta(folder, plan, data, stop)
    local_pip(exe, folder, plan, log, stop)
    _publish(folder, plan, stop)
    log("成功补建 PyShelf.json，未安装任何包。")
    return str(folder), plan


def download(
    exe, data, parent, text, log, stop, destination_env=None, wheelhouse=None, online=True
):
    if online:
        require_online()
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
    count = sum(1 for _ in folder.glob("*.whl"))
    log(f"已下载 {count} 个 wheel，正在计算 SHA-256 并验证依赖…")
    plan = dict(
        format=1,
        target=env,
        requests=specs,
        files=wheels(folder, stop, opts.get("hashers", 4), log),
    )
    if cross:
        plan.update(format=2, base=base, python=full)
        check = dict(
            env=dict(data["env"], **markers), packages={k: dict(version=v) for k, v in base.items()}
        )
    else:
        check = data
    validate_delta(folder, plan, check, stop)
    if not cross:
        local_pip(exe, folder, plan, log, stop)
    _publish(folder, plan, stop)
    return str(folder), plan


def inspect_bundle(exe, data, directory, log, stop):
    folder = Path(directory).resolve()
    manifest = folder / MANIFEST
    if not manifest.is_file():
        raise ValueError(
            "缺少 PyShelf.json。请选择完整离线包，或对可信的完整 wheel 目录使用「补建清单」。"
        )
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
    rows = wheels(folder, stop, data.get("options", {}).get("hashers", 4), log)
    if rows != plan["files"]:
        expected = {r["file"]: r for r in plan["files"]}
        actual = {r["file"]: r for r in rows}
        for label, keys in [
            ("缺失", expected.keys() - actual.keys()),
            ("多余", actual.keys() - expected.keys()),
            ("内容变化", {k for k in actual.keys() & expected.keys() if actual[k] != expected[k]}),
        ]:
            if keys:
                log(f"{label} {len(keys)} 个：" + "、".join(sorted(keys)))
        raise ValueError("文件与清单不一致，请核对日志并重新复制完整目录。")
    plan["files"] = rows
    validate_delta(folder, plan, data, stop)
    log("正在禁用索引和缓存，校验目标环境与安装文件…")
    local_pip(exe, folder, plan, log, stop)
    return str(folder), plan
