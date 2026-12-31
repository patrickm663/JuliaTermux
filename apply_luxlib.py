"""Prepare a standalone LuxLib tree for Termux without editing the cache."""
import argparse
from pathlib import Path
import re
import shutil
import tempfile
import tomllib

UUID = "82251201-b29d-42c6-8e01-566dec8acb11"
CALL = re.compile(r"\bSys\s*\.\s*cpu_info\s*\(")
ASSIGN = re.compile(
    r"(?m)^([ \t]*)const[ \t]+CPU_MODEL[ \t]*=[ \t]*"
    r"([^#\r\n]+?)([ \t]*(?:#[^\r\n]*)?)(?=\r?$)"
)
EXPR = "lowercase(string(first(Sys.cpu_info()).model))"
GUARDED = re.compile(
    r'(?m)^[ \t]*const\s+CPU_MODEL\s*=\s*try\s+([^\r\n]+?)\s+'
    r'catch\s+"unknown"\s+end\b'
)


def matches_probe(expr):
    return re.sub(r"[ \t]+", "", expr) == EXPR


def cpu_edit(root):
    if not (root / "src/LuxLib.jl").is_file():
        raise ValueError("Missing src/LuxLib.jl, review the package layout")
    hits = []
    for path in (root / "src").rglob("*.jl"):
        text = path.read_bytes().decode()
        if CALL.search(text):
            hits.append((path, text))
    if not hits:
        return {}, "no direct Sys.cpu_info call found"
    if len(hits) == 1:
        path, text = hits[0]
        if len(CALL.findall(text)) == 1:
            if any(matches_probe(m[1]) for m in GUARDED.finditer(text)):
                return {}, "CPU fallback already present"
            for match in ASSIGN.finditer(text):
                indent, expr, comment = match.groups()
                if not matches_probe(expr):
                    continue
                nl = "\r\n" if "\r\n" in text else "\n"
                guard = (nl + indent).join([
                    "const CPU_MODEL = try", "    " + expr, "catch",
                    '    "unknown"', "end" + comment,
                ])
                new = text[:match.start()] + indent + guard + text[match.end():]
                return {path.relative_to(root): new}, "added CPU fallback"
    files = ", ".join(str(p.relative_to(root)) for p, _ in hits)
    raise ValueError(f"Unrecognised CPU probe in {files}. Review upstream changes")


def project_edit(text, meta):
    sources = meta.get("sources", {})
    remove = {name for name in ("LuxCore", "MLDataDevices")
              if sources.get(name) == {"path": "../" + name}}
    if not remove:
        return {}, "no matching sibling paths"
    lines = text.splitlines(keepends=True)
    section = False
    keep = []
    for line in lines:
        if line.lstrip().startswith("["):
            section = bool(re.fullmatch(r"\s*\[\s*sources\s*\]\s*(?:#.*)?", line))
            if section and len(remove) == len(sources):
                if keep and not keep[-1].strip():
                    keep.pop()
                continue
        if section and any(re.match(rf"\s*{name}\s*=", line) for name in remove):
            continue
        keep.append(line)
    updated = "".join(keep)
    expected = dict(meta)
    remaining = {k: v for k, v in sources.items() if k not in remove}
    if remaining:
        expected["sources"] = remaining
    else:
        del expected["sources"]
    if tomllib.loads(updated) != expected:
        raise ValueError("Unrecognised [sources] layout. Review Project.toml")
    return {Path("Project.toml"): updated}, "removed sibling paths for " + ", ".join(sorted(remove))


def prepare(source, destination=None, versioned=False):
    source = source.resolve()
    raw = (source / "Project.toml").read_bytes().decode()
    meta = tomllib.loads(raw)
    if meta.get("name") != "LuxLib" or meta.get("uuid") != UUID:
        raise ValueError("Expected the registered LuxLib package")
    version = meta.get("version", "")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+[-+\w.]*", version):
        raise ValueError("Missing or invalid LuxLib version")
    dest = destination or Path.home()/".julia/dev"/("LuxLib-" + version if versioned else "LuxLib")
    if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(source):
        raise ValueError(f"Destination must be new and outside the source tree: {dest}")
    edits, cpu = cpu_edit(source)
    project, paths = project_edit(raw, meta)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        tree = Path(tmp)/"LuxLib"
        shutil.copytree(source, tree)
        for relative, content in (edits | project).items():
            target = tree / relative
            target.chmod(target.stat().st_mode | 0o200)
            target.write_bytes(content.encode())
        tree.rename(dest)
    return f"LuxLib {version} at {dest}\n{cpu}\n{paths}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="cached LuxLib package directory")
    parser.add_argument("destination", type=Path, nargs="?")
    parser.add_argument("--versioned", action="store_true", help="use ~/.julia/dev/LuxLib-VERSION")
    args = parser.parse_args()
    if args.versioned and args.destination:
        parser.error("Choose --versioned or an explicit destination")
    try:
        print(prepare(args.source, args.destination, args.versioned))
    except (OSError, ValueError) as error:
        parser.error(str(error))
