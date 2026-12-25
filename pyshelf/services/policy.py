"""Version constraints and read-only inspection of known Windows virtual environments."""

import json
import os
from importlib import metadata
from pathlib import Path

from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

from pyshelf.services import core
from pyshelf.services.environments import config_for, mode


def identity(exe):
    # Keep separate venv launchers distinct even if they link to one base executable.
    return os.path.normcase(os.path.abspath(exe))


def violation(rules, name, version):
    key = canonicalize_name(name)
    rule = rules.get(key)
    if not rule:
        return ""
    if version is None or not SpecifierSet(rule).contains(version, prereleases=True):
        return f"{key}{rule} 已锁定，无法" + ("卸载" if version is None else f"改为 {version}")
    return ""


def constraints(rules):
    return "".join(
        f"{canonicalize_name(k, validate=True)}{SpecifierSet(v)}\n" for k, v in rules.items()
    )


def inspect_shared(data, changes, paths, locks):
    """Compute effective dependencies from the base plus private overrides without executing a venv."""
    notes, blocked = [], []
    if data.get("venv"):
        return notes, blocked
    proposed = {canonicalize_name(c["name"]): c.get("version") for c in changes}
    base = data["packages"]
    proposed = {k: v for k, v in proposed.items() if v != base.get(k, {}).get("version")}
    if not proposed:
        return notes, blocked
    for exe in dict.fromkeys(paths):
        cfg = config_for(exe)
        if not cfg or mode(exe) is not True:
            continue
        try:
            config = dict(
                line.split("=", 1)
                for line in cfg.read_text(encoding="utf-8-sig").splitlines()
                if "=" in line
            )
            home = next(v.strip() for k, v in config.items() if k.strip().lower() == "home")
            if Path(home).resolve() != Path(data["base_prefix"]).resolve():
                continue
            folder = cfg.parent / "Lib" / "site-packages"
            if not folder.is_dir():
                raise ValueError("未找到 site-packages")
            local = {}
            for dist in metadata.distributions(path=[str(folder)]):
                meta = dist.metadata
                key = canonicalize_name(meta["Name"], validate=True)
                local[key] = dict(
                    name=meta["Name"],
                    version=meta["Version"],
                    requires=meta.get_all("Requires-Dist") or [],
                )
            affected = {k: v for k, v in proposed.items() if k not in local}
            if not affected:
                continue
            inherited = {
                k: dict(name=p["name"], version=p["version"], requires=p["requires"])
                for k, p in base.items()
                if k not in local
            }
            visible = core.parse_scan(
                "PYSHELF:"
                + json.dumps(
                    dict(
                        rows=list(local.values()) + list(inherited.values()),
                        env=data["env"],
                        errors=[],
                    )
                )
            )
            risks = core.conflicts(
                visible, [dict(name=k, version=v) for k, v in affected.items() if v is not None]
            )
            for k, v in affected.items():
                if v is None:
                    for user in visible["packages"].get(k, {}).get("used", []):
                        risks.append(f"{user} 将缺少 {k}")
                issue = violation(locks.get(identity(exe), {}), k, v)
                if issue:
                    blocked.append(f"{cfg.parent} · {issue}")
            risks.extend(visible["errors"])
            names = ", ".join(f"{k} → {v or '移除'}" for k, v in affected.items())
            notes.append(
                f"{cfg.parent}  ·  {names}\n"
                + ("\n".join(risks) if risks else "未发现现有包声明的版本冲突")
            )
        except Exception as exc:
            notes.append(f"{cfg.parent} · 无法完整分析，请手动核对。{exc}")
    return notes, blocked
