"""Public plugin API v1. Only trusted Python code can run in process."""

from PySide6.QtWidgets import QWidget

from pyshelf.services import core
from pyshelf.services.system import cache, display, measure
from pyshelf.ui.style import BLUE, GREEN, INK, MUTED, ORANGE, box, label, tile
from pyshelf.ui.widgets import Page, action, card, put, run_page, table

__all__ = [
    "Plugin",
    "PluginContext",
    "PluginPage",
    "BLUE",
    "GREEN",
    "INK",
    "MUTED",
    "ORANGE",
    "box",
    "label",
    "tile",
    "action",
    "card",
    "put",
    "table",
    "display",
]


class Plugin:
    def on_load(self, context):
        self.context = context

    def on_enable(self):
        pass

    def create_page(self) -> QWidget:
        raise NotImplementedError

    def on_disable(self):
        pass

    def on_unload(self):
        pass


class PluginPage(Page):
    """A Page bound to a scoped context, not to the main window."""

    def run(self, fn, done, title, log=True):
        self.host.run(self, fn, done, title, log)


class PluginContext:
    def __init__(self, manager, spec):
        self._manager = manager
        self._app = manager.host
        self.spec = spec
        self._buttons = []
        self._listeners = []
        self._services = {}
        self.active = True

    def _require(self, permission=None):
        if not self.active:
            raise RuntimeError("插件已停用")
        if permission and permission not in self.spec.permissions:
            raise PermissionError("未声明权限 " + permission)

    @property
    def offline(self):
        return core.offline_only

    @property
    def interpreter(self):
        self._require("environment.read")
        return self._app.env.currentData()

    @property
    def packages(self):
        self._require("environment.read")
        return self._app.packages

    @property
    def current(self):
        self._require("environment.read")
        return self._app.current

    @current.setter
    def current(self, key):
        if key in self.packages:
            self._app.current = key

    @property
    def scan_id(self):
        self._require("environment.read")
        return self._manager.scan_id

    @property
    def ready(self):
        return bool(self._app.data) and not self._app.job and not self._app.background

    def enabled(self, key):
        return self._app.enabled(key)

    def bind_feature(self, button, *keys):
        self._buttons.append((button, keys))
        self._app.bind_feature(button, *keys)

    def navigate(self, key, **params):
        self._require()
        return self._app.open_feature(key, **params)

    def show_package(self, key):
        if key in self.packages and self.navigate("library"):
            self._app.go(key)

    def history(self, term="", exe=""):
        self._require("history.read")
        return self._app.store.history(term, exe)

    def show_logs(self):
        self._require("logs.view")
        self._app.show_logs()

    def tell(self, message):
        self._require()
        self._app.tell(str(message))

    def read(self, key, default=None):
        self._require()
        return self._app.prefs.read("plugin." + self.spec.id, key, default)

    def save(self, key, value):
        self._require()
        self._app.prefs.save("plugin." + self.spec.id, key, value)

    def subscribe(self, event, callback):
        self._require()
        self._listeners.append((event, callback))

    def provide(self, name, service):
        self._require()
        if name in self._services:
            raise ValueError("服务名重复")
        self._services[name] = service

    def service(self, plugin_id, name):
        self._require()
        if plugin_id not in self.spec.dependencies:
            raise ValueError("请先声明插件依赖")
        return self._manager.loaded[plugin_id][1]._services[name]

    def measure(self, exe):
        self._require("cache.manage")
        return measure(exe)

    def cache(self, exe, op):
        self._require("cache.manage")
        if op not in ("purge", "dir"):
            raise ValueError("不支持的操作")
        return cache(exe, op)

    def run(self, page, fn, done, title, log=True):
        self._require("task.submit")
        if self._manager.loaded.get(self.spec.id, (None, None))[1] is not self:
            raise RuntimeError("请在插件已启用后提交任务")

        def complete(result):
            if self.active:
                self._manager.call(self.spec.id, done, result)

        run_page(page, self._app, fn, complete, title, log)

    def _release(self):
        self.active = False
        for link in self._buttons:
            if link in self._app.feature_links:
                self._app.feature_links.remove(link)
        self._buttons.clear()
        self._listeners.clear()
        self._services.clear()
