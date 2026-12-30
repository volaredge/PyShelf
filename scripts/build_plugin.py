"""Pack a plugin without importing it. Only manifest and Python entry are included."""

import argparse
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def build(folder, output):
    from pyshelf.plugin.manifest import read_manifest

    s = read_manifest(folder)
    if s.compatibility():
        raise ValueError(s.compatibility())
    compile(s.source, "plugin.py", "exec")
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{s.id}-{s.version}.pysplugin"
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        z.write(folder / "plugin.json", "plugin.json")
        z.writestr("plugin.py", s.source)
    if read_manifest(path).digest != s.digest:
        raise ValueError("插件文件已变化，请重新打包")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "plugins")
    args = parser.parse_args()
    print(build(args.folder, args.output))
