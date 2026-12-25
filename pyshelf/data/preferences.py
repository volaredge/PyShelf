"""Local, per-user preferences and environment-scoped locks."""

import json
from pathlib import Path

from pyshelf.services.policy import identity

PRESETS = {
    "数据分析": "numpy\npandas\nmatplotlib\nopenpyxl",
    "自动化办公": "openpyxl\npython-docx\npython-pptx\npywin32",
    "桌面开发": "PySide6\nqtawesome\npyinstaller",
    "Web 开发": "fastapi\nuvicorn\nsqlalchemy",
    "网络请求": "requests\nbeautifulsoup4\nlxml\nhttpx",
    "图像处理": "Pillow\nopencv-python\nnumpy",
    "测试工具": "pytest\npytest-cov\nruff",
}
DEFAULTS = {
    "workers": 2,
    "queries": 4,
    "hashers": 4,
    "timeout": 15,
    "retries": 1,
    "restore": True,
    "compact": False,
    "downloadDir": "",
    "repository": "",
    "venvParent": "",
}


class Preferences:
    def __init__(self, settings, store):
        self.settings = settings
        self.db = store.db
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS preferences(category TEXT, name TEXT, value TEXT, PRIMARY KEY(category,name))"
        )
        self.values = {
            key: settings.value(key, value, type=type(value)) for key, value in DEFAULTS.items()
        }
        self.templates = self.read("templates", "all", PRESETS.copy())
        self.sources = self.read("sources", "all", {})

    def read(self, category, key, default=None):
        row = self.db.execute(
            "SELECT value FROM preferences WHERE category=? AND name=?", (category, key)
        ).fetchone()
        return json.loads(row[0]) if row else default

    def save(self, category, key, value):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO preferences VALUES(?,?,?)",
                (category, key, json.dumps(value, ensure_ascii=False)),
            )

    def locks(self, exe):
        return self.read("locks", identity(exe), {}) if exe else {}

    def catalog(self, folder):
        return self.read("wheels", identity(Path(folder)), {})

    def options(self):
        return {k: self.values[k] for k in ("queries", "hashers", "timeout", "retries")}
