"""Internal adapters for bundled pages that share application state."""

from pyshelf.sdk import Plugin


class BuiltinPlugin(Plugin):
    @property
    def host(self):
        if not self.context.spec.builtin:
            raise PermissionError("仅供内置插件使用")
        return self.context._app
