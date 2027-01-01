# JuliaTermux

Run **official, unmodified Julia** on Android Termux without `proot` — with fast cold starts, mobile-safe memory and GC defaults, Android SELinux workarounds, and optional tooling for coding agents.

## Why this exists

Out of the box, official `aarch64-linux-gnu` Julia binaries run into a few Android-specific snags on Termux:

- **Wrong dynamic linker & preload libraries:** Android uses bionic libc, so Julia needs Termux's glibc loader (`patchelf`) and must unset `LD_PRELOAD`/`LD_LIBRARY_PATH` to avoid crashes.
- **Missing TLS certificates:** `/etc/ssl/certs` does not exist on Termux, breaking `Pkg` and `Downloads.jl` unless `JULIA_SSL_CA_ROOTS_PATH` points to `$PREFIX/etc/tls/cert.pem`.
- **Memory & scheduler pressure:** Letting Julia spawn 8 worker threads, 8 OpenBLAS threads, parallel LLVM precompile workers, and uncapped glibc arenas invites big.LITTLE contention and silent Android Low Memory Killer (LMK) kills.
- **SELinux `/proc/stat` restrictions:** Packages like `LuxLib` call `Sys.cpu_info()` at load time and fail with `IOError: uv_cpu_info: permission denied (EACCES)`.

This repository automates the fixes cleanly while keeping Julia itself completely stock.

## Quick start (clean Termux install)

```sh
# 1. Install Termux glibc and prerequisites (glibc-runner also wires up DNS/hosts)
pkg update && pkg install -y glibc-repo
pkg install -y glibc-runner patchelf curl tar python util-linux git

# 2. Clone this repo and install the latest stable Julia
git clone https://github.com/patrickm663/JuliaTermux.git ~/research/JuliaTermux
cd ~/research/JuliaTermux
./launcher/update-julia.sh

# 3. Add ~/.local/bin to your PATH (save this line in ~/.bashrc or ~/.zshrc)
export PATH="$HOME/.local/bin:$PATH"

# Verify your install and defaults
julia --version
python3 -B scripts/doctor.py --probe-julia
```

`update-julia.sh` verifies the official tarball's SHA-256 checksum, patches ELF binaries for `$PREFIX/glibc/lib`, creates the `~/.local/bin/julia` wrapper with the tuned defaults below, and checks that `Downloads` and `Pkg` work.

- Check for a newer release: `./launcher/update-julia.sh --check`
- Upgrade while keeping older versions: `./launcher/update-julia.sh --keep-old`
- Install a specific release: `./launcher/update-julia.sh --version 1.13.6`

*(Optional)* For iterative editing and fast package tests, install `Revise` and `ReTestItems` in your default Julia environment.

## What gets tuned (and how to override or undo)

[launcher/defaults.sh](launcher/defaults.sh) adds safe, reversible defaults to `~/.local/bin/julia` and `~/update-julia.sh`:

| Setting | Default | Why it helps on Android |
|---|---|---|
| `JULIA_NUM_THREADS` | `2` | Matches the 2 fast big cores on typical 6+2 SoCs without saturating RAM |
| `OPENBLAS_NUM_THREADS` | `1` | Stops OpenBLAS from spawning 8 extra threads alongside Julia workers |
| `JULIA_NUM_PRECOMPILE_TASKS` | `1` | Prevents parallel precompilation workers from triggering OOM kills |
| `JULIA_IMAGE_THREADS` | `2` | Shares LLVM `.so` codegen across the 2 big cores inside one precompile task (~17% faster precompiles, ~7 MiB extra RSS) |
| `MALLOC_ARENA_MAX` | `2` | Caps glibc `ptmalloc2` arena fragmentation and RSS bloat |
| `--gcthreads` | `2,0` | Matches the 2 Julia threads instead of auto-sizing to 4 mark threads |
| `--heap-size-hint` | `1500M` | Soft GC target that keeps typical workloads inside physical RAM |

Override any setting for a single command using environment variables or Julia CLI flags (explicit flags always win):

```sh
JULIA_NUM_THREADS=4 JULIA_HEAP_SIZE_HINT=2G julia my_script.jl
julia --threads=8 --gcthreads=4,0 my_sweep.jl
```

Apply, check, or remove the defaults block without reinstalling Julia:

```sh
python3 -B launcher/configure.py apply   # apply or upgrade defaults
python3 -B launcher/configure.py undo    # remove defaults completely
bash launcher/verify.sh                  # test defaults, overrides, and luxlib/cpu.jl
```

## Fixing `LuxLib` / `Lux.jl` on Android

If `using Lux` or `using LuxLib` fails with `IOError: uv_cpu_info: permission denied (EACCES)`, create a standalone patched copy without touching Julia's package cache:

```sh
python3 luxlib/apply_luxlib.py ~/.julia/packages/LuxLib/<slug> --versioned
```

For `1.16.0` this creates `~/.julia/dev/LuxLib-1.16.0` (omit `--versioned` for `~/.julia/dev/LuxLib`). Then develop that copy in your project before adding `Lux`:

```julia
using Pkg
Pkg.develop(path=expanduser("~/.julia/dev/LuxLib-1.16.0"))
```

The helper wraps only the known `Sys.cpu_info()` probe in `try ... catch "unknown"`, removes monorepo sibling `[sources]` entries, and stops safely if upstream changes shape. Run `python3 -B -m unittest discover -s luxlib -p 'test_*.py' -v` to verify compatibility cases.

[LuxLib upstream watch](.github/workflows/upstream-watch.yml) runs Mondays at 08:17 SAST (06:17 UTC) on Ubuntu to test the latest registered release and open or refresh a review issue if the patch is skipped or fails.

## Measured results (`aarch64` Android, Julia 1.13.6)

### 1. Native `PrecompileTools.jl` cuts cold start nearly 4×

Using `PrecompileTools.@compile_workload` beats `PackageCompiler.jl` on Julia 1.13 Termux — no brittle linker flags, ~34 s build time, and **123 MiB lower peak RSS** ([results/native-launch.csv](results/native-launch.csv), 2 threads, 3 runs per mode, `max_abs_diff = 0.0`):

| Mode | Median launch-to-result | vs stock | Median warm batch | Median peak RSS |
|---|---:|---:|---:|---:|
| `stock` (`-O2`) | 14.10 s | — | 186 ms | 505 MiB |
| `O1` (`-O1`) | 10.68 s | −24.3% | 201 ms | 510 MiB |
| `native` (`PrecompileTools.jl`) | **3.58 s** | **−74.6% (~3.9× faster)** | 248 ms | **382 MiB (−123 MiB)** |

Reproduce with `python3 -B benchmarks/native/compare.py`.

### 2. Pin 1–2 thread jobs to big cores; let 4–8 threads use all cores

On a 6×2.0 GHz + 2×2.2 GHz SoC, pinning 2 threads to the two big cores (`6-7`) cuts warm batch time by **29%**, while 4–8 threads scale up to **3.4× faster** when all 8 cores (`0-7`) are available ([results/native-affinity.csv](results/native-affinity.csv)):

| Julia threads | `0-7` warm batch | `0-7` peak RSS | `6-7` warm batch | `6-7` peak RSS |
|---:|---:|---:|---:|---:|
| 1 | 376 ms | 379 MiB | 374 ms | 381 MiB |
| 2 | 250 ms | 382 MiB | **177 ms** | 382 MiB |
| 4 | 129 ms | 386 MiB | 195 ms | 385 MiB |
| 8 | **110 ms** | 390 MiB | 188 ms | 387 MiB |

### 3. `MALLOC_ARENA_MAX=2` + `--gcthreads=2,0` + `malloc_trim(0)`

Under multi-threaded array churn mixed with ODE + `ForwardDiff` solves, capping glibc arenas and matching GC threads to Julia threads was both fastest and lowest-peak, while `malloc_trim(0)` returned **73.1 MiB** (up to 102 MiB) of freed arena pages back to Android ([results/gc-comparison.csv](results/gc-comparison.csv)):

| Config | Median elapsed | Median GC % | Median peak RSS | RSS after GC → `malloc_trim(0)` | Reclaimed |
|---|---:|---:|---:|---:|---:|
| `baseline` (auto GC, default arenas) | 1.604 s | 20.7% | 551.4 MiB | 390.8 → 358.8 MiB | 32.1 MiB |
| `arena2_auto` (`MALLOC_ARENA_MAX=2`) | 1.478 s | 20.3% | 550.7 MiB | 382.3 → 357.8 MiB | 24.6 MiB |
| **`arena2_gc2_0` (`MALLOC_ARENA_MAX=2`, `--gcthreads=2,0`)** | **1.453 s** | 19.5% | **546.8 MiB** | 431.3 → 358.2 MiB | **73.1 MiB** |
| `arena2_gc2_1` (`MALLOC_ARENA_MAX=2`, `--gcthreads=2,1`) | 1.576 s | 18.7% | 551.9 MiB | 424.9 → 358.0 MiB | 66.9 MiB |
| `arena2_gc1_0` (`MALLOC_ARENA_MAX=2`, `--gcthreads=1,0`) | 1.658 s | 26.6% | 557.3 MiB | 372.5 → 358.0 MiB | 14.5 MiB |

Reproduce with `python3 -B benchmarks/gc_compare.py`. Earlier exploratory runs live in [results/baseline.csv](results/baseline.csv), [results/session_latency.csv](results/session_latency.csv), and [results/opt-comparison.csv](results/opt-comparison.csv).

## Using with coding agents (optional)

If you use [`patrickm663/agent-skills`](https://github.com/patrickm663/agent-skills) (`~/.agents`), this repository serves as the Termux source of truth for its Julia harness patches under `patches/agent-skills/` (all Termux defaults stay neutral on Arch Linux):

- **`01-julia-mcp-termux-resilience.patch`** — shared per-config warm MCP daemon across conversations and subagents (`JULIA_MCP_SHARED_DAEMON=1`, `--daemon-status` / `--daemon-stop`), big-core pinning (`JULIA_MCP_BIG_CORES`), 180 s timeout with `SIGINT` soft recovery, LRU cap of 2 sessions, high-watermark auto-trim (`JULIA_MCP_TRIM_RSS_MIB=900`), 120 s idle `GC.gc(true)` + `malloc_trim(0)`, 900 s idle eviction, `1200M` heap hint, `-O1` warm sessions, `VmRSS` reporting, and `SIGKILL` LMK/OOM diagnostics.
- **`02-sciml-termux-workbench-alignment.patch`** — exports `OPENBLAS_NUM_THREADS=1`, `JULIA_IMAGE_THREADS=2`, and `MALLOC_ARENA_MAX=2` in `julia-sciml-run.sh`, adds `--big-cores`, `--cpus <mask>`, and `--compile-min`, and aligns `SKILL.md` with versioned `LuxLib` and `PrecompileTools.jl`.
- **`03-julia-sciml-quiet-pkg-gc-and-compile-min.patch`** — adds `gc` (`Pkg.gc`) to `quiet_pkg.jl`, blocks unredirected `Pkg.gc()` in `guard_bash.py`, and recommends `--compile=min --startup-file=no` for one-shot `Pkg` runs.
- **`04-julia-sciml-session-context-daemon-status.patch`** — reports warm shared-daemon sessions and RSS in the `SessionStart` hook (`session_context.py`).
- **`05-julia-sciml-rules-shared-daemon.patch`** — documents the Termux shared per-config MCP daemon defaults, LRU cap, idle trim, and high-watermark auto-trim in `julia-sciml/rules/AGENTS.md`.

Apply and verify everything in one command (skips `~/.agents` steps automatically if `~/.agents` is not cloned):

```sh
bash scripts/apply_all.sh --verify
```

See [AGENTS.md](AGENTS.md) if you are an AI agent working in this repository.

## Offline-first project scaffolder

Create a new Julia 1.13 project pre-wired with `PrecompileTools.@compile_workload`, `ReTestItems`, and automatic local `Manifest.toml` reuse from `~/research/`:

```sh
python3 -B scripts/new_project.py ~/research/my-lab --deps OrdinaryDiffEqTsit5,ForwardDiff
python3 -B scripts/new_project.py ~/research/my-ude --deps Lux,ForwardDiff --luxlib
```

Pass `--no-resolve` to write files without running Julia. Use `python3 -B scripts/doctor.py --check-depot` to see depot totals, the top 5 largest directories under `artifacts/` and `compiled/v1.13/`, and the count of reusable local manifests.

For standalone terminal scripting without MCP, [scripts/jwarm](scripts/jwarm) provides an optional shell-only warm worker with idle shutdown, optional `--revise`, and shared wake locks:

```sh
./scripts/jwarm --project benchmarks start
./scripts/jwarm --project benchmarks -e 'println(length(DecayLab.check()))'
python3 -B scripts/check_worker.py
./scripts/jwarm --project benchmarks stop
```

## Troubleshooting

- **`julia: command not found`** — make sure `export PATH="$HOME/.local/bin:$PATH"` is in `~/.bashrc` or `~/.zshrc` and restart your shell.
- **`IOError: uv_cpu_info: permission denied (EACCES)`** — use [luxlib/cpu.jl](luxlib/cpu.jl) for your own code, patch `LuxLib` with `luxlib/apply_luxlib.py --versioned`, or enable the optional Zig glibc shim below (`JULIA_TERMUX_CPUINFO_SHIM=1`).
- **Precompilation gets killed (OOM / `SIGKILL`)** — avoid meta-packages like full `DifferentialEquations.jl` (prefer modular sub-packages such as `OrdinaryDiffEqTsit5`), keep `JULIA_NUM_PRECOMPILE_TASKS=1`, and check available memory with `python3 -B scripts/doctor.py --check-depot`.
- **Want to go back to unmodified defaults?** — run `python3 -B launcher/configure.py undo` (keeps Julia installed).

## Optional Zig glibc `uv_cpu_info` shim

If you have `zig` installed, [shim/](shim/) compiles a tiny `aarch64-linux-gnu` glibc preload library that intercepts only `EACCES` on read-only opens of `/proc/stat` via a `pipe2` fallback (zero-counter CPU lines), letting `libuv` run its own native `/proc/cpuinfo` and `cpufreq` parsing while keeping `cpu_times` at zero. It stays **off by default** (`LD_PRELOAD` remains unset) and works alongside `luxlib/`:

```sh
bash shim/build.sh
JULIA_TERMUX_CPUINFO_SHIM=1 julia -e 'println(Sys.cpu_info()[1])'
python3 -B -m unittest discover -s shim -p 'test_*.py' -v
```

## Optional Zig toolkit (`zig-glibc-cc`, `juliac-termux`, and `daemon_probe`)

Termux's system `clang` targets Android bionic, which conflicts with glibc Julia. [zig/](zig/) wraps `zig cc` / `zig c++` for `aarch64-linux-gnu.2.28` (`cortex_a76`) and ships two reusable utilities:

- **`zig-glibc-cc` / `zig-glibc-c++`** — compile C/C++ shared libraries for `ccall` or embed `libjulia.so.1.13` without bionic ABI clashes.
- **`juliac-termux` (`--exe` / `--lib`)** — reusable CLI around Julia 1.13.6's bundled `juliac-buildscript.jl` and `zig-glibc-cc` (`-Wl,--whole-archive`, `-Wl,--export-dynamic`, `-ljulia -ljulia-internal`, `patchelf`). Verified on Termux via `build_trim_demo.sh` (`--trim=safe` RK4 executable: **2.3 MiB** archive, **1.7 MiB** executable, **`abs_err = 3.05e-16`**, median **115.03 ms**) and `--lib` (`trim_lib_demo.jl` linked from a standalone glibc C driver).
- **`daemon_probe.zig` (`build_daemon_probe.sh`)** — static `aarch64-linux-musl` Unix-socket status and `/proc/meminfo` probe (**107 KiB** binary, zero `patchelf`). Measured median runtime: **3.55 ms** (`3.63 ms` with `--mem --json`) vs **599.79 ms** for `python3 -B julia_mcp_server.py --daemon-status` (**168.8× faster**). Used automatically by `scripts/doctor.py` when built at `~/.local/bin/julia-daemon-probe`.
- **`mem_probe.zig` (`build_mem_probe.sh`)** — tiny glibc `mallinfo2()` + `/proc/self/statm` micro-library (**4.0 KiB** at `~/.local/lib/libtermux_mem.so`). Enables optional `JULIA_MCP_TRIM_FRAG_MIB=64` fragmentation-aware trimming in `julia_mcp_server.py` (attempts zero-GC arena-only `malloc_trim(0)` before falling back to `GC.gc(true)`).

For zero-TTFX numeric I/O without `CSV.jl`/`DataFrames.jl`/`NPZ.jl`, see the companion packages [`patrickm663/FastCSV.jl`](https://github.com/patrickm663/FastCSV.jl) (v0.3: SIMD + `mmap` + multithreading + `eachchunk` + `write_matrix` + prebuilt cross-compiled releases) and `FastNPY.jl` (`.npy`/`.npz` bridge, 23 KiB `.so`, ~1.17 GiB/s reads):

```julia
using Pkg
Pkg.add(url = "https://github.com/patrickm663/FastCSV.jl")
Pkg.build("FastCSV")
```

```sh
bash zig/build_daemon_probe.sh
python3 -B -m unittest discover -s zig -p 'test_*.py' -v
bash zig/build_trim_demo.sh   # optional (~30 s)
```

## Repository layout

```text
JuliaTermux/
├── AGENTS.md                  # Instructions for coding agents editing this repo
├── LICENSE                    # MIT License
├── README.md                  # User guide & benchmark summary
├── launcher/                  # update-julia.sh, defaults.sh, configure.py, check.sh, verify.sh
├── luxlib/                    # apply_luxlib.py, test_luxlib.py, cpu.jl, upstream watch helpers
├── shim/                      # Optional Zig glibc uv_cpu_info shim & ccall test
├── zig/                       # zig-glibc-cc/c++, juliac-termux, daemon_probe, AOT demos & tests
├── patches/
│   ├── LuxLib-1.16.0/         # Historical LuxLib diffs
│   └── agent-skills/          # Canonical patches for ~/.agents (patrickm663/agent-skills)
├── scripts/                   # apply_all.sh, apply_agent_skills.py, doctor.py, new_project.py, jwarm & tests
├── benchmarks/                # Synthetic SciML ODE + ForwardDiff, PrecompileTools & GC suite
└── results/                   # Measured CSV outputs referenced above
```

## License

Released under the [MIT License](LICENSE).
