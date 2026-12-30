"""Version information, offline About dialog and plugin compatibility."""

from unittest.mock import patch

from pyshelf import RELEASE, SERIES, __author__, __version__, software_info
from pyshelf.app import make_app
from pyshelf.plugin.manifest import supports_release
from pyshelf.ui.dialogs.about import AboutDialog


def run():
    app = make_app()
    year, major, minor = RELEASE
    assert 1000 <= year <= 9999 and __version__ == f"{year}.{major}.{minor}"
    assert app.applicationVersion() == __version__ and app.applicationName() == "PyShelf"
    assert supports_release(f">={SERIES},<{major + 1}")
    assert supports_release(f"=={__version__}")
    assert supports_release(f">={year}.{major}.0,<{major + 1}")
    assert not supports_release(f"<{SERIES}")
    assert not supports_release(f">={year + 1}.0.0")
    assert not supports_release(f"!={__version__}")
    assert not supports_release(f">={major + 1}")
    info = software_info()
    assert info["version"] == __version__ and info["author"] == __author__
    dialog = AboutDialog()
    with patch("pyshelf.ui.dialogs.about.QApplication") as qt:
        dialog.copy_button.click()
        copied = qt.clipboard.return_value.setText.call_args.args[0]
        assert all(value in copied for value in info.values())
    dialog.close()
    print("Release metadata, copy action and plugin version ranges passed.")


if __name__ == "__main__":
    run()
