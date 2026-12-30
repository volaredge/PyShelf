"""Integration fixtures for workflows involving the entire bundled toolset."""

from pyshelf.ui.window import Window


def full_window(*args, **kwargs):
    window = Window(*args, **kwargs)
    window.plugins.enable_builtins()
    return window
