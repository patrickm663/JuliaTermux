# JuliaTermux

Termux (`aarch64` Android, Julia 1.13.6) source of truth for agentic Julia and SciML workflows. This repository holds the host launcher defaults, `LuxLib` Android compatibility tooling, canonical patches applied outward to `~/.agents` (`patrickm663/agent-skills`), cold-start and affinity benchmarks, and verification scripts.

Cross-platform agent harness code stays in `~/.agents` (`patrickm663/agent-skills`), shared with the Arch Linux laptop. All Termux-specific patches applied to `~/.agents` are gated behind environment variables or Termux detection so desktop behaviour remains neutral.

## Quick start

```sh
bash scripts/apply_all.sh --verify
python3 -B scripts/doctor.py --probe-julia --check-depot
```

`scripts/apply_all.sh` applies the host launcher defaults and `~/.agents` patches, runs `scripts/doctor.py`, and (with `--verify`) runs `verify.sh`, the byte-for-byte patch round-trip verifier, `test_luxlib`, and `scripts/test_agent_skills_patches.py`.

## Host launcher and installer

- [update-julia.sh](update-julia.sh) installs or updates official Julia `aarch64-linux-gnu` builds on Termux (glibc + `patchelf`). Run `./update-julia.sh --check` or `./update-julia.sh --keep-old`. [configure.py](configure.py) keeps the defaults block synced across both `~/update-julia.sh` and `~/.local/bin/julia`.
- [defaults.sh](defaults.sh) sets conservative Termux defaults while preserving explicit command-line or environment overrides:
  - `JULIA_NUM_THREADS=2`
  - `JULIA_NUM_PRECOMPILE_TASKS=1`
  - `OPENBLAS_NUM_THREADS=1`
  - `JULIA_IMAGE_THREADS=1`
  - `MALLOC_ARENA_MAX=2` (caps glibc `ptmalloc2` arena fragmentation)
  - `--gcthreads=2,0` (matches the 2 Julia threads instead of auto-sizing to 4)
  - `--heap-size-hint=1500M` (soft GC target; warm MCP sessions tighten this to `1200M`)
- Run `bash verify.sh` (which calls [check.sh](check.sh)) to verify defaults, overrides, `configure.py undo`/`apply` round-trips, and `cpu_report()`. Original pre-patch launcher backups remain in `logs/julia.original` and `logs/update-julia.sh.original`.

## Agent harness patches (`~/.agents`)

Canonical diffs targeting `patrickm663/agent-skills` live under `patches/agent-skills/`:

- [01-julia-mcp-termux-resilience.patch](patches/agent-skills/01-julia-mcp-termux-resilience.patch) — adds env-configurable defaults to `julia_mcp_server.py` (Termux: shared per-config warm daemon across conversations and subagents via `JULIA_MCP_SHARED_DAEMON`, 180 s default timeout, LRU cap of 2 sessions, 900 s idle TTL reaper, 120 s idle `GC.gc(true)` + `malloc_trim(0)` shrink, `1200M` heap hint, `-O1` warm sessions, big-core `taskset` pinning for 1–2 thread workers via `JULIA_MCP_BIG_CORES`, `OPENBLAS_NUM_THREADS=1`, `JULIA_IMAGE_THREADS=1`, `MALLOC_ARENA_MAX=2`; Arch Linux: unchanged). Also enables `Base.exit_on_sigint(false)` so execution timeouts send `SIGINT` first to preserve the warm session, reports `VmRSS` and `idle_s` in `julia_list_sessions`, exposes `--daemon-status` / `--daemon-stop`, and flags `SIGKILL` (`returncode=-9`/`137`) as likely Android LMK/OOM kills.
- [02-sciml-termux-workbench-alignment.patch](patches/agent-skills/02-sciml-termux-workbench-alignment.patch) — exports `OPENBLAS_NUM_THREADS=1`, `JULIA_IMAGE_THREADS=1`, and `MALLOC_ARENA_MAX=2` in `scripts/julia-sciml-run.sh`, adds `--big-cores`, `--cpus <mask>`, and `--compile-min` flags, and updates `SKILL.md` to match versioned `LuxLib` copies, GC/depot hygiene, and `PrecompileTools.jl` guidance.
- [03-julia-sciml-quiet-pkg-gc-and-compile-min.patch](patches/agent-skills/03-julia-sciml-quiet-pkg-gc-and-compile-min.patch) — adds `gc` (`Pkg.gc`) to `quiet_pkg.jl`, blocks unredirected `Pkg.gc()` in `guard_bash.py`, and recommends `--compile=min --startup-file=no` for one-shot `Pkg` runs.

Manage and test them from this repository:

```sh
python3 -B scripts/apply_agent_skills.py status
python3 -B scripts/apply_agent_skills.py verify
python3 -B scripts/apply_agent_skills.py apply
python3 -B -m unittest -v scripts/test_agent_skills_patches.py
```

Use `undo` instead of `apply` to reverse the patches cleanly.

## `LuxLib` Android workaround and weekly watch

Upstream `LuxLib` probes `Sys.cpu_info()` at load time, which throws `IOError: uv_cpu_info: permission denied (EACCES)` under Android SELinux. Prepare a standalone patched copy without editing the package cache (Python 3.11+):

```sh
python3 apply_luxlib.py ~/.julia/packages/LuxLib/<slug> --versioned
```

For `1.16.0` this creates `~/.julia/dev/LuxLib-1.16.0` (omit `--versioned` for the legacy `~/.julia/dev/LuxLib` path). It wraps only the known CPU probe in `try ... catch "unknown"`, removes the monorepo sibling `[sources]` entries, and fails safely if the upstream layout changes. Run `python3 -B -m unittest -v test_luxlib` to verify compatibility cases. Historical diffs remain in `patches/LuxLib-1.16.0/`.

[LuxLib upstream watch](.github/workflows/upstream-watch.yml) runs Mondays at 08:17 SAST (06:17 UTC) on Ubuntu to test the latest stable registered release and open or refresh a review issue on failure or skipped CPU edits.

## Cold-start acceleration (`PrecompileTools.jl`)

Instead of `PackageCompiler.jl`, [native/](native/) packages [DecayLab.jl](DecayLab.jl) as `TermuxDecay` with `PrecompileTools.@compile_workload` so Julia 1.13 caches a native `.so` package image (built in 34.2 s). [native/compare.py](native/compare.py) compares `stock` (`-O2`), `-O1`, and `native` under `taskset`, `OPENBLAS_NUM_THREADS=1`, `JULIA_IMAGE_THREADS=1`, and shared PID-refcounted wake locks.

Each run checks the analytic endpoint and `ForwardDiff` gradient for `u′ = -ku`, `u(0) = 1`, fits 256 synthetic rates to `0.7` within `0.001`, and verifies every fitted rate matches the first stock run (`max_abs_diff = 0.0`).

### Launch latency (`native-launch.csv`, 2 threads, `0-7`, 3 runs per mode)

| Mode | Median launch-to-result | vs stock | Median warm batch | Median peak RSS |
|---|---:|---:|---:|---:|
| `stock` (`-O2`) | 14.10 s | — | 186 ms | 505 MiB |
| `O1` (`-O1`) | 10.68 s | −24.3% | 201 ms | 510 MiB |
| `native` (`PrecompileTools.jl`) | 3.58 s | −74.6% (~3.9× faster) | 248 ms | 382 MiB (−123 MiB) |

A cold `ReTestItems` run on [native/test/decay_test.jl](native/test/decay_test.jl) completed in 4.6 s (2.4 s test execution, 2/2 assertions passed) using the native package image.

### CPU affinity sweep (`native-affinity.csv`, `native` mode, 6×2.0 GHz + 2×2.2 GHz CPU)

| Julia threads | `0-7` warm batch | `0-7` peak RSS | `6-7` warm batch | `6-7` peak RSS |
|---:|---:|---:|---:|---:|
| 1 | 376 ms | 379 MiB | 374 ms | 381 MiB |
| 2 | 250 ms | 382 MiB | 177 ms | 382 MiB |
| 4 | 129 ms | 386 MiB | 195 ms | 385 MiB |
| 8 | 110 ms | 390 MiB | 188 ms | 387 MiB |

Two threads is the best default when Android restricts background cpusets to the two 2.2 GHz cores (`6-7`), while 4–8 threads scale up to 3.4× faster when all eight cores (`0-7`) are available. Earlier exploratory datasets remain at [baseline.csv](baseline.csv), [session_latency.csv](session_latency.csv), and [opt-comparison.csv](opt-comparison.csv).

## GC and glibc allocator tuning (`gc-comparison.csv`)

[scripts/gc_compare.py](scripts/gc_compare.py) runs [scripts/gc_bench.jl](scripts/gc_bench.jl) (multi-threaded array churn mixed with `TermuxDecay.DecayLab.check()`, 2 threads, 2 interleaved repeats) across `MALLOC_ARENA_MAX`, `--gcthreads`, and `ccall(:malloc_trim, Cint, (Csize_t,), 0)`:

| Config | Median elapsed | Median GC % | Median peak RSS | RSS after GC → `malloc_trim(0)` | Reclaimed |
|---|---:|---:|---:|---:|---:|
| `baseline` (auto GC, default arenas) | 1.604 s | 20.7% | 551.4 MiB | 390.8 → 358.8 MiB | 32.1 MiB |
| `arena2_auto` (`MALLOC_ARENA_MAX=2`) | 1.478 s | 20.3% | 550.7 MiB | 382.3 → 357.8 MiB | 24.6 MiB |
| `arena2_gc2_0` (`MALLOC_ARENA_MAX=2`, `--gcthreads=2,0`) | **1.453 s** | 19.5% | **546.8 MiB** | 431.3 → 358.2 MiB | **73.1 MiB** |
| `arena2_gc2_1` (`MALLOC_ARENA_MAX=2`, `--gcthreads=2,1`) | 1.576 s | 18.7% | 551.9 MiB | 424.9 → 358.0 MiB | 66.9 MiB |
| `arena2_gc1_0` (`MALLOC_ARENA_MAX=2`, `--gcthreads=1,0`) | 1.658 s | 26.6% | 557.3 MiB | 372.5 → 358.0 MiB | 14.5 MiB |

`MALLOC_ARENA_MAX=2` with `--gcthreads=2,0` was the fastest (−9.4% vs baseline) with the lowest peak RSS, and `malloc_trim(0)` consistently returned freed glibc arena pages back to Android (median 73.1 MiB reclaimed on the winning config, up to 102 MiB).

## Optional shell-only warm worker (`jwarm`)

For agentic sessions, use the persistent `Revise.jl`-backed `julia_mcp_server.py` rather than `jwarm`. When you need a trusted, non-interactive warm worker purely from the shell, [jwarm](jwarm) runs [scripts/worker.jl](scripts/worker.jl) over a private Unix socket under `~/.cache/jwarm-*`, with per-project isolation, automatic idle shutdown (`--idle`, default 600 s), optional `--revise`, manifest staleness detection, shared PID-refcounted Termux wake locks, and an optional [.jwarm.jl](.jwarm.jl) hook:

```sh
./jwarm --project . start
./jwarm --project . status
./jwarm --project . -e 'println(length(DecayLab.check()))'
python3 -B scripts/check_worker.py
./jwarm --project . stop
```

## CPU access, reviews, and archived experiments

- [cpu.jl](cpu.jl) exposes `cpu_report()` handling Android's `UV_EACCES` on `/proc/stat` cleanly without patching `Base` or `libuv`.
- [REVIEW.md](REVIEW.md) and [REVIEW_v2.md](REVIEW_v2.md) record the original review and the agentic-workflow revision.
- [archive/README.md](archive/README.md) documents the retired `PackageCompiler.jl` (`archive/sysimage/`) and REPL (`archive/startup.jl`) experiments.
