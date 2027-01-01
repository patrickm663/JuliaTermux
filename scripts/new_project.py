#!/data/data/com.termux/files/usr/bin/env python3
"""Scaffold an offline-first Julia 1.13 project with PrecompileTools and ReTestItems."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import uuid
from pathlib import Path

sys.dont_write_bytecode = True

KNOWN_UUIDS = {
    "PrecompileTools": "aea7be01-6a6a-4083-8856-8a6e6704d82a",
    "ReTestItems": "817f1d60-ba6b-4fd5-9520-3cf149f6a823",
    "OrdinaryDiffEqTsit5": "b1df2697-797e-41e3-8120-5422d3b24e4a",
    "OrdinaryDiffEqRosenbrock": "43230ef6-5e99-4138-9a35-10029758d910",
    "SciMLBase": "0bca4576-84f4-4d90-8ffe-ffa030f20462",
    "ForwardDiff": "f6369f11-7733-5829-9624-2563aa707210",
    "ComponentArrays": "b0b7db55-cfe3-40fc-9ded-d10e2dbeff66",
    "Lux": "b2108857-7c20-44ae-9111-449ecde12c47",
    "LuxLib": "82251201-b29d-42c6-8e01-566dec8acb11",
    "DifferentiationInterface": "a0c0ee7d-e4b9-4e03-894e-1c5f64a51d63",
    "LinearAlgebra": "37e2e46d-f89d-539d-b4ee-838fcccc9c8e",
    "Random": "9a3f8284-a2c9-5f02-9a11-845980a1fd5c",
    "Statistics": "10745b16-79ce-11e8-11f9-7d13ad32a3b2",
}


def _module_name(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", " ", raw).title().replace(" ", "")
    if not cleaned or cleaned[0].isdigit():
        raise ValueError(f"Cannot derive a valid Julia module name from {raw!r}")
    return cleaned


def _parse_manifest_deps(manifest_path: Path) -> set[str]:
    try:
        data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return set()
    deps = data.get("deps", {})
    return set(deps.keys()) if isinstance(deps, dict) else set()


def find_matching_manifest(search_root: Path, required_deps: set[str]) -> Path | None:
    """Find the smallest local Manifest.toml (depth <= 2) containing all required deps."""
    if not search_root.is_dir():
        return None
    candidates = sorted(
        list(search_root.glob("*/Manifest.toml"))
        + list(search_root.glob("*/*/Manifest.toml"))
    )
    best: tuple[int, Path] | None = None
    for path in candidates:
        available = _parse_manifest_deps(path)
        if required_deps.issubset(available):
            size = path.stat().st_size
            if best is None or size < best[0]:
                best = (size, path)
    return best[1] if best is not None else None


def find_latest_luxlib() -> Path | None:
    dev_dir = Path.home() / ".julia" / "dev"
    if not dev_dir.is_dir():
        return None
    copies = sorted(p for p in dev_dir.glob("LuxLib*") if p.is_dir() and (p / "Project.toml").is_file())
    return copies[-1] if copies else None


def _wake_lock_acquire() -> Path | None:
    if not (shutil.which("termux-wake-lock") and shutil.which("termux-wake-unlock")):
        return None
    directory = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()) / "termux-wake-lock.pids"
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / str(os.getpid())
    marker.touch()
    subprocess.run(["termux-wake-lock"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return marker


def _wake_lock_release(marker: Path | None) -> None:
    if marker is None:
        return
    marker.unlink(missing_ok=True)
    live = False
    for entry in list(marker.parent.iterdir()):
        if entry.name.isdecimal():
            if Path("/proc", entry.name).exists():
                live = True
            else:
                entry.unlink(missing_ok=True)
    if not live:
        subprocess.run(["termux-wake-unlock"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def scaffold(
    target_dir: Path,
    *,
    name: str | None = None,
    deps: list[str] | None = None,
    use_luxlib: bool = False,
    from_manifest: Path | None = None,
    search_root: Path = Path.home() / "research",
    resolve: bool = True,
) -> Path:
    target = target_dir.expanduser().resolve()
    project_toml = target / "Project.toml"
    if project_toml.exists():
        raise FileExistsError(f"Refusing to overwrite existing {project_toml}")

    pkg_name = name or _module_name(target.name)
    requested = ["PrecompileTools", *(d.strip() for d in (deps or []) if d.strip())]
    seen: list[str] = []
    for dep in requested:
        if dep not in seen:
            seen.append(dep)
    if use_luxlib and "LuxLib" not in seen:
        seen.append("LuxLib")

    unknown = [d for d in seen if d not in KNOWN_UUIDS]
    if unknown and not resolve:
        raise ValueError(
            f"Unknown UUID(s) for --no-resolve: {', '.join(unknown)}. "
            "Drop --no-resolve or add them via quiet_pkg.jl."
        )

    matched_manifest: Path | None = None
    if from_manifest is not None:
        matched_manifest = from_manifest.expanduser().resolve()
        if not matched_manifest.is_file():
            raise FileNotFoundError(f"Manifest not found: {matched_manifest}")
    else:
        matched_manifest = find_matching_manifest(search_root.expanduser(), set(seen))

    (target / "src").mkdir(parents=True, exist_ok=True)
    (target / "test").mkdir(parents=True, exist_ok=True)

    dep_lines = [
        f'{d} = "{KNOWN_UUIDS[d]}"'
        for d in sorted(seen)
        if d in KNOWN_UUIDS
    ]
    pkg_uuid = str(uuid.uuid4())
    project_text = (
        f'name = "{pkg_name}"\n'
        f'uuid = "{pkg_uuid}"\n'
        'version = "0.1.0"\n\n'
        "[deps]\n"
        + "\n".join(dep_lines)
        + "\n\n[compat]\n"
        'julia = "1.13"\n'
        'PrecompileTools = "1"\n'
    )
    project_toml.write_text(project_text, encoding="utf-8")

    (target / "src" / f"{pkg_name}.jl").write_text(
        f"module {pkg_name}\n\n"
        "using PrecompileTools: @compile_workload\n\n"
        "hello(x::Real) = x + 1\n\n"
        "@compile_workload begin\n"
        "    hello(1.0)\n"
        "end\n\n"
        "end # module\n",
        encoding="utf-8",
    )
    (target / "test" / "runtests.jl").write_text(
        "using ReTestItems\nruntests(@__DIR__)\n",
        encoding="utf-8",
    )
    (target / "test" / "smoke_test.jl").write_text(
        f'@testitem "{pkg_name} smoke" begin\n'
        f"    @test {pkg_name}.hello(1.0) == 2.0\n"
        "end\n",
        encoding="utf-8",
    )
    gitignore = target / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text("logs/\n.scratch/\n*.log\n", encoding="utf-8")

    if matched_manifest is not None:
        shutil.copy2(matched_manifest, target / "Manifest.toml")
        print(f"Reused local manifest: {matched_manifest}")
    else:
        print("No matching local Manifest.toml found; will resolve separately.")

    if not resolve:
        print(f"Scaffolded {pkg_name} at {target}")
        print(
            "Next: julia --compile=min --startup-file=no "
            f'--project="{target}" -e \'using Pkg; Pkg.offline(true); Pkg.resolve()\''
        )
        return target

    julia_bin = Path.home() / ".local" / "bin" / "julia"
    if not julia_bin.is_file():
        raise FileNotFoundError(f"Julia wrapper not found at {julia_bin}")

    logs_dir = target / "logs"
    logs_dir.mkdir(exist_ok=True)
    log_path = logs_dir / "bootstrap.log"
    dev_step = ""
    if use_luxlib:
        luxlib_dir = find_latest_luxlib()
        if luxlib_dir is None:
            raise FileNotFoundError("No ~/.julia/dev/LuxLib* copy found. Run luxlib/apply_luxlib.py first.")
        dev_step = f'Pkg.develop(path="{luxlib_dir}"; io); '

    add_step = ""
    if unknown:
        pkgs = ", ".join(f'"{u}"' for u in unknown)
        add_step = f"Pkg.add([{pkgs}]; io); "

    julia_code = (
        f'using Pkg; open("{log_path}", "w") do io; '
        "Pkg.offline(true); "
        f"{dev_step}{add_step}"
        "Pkg.resolve(; io); Pkg.precompile(; io); "
        "end"
    )
    marker = _wake_lock_acquire()
    try:
        res = subprocess.run(
            [str(julia_bin), "--startup-file=no", f"--project={target}", "-e", julia_code],
            capture_output=True, text=True, check=False,
        )
    finally:
        _wake_lock_release(marker)
    if res.returncode != 0:
        raise RuntimeError(
            f"Offline bootstrap failed (see {log_path}):\n{res.stderr.strip()[-400:]}"
        )
    print(f"Scaffolded and bootstrapped {pkg_name} at {target} (log: {log_path})")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target_dir", type=Path, help="new project directory")
    parser.add_argument("--name", default=None, help="Julia module name")
    parser.add_argument("--deps", default="", help="comma-separated package names")
    parser.add_argument("--luxlib", action="store_true", help="develop local ~/.julia/dev/LuxLib*")
    parser.add_argument("--from-manifest", type=Path, default=None, help="copy specific Manifest.toml")
    parser.add_argument("--search-root", type=Path, default=Path.home() / "research")
    parser.add_argument("--no-resolve", action="store_true", help="write files without invoking Julia")
    args = parser.parse_args()

    deps = [p.strip() for p in args.deps.split(",") if p.strip()]
    scaffold(
        args.target_dir,
        name=args.name,
        deps=deps,
        use_luxlib=args.luxlib,
        from_manifest=args.from_manifest,
        search_root=args.search_root,
        resolve=not args.no_resolve,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
