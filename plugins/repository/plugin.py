from pyshelf.plugin.builtin import BuiltinPlugin
from pyshelf.ui.pages.repository import Repository


class Extension(BuiltinPlugin):
    def create_page(self):
        return Repository(self.host)
