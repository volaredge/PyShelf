"""Local records and portable, path-free environment snapshots."""

import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from packaging.utils import canonicalize_name
from packaging.version import Version

from pyshelf.services import core, offline


def stamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def snapshot(data):
    return {
        "schema": "PyShelf.snapshot/1",
        "created": stamp(),
        "target": offline.target(data),
        "python": data["env"]["python_full_version"],
        "shared": bool(data.get("shared")),
        "inherited": [key for key, p in data["packages"].items() if p.get("inherited")],
        "packages": {key: p["version"] for key, p in data["packages"].items()},
        "local": [key for key, p in data["packages"].items() if p["source"]],
    }


def read_snapshot(path):
    f = Path(path)
    if f.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("快照超过 16 MB。")
    raw = json.loads(f.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or raw.get("schema") != "PyShelf.snapshot/1":
        raise ValueError("请选择由「环境快照」导出的 JSON 文件。")
    t = raw["target"]
    if (
        t.get("sys_platform") != "win32"
        or t.get("bits") not in (32, 64)
        or t.get("platform_machine") not in ("AMD64", "ARM64", "x86", "x86_64", "arm64", "i386")
        or t.get("implementation_name") not in ("cpython", "pypy")
        or not re.fullmatch(r"3\.\d{1,2}", t["python_version"])
    ):
        raise ValueError("快照平台或 Python 版本无效。")
    if not re.fullmatch(re.escape(t["python_version"]) + r"\.\d+(?:\w+)?", raw["python"]):
        raise ValueError("快照 Python 版本不一致。")
    raw["packages"] = {
        canonicalize_name(n, validate=True): str(Version(v)) for n, v in raw["packages"].items()
    }
    raw["local"] = [canonicalize_name(n, validate=True) for n in raw.get("local", [])]
    return raw


def changes(want, existing):
    a, b = want["packages"], existing["packages"]
    for key in sorted(set(a) | set(b)):
        if key not in b:
            state = "缺少"
        elif key not in a:
            state = "仅目标有"
        else:
            try:
                state = (
                    "相同"
                    if Version(a[key]) == Version(b[key])
                    else ("升级" if Version(a[key]) > Version(b[key]) else "降级")
                )
            except ValueError:
                state = "相同" if a[key] == b[key] else "版本不同"
        yield key, a.get(key, "—"), b.get(key, "—"), state


class Store:
    def __init__(self, base=None):
        path = Path(base or Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "PyShelf")
        self.error = ""
        self.base = path
        try:
            path.mkdir(exist_ok=True, parents=True)
            self.db = sqlite3.connect(str(path / "library.sqlite"), timeout=2)
            self.setup()
        except Exception as exc:
            self.error = str(exc)
            self.db = sqlite3.connect(":memory:")
            self.setup()

    def setup(self):
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS snapshots(
            id INTEGER PRIMARY KEY, stamp TEXT, title TEXT, exe TEXT, payload TEXT);
            CREATE TABLE IF NOT EXISTS history(
            id INTEGER PRIMARY KEY, stamp TEXT, exe TEXT, action TEXT, status TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS interpreters(exe TEXT PRIMARY KEY);
        """)

    def add(self, doc, title, exe=""):
        with self.db:
            return self.db.execute(
                "INSERT INTO snapshots(stamp,title,exe,payload) VALUES(?,?,?,?)",
                (stamp(), title, exe, json.dumps(doc, ensure_ascii=False)),
            ).lastrowid

    def options(self):
        return self.db.execute(
            "SELECT id,stamp,title,exe FROM snapshots ORDER BY id DESC"
        ).fetchall()

    def get(self, key):
        return json.loads(
            self.db.execute("SELECT payload FROM snapshots WHERE id=?", (key,)).fetchone()[0]
        )

    def record(self, exe, action, status, detail):
        safe = core.sanitize(str(detail))
        safe = re.sub(r"https?://[^\s]+", "[软件源地址]", safe, flags=re.I)
        safe = re.sub(r"(?i)(token|password|secret|api[_-]?key)\s*[=:]\s*\S+", r"\1=***", safe)
        try:
            with self.db:
                self.db.execute(
                    "INSERT INTO history(stamp,exe,action,status,detail) VALUES(?,?,?,?,?)",
                    (stamp(), exe or "", action, status, safe[-8000:]),
                )
        except sqlite3.Error as exc:
            self.error = str(exc)

    def recent(self, limit=4):
        return self.db.execute(
            "SELECT id,stamp,action,status,exe FROM history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    def history(self, term="", exe=""):
        return self.db.execute(
            """SELECT id,stamp,action,status,exe,detail FROM history
             WHERE (instr(lower(action||status||exe||detail),lower(?))>0)
             AND (?='' OR exe=?) ORDER BY id DESC LIMIT 1000""",
            (term, exe, exe),
        ).fetchall()

    def register(self, exe):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO interpreters VALUES(?)", (str(exe),))

    def forget(self, exe):
        with self.db:
            self.db.execute("DELETE FROM interpreters WHERE exe=?", (str(exe),))

    def registered(self):
        return [r[0] for r in self.db.execute("SELECT exe FROM interpreters ORDER BY exe")]
