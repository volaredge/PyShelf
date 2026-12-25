"""Local wheel fixtures for tests. No external index required."""

import subprocess
import zipfile

from pyshelf.services import core


def wheel(base, version):
    filename = f"pyshelf_demo-{version}-py3-none-any.whl"
    info = f"pyshelf_demo-{version}.dist-info/"
    files = {
        "pyshelf_demo.py": f'VERSION = "{version}"\n',
        info + "METADATA": f"Metadata-Version: 2.1\nName: pyshelf-demo\nVersion: {version}\n\n",
        info
        + "WHEEL": "Wheel-Version: 1.0\nGenerator: local\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    files[info + "RECORD"] = "".join(f"{p},,\n" for p in [*files, info + "RECORD"])
    with zipfile.ZipFile(base / filename, "w") as z:
        for key, val in files.items():
            z.writestr(key, val)


def make_parent(folder):
    name = "pyshelf_parent-1.0"
    rel = name + ".dist-info/"
    files = {
        "pyshelf_parent.py": "import pyshelf_demo\n",
        rel
        + "METADATA": "Metadata-Version: 2.1\nName: pyshelf-parent\nVersion: 1.0\nRequires-Dist: pyshelf-demo>=1.0\n\n",
        rel
        + "WHEEL": "Wheel-Version: 1.0\nGenerator: local\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    files[rel + "RECORD"] = "".join(f"{p},,\n" for p in [*files, rel + "RECORD"])
    with zipfile.ZipFile(folder / (name + "-py3-none-any.whl"), "w") as z:
        for key, val in files.items():
            z.writestr(key, val)


def scan(exe):
    return core.parse_scan(
        subprocess.check_output([exe] + core.arguments("scan"), encoding="utf-8")
    )
