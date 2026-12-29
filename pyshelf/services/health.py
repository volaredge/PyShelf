"""Read-only project audit and conservative, project-scoped repair suggestions."""

from collections import defaultdict, deque
from pathlib import Path
from subprocess import TimeoutExpired

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

from pyshelf.services import offline, projects, system, workbench


def contradictory(specs):
    """Detect incompatible pins, empty intervals and excluded singleton ranges."""
    lower, upper = [], []
    for s in specs:
        op, v = s.operator, s.version
        if op == "===":
            return True
        if op == "==" and not v.endswith(".*"):
            if not specs.contains(Version(v), prereleases=True):
                return True
        if op in (">", ">=", "~="):
            lower.append((Version(v), op == ">"))
        if op in ("<", "<="):
            upper.append((Version(v), op == "<="))
        if op == "~=" or (op == "==" and v.endswith(".*")):
            version = Version(v.removesuffix(".*"))
            parts = list(version.release)
            if op == "~=":
                parts.pop()
            else:
                lower.append((version, False))
            parts[-1] += 1
            upper.append((Version(str(version.epoch) + "!" + ".".join(map(str, parts))), False))
    if lower and upper:
        lo, strict = max(lower)
        hi, inclusive = min(upper)
        return lo > hi or (
            lo == hi and (strict or not inclusive or not specs.contains(lo, prereleases=True))
        )
    return False


def assess(text, data, locks):
    packages = data["packages"]
    needed = defaultdict(list)
    queue = deque()
    visited = set()
    notes = []
    blocked = set()
    skipped = 0

    def add(raw, source, extra=""):
        nonlocal skipped
        try:
            req = Requirement(raw)
            if req.marker and not req.marker.evaluate(environment=dict(data["env"], extra=extra)):
                skipped += 1
                return
            key = canonicalize_name(req.name)
            if req.url:
                blocked.add(key)
                notes.append(f"{source} · {key} 使用直接地址，请核对来源")
                return
        except (ValueError, KeyError, LookupError):
            notes.append(source + " · 无法解析声明，请手动检查")
            return
        needed[key].append((req, source))
        installed = packages.get(key)
        if not installed:
            return
        try:
            if not req.specifier.contains(Version(installed["version"]), prereleases=True):
                return
        except ValueError:
            return
        for requested in sorted(req.extras or {""}):
            if (key, requested) not in visited:
                visited.add((key, requested))
                queue.append((key, requested))

    for n, line in enumerate(text.splitlines(), 1):
        value = line.partition("#")[0].strip()
        if value:
            add(value, f"第 {n} 行")
    while queue:
        key, extra = queue.popleft()
        for raw in packages[key].get("requires", []):
            add(raw, key, extra)
    consumers = defaultdict(list)
    for parent, package in packages.items():
        for child, desc, _ in package.get("deps", []):
            if child in needed:
                consumers[child].append((parent, str(Requirement(desc).specifier)))
    rows = []
    fixes = []
    for key, group in needed.items():
        reqs = [r for r, _ in group]
        sources = sorted({s for _, s in group})
        parts = {str(r.specifier) for r in reqs if r.specifier}
        if locks.get(key):
            parts.add(locks[key])
            sources.append("版本锁")
        spec = SpecifierSet(",".join(sorted(parts)))
        extras = sorted({e for r in reqs for e in r.extras})
        name = reqs[0].name + ("[" + ",".join(extras) + "]" if extras else "")
        item = packages.get(key)
        version = item["version"] if item else ""
        try:
            if key in blocked or contradictory(spec):
                status = "需确认"
            elif not item:
                status = "缺失"
            elif not spec.contains(Version(version), prereleases=True):
                status = "版本不符"
            else:
                status = "满足"
        except ValueError:
            status = "需确认"
        candidate = ""
        if status in ("缺失", "版本不符"):
            if (item and item.get("source")) or key == "pip":
                status = "需确认"
            else:
                # Include constraints from installed consumers; never add unrelated packages.
                rules = set(parts)
                for parent, rule in consumers[key]:
                    if rule and rule not in rules:
                        rules.add(rule)
                        sources.append(parent)
                spec = SpecifierSet(",".join(sorted(rules)))
                if contradictory(spec):
                    status = "需确认"
                else:
                    candidate = name + str(spec)
                    fixes.append(candidate)
        if status == "需确认" and key not in blocked:
            reason = (
                "请手动处理来源或 pip"
                if (item and item.get("source")) or key == "pip"
                else "版本约束冲突或无法比较"
            )
            notes.append(f"{name}{spec} · {reason}（{'、'.join(dict.fromkeys(sources))}）")
        rows.append(
            dict(
                name=name,
                version=version or "—",
                spec=str(spec) or "不限",
                status=status,
                source="、".join(sources),
                repair=candidate,
            )
        )
    priority = {"缺失": 0, "版本不符": 1, "需确认": 2, "满足": 3}
    rows.sort(key=lambda r: (priority[r["status"]], r["name"].lower()))
    return dict(
        rows=rows,
        fixes=sorted(fixes, key=str.lower),
        notes=list(dict.fromkeys(notes)),
        skipped=skipped,
    )


def check(row, data, locks):
    inferred = not row["manifest"]
    notes = []
    if inferred:
        modules, _, errors = projects.analyse(row["root"], data, lambda *_: None, lambda: False)
        text = "\n".join(r["name"] for r in modules if r["name"])
        notes.append("未绑定清单，按静态导入推测包名，使用前请确认。")
        notes.extend("待确认模块 · " + r["module"] for r in modules if not r["name"])
        if errors:
            notes.append(f"有 {len(errors)} 个文件未能分析。")
    else:
        text, _ = workbench.read_manifest(row["manifest"])
    result = assess(text, data, locks)
    toml = Path(row["root"]) / "pyproject.toml"
    if toml.is_file() and toml.stat().st_size <= workbench.LIMIT:
        try:
            import tomllib

            info = tomllib.loads(toml.read_text(encoding="utf-8-sig")).get("project", {})
            rule = info.get("requires-python")
            if rule and not SpecifierSet(rule).contains(
                data["env"]["python_full_version"], prereleases=True
            ):
                notes.append(f"项目要求 Python {rule}，请先切换到兼容的解释器。")
                result["fixes"].clear()
        except (ImportError, OSError, TypeError, ValueError, AttributeError):
            notes.append("未能检查 pyproject.toml 中的 Python 版本要求。")
    if data.get("errors"):
        notes.append(f"解释器扫描有 {len(data['errors'])} 条提示，请查看操作记录。")
    result["notes"] += notes
    pip = data["packages"].get("pip")
    result["pip"] = pip["version"] if pip else "未安装"
    result["python"] = data["env"]["python_full_version"]
    result["inferred"] = inferred
    result["ok"] = False
    if not pip:
        result["pip_log"] = "当前解释器没有 pip，已跳过 pip check。"
    else:
        try:
            result["pip_log"] = system.command(
                row["exe"],
                ["-c", offline.OFFLINE_PIP, "--disable-pip-version-check", "check"],
                timeout=60,
            )
            result["ok"] = True
        except (ValueError, OSError, TimeoutExpired) as exc:
            result["pip_log"] = "pip check 未通过或执行失败\n" + str(exc)
    return result


def repair_text(result):
    if not result["fixes"]:
        return ""
    heading = (
        "# PyShelf · 根据源码推测，请核对包名"
        if result["inferred"]
        else "# PyShelf · 项目缺失或版本不符的依赖"
    )
    return heading + "\n" + "\n".join(result["fixes"]) + "\n"
