from pyshelf.plugin.builtin import BuiltinPlugin
from pyshelf.ui.pages.workbench import Workbench


class Extension(BuiltinPlugin):
    def create_page(self):
        return Workbench(self.host)
