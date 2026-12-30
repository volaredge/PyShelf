from pyshelf.plugin.builtin import BuiltinPlugin
from pyshelf.ui.pages.projects import Templates


class Extension(BuiltinPlugin):
    def create_page(self):
        return Templates(self.host)
