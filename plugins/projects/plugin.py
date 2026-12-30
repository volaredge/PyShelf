from pyshelf.plugin.builtin import BuiltinPlugin
from pyshelf.ui.pages.projects import Projects


class Extension(BuiltinPlugin):
    def create_page(self):
        return Projects(self.host)
