from pyshelf.plugin.builtin import BuiltinPlugin


class Extension(BuiltinPlugin):
    def activate(self, target_doc=None, specs="", folder=""):
        return self.host.run_transfer(True, target_doc, specs, folder)
