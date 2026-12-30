"""Release metadata shared by the desktop app, plugins and Windows build."""

APP_NAME = "PyShelf"
RELEASE = (2026, 5, 2)  # Release year, major and minor. Never depend on the runtime clock.
__version__ = ".".join(map(str, RELEASE))
SERIES = ".".join(map(str, RELEASE[1:]))
__author__ = "chengzhi"
DESCRIPTION = "Python 依赖与虚拟环境管理工具"
LICENSE = "MIT"
COPYRIGHT = "Copyright © 2026 volaredge"
PROJECT_URL = "https://github.com/volaredge/PyShelf"


def software_info():
    """Public release information only. Do not include user settings or system paths."""
    return {
        "name": APP_NAME,
        "version": __version__,
        "author": __author__,
        "description": DESCRIPTION,
        "license": LICENSE,
        "copyright": COPYRIGHT,
        "homepage": PROJECT_URL,
    }
