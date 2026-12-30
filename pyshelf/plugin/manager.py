"""Per-window registry. Discovery reads bytes, first navigation builds a page."""

import sys
import time
from pathlib import Path
from types import ModuleType

from packaging.specifiers import SpecifierSet
from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtWidgets import QWidget

from pyshelf.plugin.manifest import BUILTINS, MAX_ARCHIVE, bounded_file, read_manifest
from pyshelf.sdk import Plugin, PluginContext
from pyshelf.services import core
from pyshelf.services.system import linked
from pyshelf.ui.features import FEATURES, Feature
from pyshelf.ui.style import icon


class PluginManager:
    def __init__(self, host, folder, safe=False, bundled=None):
        self.host = host
        self.folder = Path(folder)
        self.bundled = Path(bundled or Path(__file__).resolve().parents[2] / "plugins")
        self.safe = safe
        self.loaded = {}
        self.instances = {}
        # Keep drafts and queue callbacks alive across a rescan of plugin files.
        self.retained = {}
        self.slots = {}
        self.scan_id = 0
        self.failures = {}
        self.errors = []
        self.specs = {}
        self.loading = set()
        try:
            trust = host.prefs.read("plugins", "trust", {})
            disabled = host.prefs.read("plugins", "disabled", [])
            if not isinstance(trust, dict) or not isinstance(disabled, list):
                raise ValueError
            self.trust = trust
            opted_in = host.prefs.read("plugins", "enabled_builtins", [])
            if not isinstance(opted_in, list):
                raise ValueError
            self.disabled = set(disabled) | (set(BUILTINS) - set(opted_in))
        except (TypeError, ValueError):
            self.trust = {}
            self.disabled = set()
            self.safe = True
        self.discover()

    def discover(self):
        self.errors = []
        self.specs = {}
        self.failures = {}
        sources = [(self.bundled / name, pid) for pid, (name, _) in BUILTINS.items()]
        if not self.safe:
            try:
                if linked(self.folder):
                    raise ValueError("扩展目录不能是链接")
                if self.folder.is_dir():
                    for path in sorted(self.folder.iterdir()):
                        if path.name.startswith("."):
                            continue
                        if path.suffix.lower() == ".pysplugin" or (
                            path.is_dir() and not linked(path) and (path / "plugin.json").is_file()
                        ):
                            sources.append((path, None))
            except (OSError, ValueError) as exc:
                self.errors.append((self.folder, str(exc)))
        duplicates = set()
        for path, pid in sources:
            try:
                spec = read_manifest(path, pid)
                icon(spec.icon)
                if spec.id in self.specs or spec.id in duplicates:
                    duplicates.add(spec.id)
                    self.specs.pop(spec.id, None)
                    raise ValueError("重复插件 ID，已阻止所有同名扩展 " + spec.id)
                self.specs[spec.id] = spec
            except Exception as exc:
                self.errors.append((path, str(exc)))
        self.by_key = {s.key: s for s in self.specs.values()}
        self.reindex()

    def reindex(self):
        rows = [f for f in FEATURES if f.group == "基础功能"]
        for s in self.specs.values():
            if s.builtin:
                index = BUILTINS[s.id][1]
            else:
                index = self.slots.setdefault(s.id, 15 + len(self.slots))
            rows.append(Feature(s.key, s.name, s.icon, s.group, index, s.description))
        rows.extend(f for f in FEATURES if f.group != "基础功能")
        h = self.host
        h.catalog = tuple(rows)
        h.by_key = {f.key: f for f in rows}
        h.pages = {f.page: f for f in rows if f.page is not None}

    def trusted(self, s):
        return s.builtin or self.trust.get(s.id) == s.digest

    def status(self, s, trail=()):
        if self.safe:
            return "安全模式", "安全模式下不加载插件"
        if s.id in trail or len(trail) >= 32:
            return "依赖异常", "插件依赖成环或层级过深"
        reason = s.compatibility()
        if reason:
            return "不兼容", reason
        if not self.trusted(s):
            return "待确认", "本地扩展尚未确认，或文件内容已变化"
        if s.id in self.disabled:
            return "已停用", f"请在「插件管理」启用「{s.name}」"
        if not self.host.features.get(s.key, {}).get("enabled", True):
            return "功能停用", "请先在「功能控制」启用对应功能"
        if "network" in s.permissions and core.offline_only:
            return "离线暂停", "完全离线模式禁止声明网络访问的插件"
        if s.id in self.failures:
            return "加载失败", self.failures[s.id]
        for pid, rule in s.dependencies.items():
            dep = self.specs.get(pid)
            if not dep or not SpecifierSet(rule).contains(dep.version, prereleases=True):
                return "依赖缺失", "需要 " + pid + rule
            state, detail = self.status(dep, trail + (s.id,))
            if detail:
                return "依赖异常", f"{pid} · {state} · {detail}"
        return ("运行中" if s.id in self.loaded else "已启用"), ""

    def visible(self, s):
        return self.status(s)[0] in ("已启用", "运行中", "功能停用")

    def available(self, s):
        return not self.status(s)[1]

    def resolve(self, key):
        return self.specs[key].key if key in self.specs else key

    def _save_policy(self, disabled, trust):
        prefs = self.host.prefs
        prefs.save("plugins", "enabled_builtins", sorted(set(BUILTINS) - disabled))
        prefs.save("plugins", "disabled", sorted(disabled))
        self.disabled = disabled
        prefs.save("plugins", "trust", trust)
        self.trust = trust

    def check_idle(self):
        h = self.host
        if self.safe:
            raise ValueError("安全模式下只允许查看插件")
        if h.job or h.background or self.loading:
            raise ValueError("请先等待当前任务结束")
        if h.preferences.menu.apply.isEnabled():
            raise ValueError("请先保存或撤销「功能控制」中的修改")

    def enable_builtins(self):
        """Enable installed official extensions only, preserving menu preferences."""
        self.check_idle()
        specs = [
            s
            for s in self.specs.values()
            if s.builtin and not s.compatibility() and s.id in self.disabled
        ]
        self._save_policy(self.disabled - {s.id for s in specs}, self.trust)
        self.host.apply_features()
        for s in specs:
            self.emit("plugin.enabled", s.id)

    def toggle(self, s, enabled):
        self.check_idle()
        if not enabled and s.key == "tasks" and self.host.tasks.paused:
            raise ValueError("请先在任务中心继续队列，再停用任务中心")
        if enabled:
            if s.compatibility():
                raise ValueError(s.compatibility())
            if read_manifest(s.path, s.id if s.builtin else None).digest != s.digest:
                raise ValueError("文件已变化，请重新扫描并确认")
            trust = self.trust.copy()
            if not s.builtin:
                trust[s.id] = s.digest
            self._save_policy(self.disabled - {s.id}, trust)
            self.failures.pop(s.id, None)
        else:
            self._save_policy(self.disabled | {s.id}, self.trust)
        self.host.apply_features()
        self.emit("plugin.enabled" if enabled else "plugin.disabled", s.id)
        if enabled and self.available(s):
            self.host.tell("已启用插件 · " + s.name + "，首次打开时加载")
        elif not enabled:
            self.host.tell("已停用插件 · " + s.name)

    def install(self, path, confirm):
        self.check_idle()
        blob = bounded_file(Path(path), MAX_ARCHIVE)
        s = read_manifest(path, archive=blob)
        icon(s.icon)
        if s.compatibility():
            raise ValueError(s.compatibility())
        if s.id in self.specs:
            raise ValueError("此 ID 已存在，请先移除原扩展。")
        if linked(self.folder):
            raise ValueError("插件目录不能是链接")
        target = self.folder / (s.id + ".pysplugin")
        if target.exists() or linked(target):
            raise ValueError("目标文件已存在")
        if not confirm(s):
            return None
        self.folder.mkdir(parents=True, exist_ok=True)
        writer = QSaveFile(str(target))
        if (
            not writer.open(QIODevice.WriteOnly)
            or writer.write(blob) != len(blob)
            or not writer.commit()
        ):
            raise OSError(writer.errorString())
        self._save_policy(self.disabled - {s.id}, self.trust | {s.id: s.digest})
        self.rescan()
        return s.id

    def remove(self, s):
        self.check_idle()
        if s.builtin or linked(s.path) or s.path.parent != self.folder:
            raise ValueError("只允许移除用户扩展")
        self._save_policy(
            self.disabled | {s.id}, {k: v for k, v in self.trust.items() if k != s.id}
        )
        target = self.folder / f".removed-{time.time_ns()}-{s.path.name}"
        s.path.rename(target)
        self.rescan()
        return target

    def rescan(self):
        self.check_idle()
        self.host.navigate(10)
        self.shutdown()
        self.discover()
        self.host.rebuild_plugins()

    def _load(self, s):
        if s.id in self.loaded:
            return self.loaded[s.id]
        if s.id in self.loading or not self.available(s):
            raise RuntimeError("插件不可用或重复加载 " + s.name)
        if not s.builtin and read_manifest(s.path).digest != s.digest:
            raise ValueError("插件文件发生变化，请重新扫描并确认")
        self.loading.add(s.id)
        ctx = PluginContext(self, s)
        name = f"_pyshelf_{id(self)}_{s.digest}"
        plugin = None
        try:
            for pid in s.dependencies:
                self._load(self.specs[pid])
            module = ModuleType(name)
            module.__file__ = str(s.path) + "/plugin.py"
            sys.modules[name] = module
            # Execute the exact approved snapshot. No extraction, sys.path changes or bytecode cache.
            exec(compile(s.source, module.__file__, "exec", dont_inherit=True), module.__dict__)
            if not issubclass(module.Extension, Plugin):
                raise TypeError("Extension 必须继承 pyshelf.sdk.Plugin")
            plugin = module.Extension()
            plugin.on_load(ctx)
            plugin.on_enable()
            self.loaded[s.id] = (plugin, ctx, name)
            return self.loaded[s.id]
        except (Exception, SystemExit) as exc:
            self.failures[s.id] = f"{type(exc).__name__} · {exc}"
            self._release(plugin, ctx, name)
            raise
        finally:
            self.loading.discard(s.id)

    def activate(self, key, **params):
        """Open a bundled dialog or settings tab through its registered entry point."""
        if not self.host.permit(key):
            return False
        s = self.by_key[key]

        def invoke():
            plugin, _, _ = self._load(s)
            return plugin.activate(**params)

        return self.call(s.id, invoke)

    def _replace(self, s, page, retain=False):
        stack = self.host.stack
        i = self.host.by_key[s.key].page
        old = stack.widget(i)
        stack.removeWidget(old)
        stack.insertWidget(i, page)
        if retain:
            old.hide()
            old.setParent(None)
            self.retained[s.key] = old
        else:
            old.deleteLater()

    def page(self, s):
        if s.id not in self.instances:
            plugin, _, _ = self._load(s)
            page = self.retained.pop(s.key, None)
            if page is None:
                page = plugin.create_page()
            if not isinstance(page, QWidget) or page.parent() is not None:
                raise TypeError("create_page 需要返回独立 QWidget")
            self._replace(s, page)
            self.instances[s.id] = page
        return self.instances[s.id]

    def call(self, pid, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs) is not False
        except (Exception, SystemExit) as exc:
            self.failures[pid] = f"{type(exc).__name__} · {exc}"
            self.host.tell("插件异常 · " + pid + " · " + self.failures[pid][:160])
            if not self.host.background:
                self.host.apply_features()
            return False

    def emit(self, event, value):
        for pid, (_, ctx, _) in list(self.loaded.items()):
            for topic, fn in tuple(ctx._listeners):
                if topic == event and ctx.active and not self.call(pid, fn, value):
                    break

    def _release(self, plugin, ctx, name):
        if plugin is not None:
            for hook in (plugin.on_disable, plugin.on_unload):
                try:
                    hook()
                except (Exception, SystemExit) as exc:
                    self.host.log("插件清理异常 · " + str(exc))
        ctx._release()
        sys.modules.pop(name, None)

    def unload(self, pid):
        s = self.specs[pid]
        if self.instances.pop(pid, None) is not None:
            preserve = s.builtin and s.key in {
                "workbench",
                "projects",
                "templates",
                "editor",
                "repository",
                "tasks",
                "snapshots",
                "diagnostics",
            }
            self._replace(s, QWidget(), retain=preserve)
        self._release(*self.loaded.pop(pid))

    def reconcile(self):
        for pid in reversed(list(self.loaded)):
            if not self.available(self.specs[pid]):
                self.unload(pid)

    def shutdown(self):
        for pid in reversed(list(self.loaded)):
            self.unload(pid)
