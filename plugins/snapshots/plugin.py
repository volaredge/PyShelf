from pyshelf.plugin.builtin import BuiltinPlugin
from pyshelf.ui.pages.snapshots import Snapshots


class Extension(BuiltinPlugin):
    def create_page(self):
        return Snapshots(self.host)
