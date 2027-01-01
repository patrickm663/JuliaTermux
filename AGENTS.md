# AGENTS.md

Instructions for coding agents working in `JuliaTermux` (`patrickm663/JuliaTermux`).

## Purpose and two-repo boundary

- **`JuliaTermux` (this repo)** is the Termux (`aarch64` Android) source of truth for Julia installer/launcher defaults, `LuxLib` Android compatibility tooling, benchmarks, verification scripts, and the canonical patches applied outward to `~/.agents`.
- **`~/.agents` (`patrickm663/agent-skills`)** is the cross-platform agent harness shared between the Termux phone and the Arch Linux laptop. Any patch under `patches/agent-skills/` must stay gated behind environment variables or Termux detection so Arch Linux defaults remain unchanged.

## External path contracts (do not move or delete)

These paths are referenced by GitHub Actions CI or `~/.agents/skills/sciml-termux-workbench/SKILL.md`:

- `luxlib/apply_luxlib.py`, `luxlib/test_luxlib.py`
- `luxlib/check_upstream.jl`, `luxlib/check_cpu.jl`
- `patches/LuxLib-1.16.0/`, `.github/workflows/upstream-watch.yml`
- `scripts/doctor.py`

Keep all `LuxLib` tooling, tests, workflow, and `~/.julia/dev/LuxLib*` intact.

## Editing and runtime rules

- **No `proot`:** Target native Termux glibc (`$PREFIX/glibc/lib`) and packages (`pkg`).
- **Keep launchers in sync:** Any change to `launcher/defaults.sh` or `launcher/update-julia.sh` must keep `launcher/update-julia.sh` and `~/update-julia.sh` byte-identical (`diff -u ~/update-julia.sh launcher/update-julia.sh`) and stay cleanly reversible via `launcher/configure.py undo` / `launcher/configure.py apply`.
- **Canonical `~/.agents` patches:** Maintain `patches/agent-skills/01-*.patch` through `05-*.patch` as clean, disjoint cumulative diffs against `~/.agents` baseline `81ef0e9`. Never edit symlink targets in agent config folders directly; edit `~/.agents`, regenerate diffs here, and confirm `scripts/apply_agent_skills.py verify` passes byte-for-byte.
- **Cold-start strategy:** Prefer native Julia 1.13 `PrecompileTools.jl` package images (see `benchmarks/native/`) over `PackageCompiler.jl`.
- **Wake locks and logs:** Hold a PID-refcounted `termux-wake-lock` (`$TMPDIR/termux-wake-lock.pids`) around Julia runs so Android does not throttle JIT compilation. Redirect verbose Julia/`Pkg` output to `logs/` (gitignored; preserve `logs/julia.original` and `logs/update-julia.sh.original`).
- **Hygiene and commits:** Remove stray `__pycache__`/`.pyc` files before committing (`python3 -B`). Follow `clean-commits` (`Type(scope): subject`, body lines at most 72 characters).

## Verification checklist

Run from the repository root after edits:

```sh
bash scripts/apply_all.sh --verify
python3 -B scripts/doctor.py --probe-julia
diff -u ~/update-julia.sh launcher/update-julia.sh
python3 -B ~/.agents/skills/clean-commits/scripts/check_commit_msg.py --range origin/main..HEAD
```

If you touch `benchmarks/native/` or `scripts/jwarm`, also verify:

```sh
termux-wake-lock && trap 'termux-wake-unlock' EXIT
~/.local/bin/julia --startup-file=no --project=benchmarks/native -e 'using ReTestItems; runtests("benchmarks/native")'
./scripts/jwarm --project benchmarks start && python3 -B scripts/check_worker.py && ./scripts/jwarm --project benchmarks stop
```

## Key paths

| Task | Files |
|---|---|
| Host launcher & installer | `launcher/` (`update-julia.sh`, `defaults.sh`, `configure.py`, `check.sh`, `verify.sh`) |
| `~/.agents` patches & applier | `patches/agent-skills/`, `scripts/apply_agent_skills.py`, `scripts/test_agent_skills_patches.py` |
| Health check & one-shot setup | `scripts/doctor.py`, `scripts/apply_all.sh` |
| Offline-first project scaffolder | `scripts/new_project.py`, `scripts/test_new_project.py` |
| Android CPU & `LuxLib` workaround | `luxlib/` (`cpu.jl`, `apply_luxlib.py`, `test_luxlib.py`, `check_upstream.jl`, `check_cpu.jl`) |
| Optional Zig glibc `uv_cpu_info` shim | `shim/` (`uv_cpu_info.zig`, `build.sh`, `test_shim.py`) |
| Optional Zig toolkit & `--trim=safe` CLI | `zig/` (`zig-glibc-cc`/`c++`, `juliac-termux`, `daemon_probe.zig`, `mem_probe.zig`, `trim_demo.jl`, `trim_lib_demo.jl`, `build_trim_demo.sh`, `test_zig_tools.py`); `FastCSV.jl` moved to `patrickm663/FastCSV.jl` |
| Benchmarks & saved CSVs | `benchmarks/`, `results/` |
| Optional shell-only warm worker | `scripts/jwarm`, `scripts/worker.jl`, `scripts/check_worker.py`, `benchmarks/.jwarm.jl` |
