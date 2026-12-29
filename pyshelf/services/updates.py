"""Bounded, cancellable, read-only update queries using the selected Python's pip."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from packaging.utils import canonicalize_name
from packaging.version import Version

from pyshelf.services import core


def batches(exe, packages, options=None):
    settings = options or {}
    """Partition by canonical name. Let pip handle compatibility and index settings."""
    base = [exe, *core.arguments("updates")]
    base[base.index("--timeout") + 1] = str(settings.get("timeout", 12))
    base[base.index("--retries") + 1] = str(settings.get("retries", 1))
    count = min(settings.get("queries", 4), len(packages) // 12)
    if count < 2:
        return [base]
    try:
        if Version(packages["pip"]["version"]) < Version("23"):
            return [base]
        names = [canonicalize_name(k, validate=True) for k in packages]
    except (ValueError, KeyError):
        return [base]
    if len(set(names)) != len(names):
        return [base]
    commands = []
    for group in range(count):
        cmd = base + [f"--exclude={k}" for i, k in enumerate(names) if i % count != group]
        if len(subprocess.list2cmdline(cmd)) > 28000:
            return [base]
        commands.append(cmd)
    return commands


def _fetch(cmd, env, stop):
    if stop.is_set():
        raise InterruptedError
    with subprocess.Popen(
        cmd,
        cwd=str(Path(cmd[0]).parent),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        while not stop.is_set():
            try:
                out, err = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            proc.kill()
            proc.communicate()
            raise InterruptedError
        warning = core.sanitize(err.decode("utf-8", "replace").strip())
        if proc.returncode:
            raise RuntimeError(
                warning or out.decode("utf-8", "replace") or f"pip 退出码 {proc.returncode}"
            )
        rows = json.loads(out)
        if not isinstance(rows, list):
            raise ValueError("pip 返回了意外的版本信息。")
        return rows, warning


def query(exe, packages, env, stop, progress, options=None):
    core.require_online()
    commands = batches(exe, packages, options)
    count = len(commands)
    progress(0, count)
    results = [None] * count
    with ThreadPoolExecutor(max_workers=count, thread_name_prefix="pip-list") as pool:
        pending = {pool.submit(_fetch, cmd, env, stop): i for i, cmd in enumerate(commands)}
        try:
            for done, task in enumerate(as_completed(pending), 1):
                results[pending[task]] = task.result()
                if stop.is_set():
                    raise InterruptedError
                progress(done, count)
        except Exception:
            stop.set()
            raise
    rows = [row for batch, _ in results for row in batch]
    warnings = dict.fromkeys(err for _, err in results if err)
    return json.dumps(rows), "\n".join(warnings)
