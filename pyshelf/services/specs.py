"""Line-preserving editing of the named requirements supported by PyShelf."""

import re
from dataclasses import dataclass

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

ANY = "不限"
OPS = ("==", ">=", "<=", "~=", "!=", ">", "<", "===")
NAME = re.compile(r"^([\w.-]+(?:\s*\[[^\]]+\])?)\s*(.*)$", re.ASCII)


@dataclass
class Row:
    name: str
    op: str = ANY
    version: str = ""
    active: bool = True
    note: str = ""
    original: str | None = None

    @property
    def spec(self):
        return self.name + (self.op if self.op != ANY else "") + self.version

    def requirement(self):
        if not self.name or not self.spec.isascii() or "#" in self.spec:
            return None
        try:
            base = Requirement(self.name)
            req = Requirement(self.spec)
            if (
                req.url
                or req.marker
                or base.specifier
                or base.url
                or base.marker
                or base.name != req.name
                or base.extras != req.extras
                or self.op not in (*OPS, ANY)
                or (self.op == ANY) != (not self.version)
            ):
                return None
            return req
        except ValueError:
            return None

    def render(self):
        if self.original is not None:
            return self.original
        return ("" if self.active else "# ") + self.spec + ("  # " + self.note if self.note else "")


def parse(text):
    """Keep comments and blank lines in place. Preserve unsupported lines verbatim."""
    result = []
    for line in text.split("\n"):
        value = line.strip()
        if not value:
            result.append(line)
            continue
        active = not value.startswith("#")
        if not active:
            value = value[1:].strip()
        spec, _, note = value.partition("#")
        spec = spec.strip()
        match = NAME.fullmatch(spec)
        row = Row(spec, active=active, note=note.strip(), original=line)
        if match:
            name, tail = match.groups()
            op = next((o for o in sorted(OPS, key=len, reverse=True) if tail.startswith(o)), None)
            if not tail or op:
                row.name = name.strip()
                if op:
                    row.op = op
                    row.version = tail[len(op) :].strip()
        if not active and not row.requirement():
            result.append(line)
        else:
            result.append(row)
    return result


def dump(lines):
    return "\n".join(x.render() if isinstance(x, Row) else x for x in lines)


def matches(req, version):
    try:
        return req.specifier.contains(Version(version), prereleases=True)
    except InvalidVersion:
        return False


def arrange(lines, mode, packages):
    """Sort within groups. Dedup only identical active requirements."""
    seen = set()
    result = []
    group = []
    for line in lines:
        if not isinstance(line, Row):
            if group:
                result.extend(sorted(group, key=lambda r: r.name.casefold()))
                group = []
            result.append(line)
            continue
        if mode == "sort":
            group.append(line)
            continue
        req = line.requirement()
        if line.active and req:
            if mode == "dedup" and req in seen:
                if line.note:
                    result.append("# " + line.note)
                continue
            seen.add(req)
            version = packages.get(canonicalize_name(req.name), {}).get("version")
            if mode == "unpin":
                line.op, line.version, line.original = ANY, "", None
            elif mode == "pin" and version and matches(req, version):
                line.op, line.version, line.original = "==", version, None
        result.append(line)
    result.extend(sorted(group, key=lambda r: r.name.casefold()))
    return result
