from pyshelf.plugin.builtin import BuiltinPlugin
from pyshelf.ui.pages.editor import Editor


class Extension(BuiltinPlugin):
    def create_page(self):
        return Editor(self.host)
