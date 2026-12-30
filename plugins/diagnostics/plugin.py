from pyshelf.plugin.builtin import BuiltinPlugin
from pyshelf.ui.pages.dashboard import Diagnostics


class Extension(BuiltinPlugin):
    def create_page(self):
        return Diagnostics(self.host)
