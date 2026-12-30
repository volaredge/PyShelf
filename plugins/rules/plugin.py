from pyshelf.plugin.builtin import BuiltinPlugin


class Extension(BuiltinPlugin):
    def activate(self):
        if self.host.shown("rules") and self.host.navigate(10):
            settings = self.host.preferences
            settings.tabs.setCurrentWidget(settings.rules)
            return True
        return False
