from pyshelf.plugin.builtin import BuiltinPlugin


class Extension(BuiltinPlugin):
    def create_page(self):
        return self.host.tasks
