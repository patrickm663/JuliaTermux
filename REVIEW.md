# Review of JuliaTermux Proposals

**Date:** 2027-01-01

This review covers the committed history, uncommitted changes, logs, and live state observed on the Termux phone for `research/JuliaTermux` (Julia 1.13.6, `aarch64` Android).

## 1. What was built and proposed

The repository splits its work into five tracks:

1. **Installer and launcher defaults** — [update-julia.sh](update-julia.sh), [defaults.sh](defaults.sh), [configure.py](configure.py), [verify.sh](verify.sh).
   - **Already live** in `~/.local/bin/julia`: unsets `LD_PRELOAD` and `LD_LIBRARY_PATH`, sets `JULIA_NUM_THREADS=2` and `JULIA_NUM_PRECOMPILE_TASKS=1`, and prepends `--heap-size-hint=1500M` so explicit command-line flags take precedence.

2. **Android `/proc/stat` `EACCES` workaround for `LuxLib`** — [cpu.jl](cpu.jl), [apply_luxlib.py](apply_luxlib.py), [.github/workflows/upstream-watch.yml](.github/workflows/upstream-watch.yml).
   - Copies a cached `LuxLib` tree into `~/.julia/dev/LuxLib-<version>`, wraps `Sys.cpu_info()` in `try ... catch "unknown"`, and strips monorepo sibling paths from `Project.toml`.
   - Includes a scheduled Monday GitHub Actions workflow to watch upstream `LuxLib` releases and flag skipped patches or failures.

3. **Synthetic SciML thread and `-O1` benchmarks** — [bench.jl](bench.jl), [baseline.csv](baseline.csv), [opt-comparison.csv](opt-comparison.csv), [sysimage/compare.py](sysimage/compare.py).
   - Benchmarked `OrdinaryDiffEqTsit5` and `ForwardDiff` across 1, 2, 4, and 8 Julia threads on the synthetic exponential decay problem.
   - An uncommitted update tests `--compiled-modules=existing -O1`, which reduced median fresh launch-to-first-result time from **19.33 s to 16.39 s (−15.2%)** across three runs per setting, with median repeat batch times of 327 ms (stock) vs 306 ms (`-O1`) and identical fitted rates.

4. **Opt-in `PackageCompiler` system image** — [sysimage/build.sh](sysimage/build.sh), [sysimage/build.jl](sysimage/build.jl), [sysimage/start.sh](sysimage/start.sh).
   - Attempts to build a native `aarch64-linux-gnu` incremental system image via `clang`, `lld`, and `-nostdlib` against `$PREFIX/glibc/lib`.
   - **Did not complete:** [logs/image-build.log](logs/image-build.log) shows precompilation took **517 s (~8.6 min)** across 118 dependencies, after which `PackageCompiler` stalled or stopped past the 5-minute mark; `build/sciml.so` was never produced.

5. **Warm background worker (`jwarm`)** — [jwarm](jwarm), [scripts/worker.jl](scripts/worker.jl) *(uncommitted)*.
   - A lightweight Python CLI and Unix-socket Julia worker that loads [warmup.jl](warmup.jl) once and executes subsequent scripts or `-e` snippets in the warm process, cutting repeat latency from ~20 s to ~0.4 s.
   - At review time, a `jwarm` Julia worker (`pid 30076`) was still running in the background.

## 2. Critical assessment

### Worth keeping

- **Reversible launcher defaults:** `update-julia.sh` combined with `defaults.sh` and `configure.py` is clean and well matched to the phone's ~7.6 GiB RAM (about 2.7 GiB available plus 8 GiB swap at review time).
- **Keeping a warm process alive:** Reusing an already initialised Julia process is by far the largest latency win (~20 s down to ~0.4 s).
- **`-O1 --compiled-modules=existing` for short runs:** A simple, zero-maintenance ~15% reduction in cold launch-to-first-result time with no observed regression in repeat batch speed.

### Gaps, flaws, and missed findings

- **`PackageCompiler` is the wrong tool on Termux for Julia 1.13:** It ran past 13 minutes total without producing an image, depends on fragile `clang`/`lld`/`-nostdlib` glibc linker flags, and must be rebuilt on every Julia or dependency change. Julia 1.13 already caches native `.so` package images automatically; placing a `PrecompileTools.jl` `@compile_workload` in a small local package captures much of the time-to-first-execution benefit under `~/.julia/compiled/v1.13/` without `PackageCompiler`.
- **Two missing environment defaults in `~/.local/bin/julia`:**
  1. `OPENBLAS_NUM_THREADS` is unset. The phone has an asymmetric **6×2.0 GHz + 2×2.2 GHz** CPU topology; allowing OpenBLAS to default to 8 threads alongside `JULIA_NUM_THREADS=2` causes oversubscription and erratic BLAS latency.
  2. `JULIA_IMAGE_THREADS=1` is only set inside [sysimage/build.sh](sysimage/build.sh), not in the default launcher. During normal `Pkg.precompile()`, Julia can still spawn parallel LLVM code-generation threads per worker, increasing peak memory spikes.
- **Android cpuset skew in the recorded benchmarks:** Every process in [baseline.csv](baseline.csv) reported `Cpus_allowed_list: 6-7` (pinned to the two 2.2 GHz cores by Android's scheduler), whereas Termux reported `0-7` (all eight cores) at review time. This difference accounts for much of the run-to-run variance observed in the baseline sequence.
- **`jwarm` is incomplete and duplicates existing tooling:**
  - [scripts/worker.jl](scripts/worker.jl) hardcodes `DecayLab` and [warmup.jl](warmup.jl), lacks `Revise.jl` integration, has no idle timeout (leaving roughly 500 MiB resident indefinitely invites Android's Low Memory Killer), and does not detect project or manifest changes.
  - For running CLI scripts against a warm session, `DaemonMode.jl` already covers much of this ground. If `jwarm` is kept, it should be generalised, gain idle shutdown, and wrap jobs in `termux-wake-lock` / `termux-wake-unlock`.
- **Over-engineered `LuxLib` workaround:** Maintaining [apply_luxlib.py](apply_luxlib.py) and a weekly CI workflow indefinitely is heavy for a three-line `try ... catch` fallback that belongs upstream in `LuxDL/LuxLib.jl`. The local patcher also does not help other packages that call `Sys.cpu_info()`.
- **No `~/.julia/config/startup.jl` ergonomics:** Nothing was configured for interactive REPL comfort, such as lazy `Revise.jl` loading or clean interactive Termux defaults.

## 3. Recommended next steps

1. **Tighten the global Termux launcher and startup defaults:** Add sensible `OPENBLAS_NUM_THREADS` and `JULIA_IMAGE_THREADS=1` defaults to `~/.local/bin/julia` and [update-julia.sh](update-julia.sh), and consider a minimal interactive-only `~/.julia/config/startup.jl` (for example, loading `Revise.jl` on demand).
2. **Benchmark `PrecompileTools.jl` instead of `PackageCompiler`:** Measure native Julia 1.13 package-image time-to-first-execution against stock Julia and `-O1` to capture startup gains with faster builds, lower memory pressure, and no custom linker flags.
3. **Make the warm-runner generally useful (or replace it):** Either generalise `jwarm` into a per-project Termux runner (removing the `DecayLab` hardcoding, adding `Revise.jl`, automatic idle shutdown, project-change checks, and per-job wake locks) or adopt `DaemonMode.jl`. Stop the idle `DecayLab` worker if it is no longer needed.
4. **Broaden Android compatibility and reduce maintenance:** Re-benchmark foreground (`0-7`) versus background (`6-7`) cpuset scaling, audit any JLL or package issues hit in day-to-day work (plotting, SciML, automatic differentiation), and consider submitting the small `Sys.cpu_info()` fallback upstream to `LuxLib.jl` so the local fork and watch workflow can eventually be retired.
