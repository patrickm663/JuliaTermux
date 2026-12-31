# JuliaTermux

This directory records a small experiment on the Termux phone. The question is how much time a fresh Julia process spends loading packages and how quickly it can fit independent synthetic decay curves once warm.

## Install or update Julia

The executable `update-julia.sh` is a snapshot of the phone's installer. It uses the Termux glibc loader, curl, tar, sha256sum, patchelf and Python 3. Run `./update-julia.sh --help` to see all options. Use `./update-julia.sh --check` to compare versions or `./update-julia.sh --keep-old` to install the latest stable version while retaining previous installations. Without --keep-old the installer can remove older versions. The copy in this repository is independent of ~/update-julia.sh.

## Prepare LuxLib for Termux

Use Python 3.11 or later. After downloading a new LuxLib release, point the helper at its cache directory. Replace `vmPln` with the directory for that release. The helper reads the version from Project.toml and checks the registered package UUID.

```sh
python3 apply_luxlib.py ~/.julia/packages/LuxLib/vmPln --versioned
```

For 1.16.0 this creates `~/.julia/dev/LuxLib-1.16.0`. Each upgrade can live alongside the working copy. Omit `--versioned` to use the original `~/.julia/dev/LuxLib` destination, or pass a second directory argument to choose a new path. Existing destinations are protected. The helper leaves the package cache and active projects unchanged.

After checking the output, select the printed directory in your Julia project. For example, for the versioned 1.16.0 copy run the following in the activated environment. This updates the project's dependency files.

```julia
using Pkg
Pkg.develop(path=expanduser("~/.julia/dev/LuxLib-1.16.0"))
```

The helper searches Julia files under `src/` for the known CPU model expression. It tolerates a moved file and spacing changes. It leaves the existing fallback alone and skips the CPU edit when the direct probe is absent. If the probe changes shape or appears multiple times, the helper stops for review before publishing a copy. It removes only the known LuxCore and MLDataDevices sibling paths and checks that other TOML data survives. Changes to the upstream source layout may require revising the helper.

The original diffs in `patches/LuxLib-1.16.0/` remain as historical references. Run `python3 -B -m unittest -v test_luxlib` for simulated compatibility cases and an optional comparison with this phone's 1.16.0 copy. These tests cannot establish compatibility with unreleased versions.

## Weekly LuxLib compatibility check

[LuxLib upstream watch](.github/workflows/upstream-watch.yml) runs on Mondays at 08:17 South African time (06:17 UTC) and supports manual runs from the Actions tab. GitHub needs the workflow on the default branch with Actions enabled. Enable Issues for scheduled alerts.

Each run uses stable Julia on Ubuntu. It tests the Python helper, selects the highest stable, non-yanked LuxLib version in General and checks the resolved version and source tree hash. A temporary project loads the patched copy, verifies that applying the patch twice produces identical files and checks a batched matrix product. When the helper inserts the fallback, the check evaluates the generated CPU declaration in isolated Julia modules with a simulated valid CPU and a simulated Android permission error. It verifies that the normal model is lowercased and that EACCES yields "unknown". The full package loads using the runner's actual CPU environment. These simulated checks cannot establish Android compatibility on their own.

Scheduled failures and skipped CPU patches open or refresh one issue titled “LuxLib upstream watch needs review”. A skipped patch is a prompt to inspect upstream changes. Manual runs report results without posting issues. Only the scheduled notification job can write issues. Close the issue after reviewing it.

## Launcher

The local Julia wrapper and the wrapper template in ~/update-julia.sh default to two Julia threads, one precompilation task and a 1500 MiB garbage collection hint. The hint is a soft target. Compilation, native libraries and other processes can still consume additional memory. Existing processes keep their launch settings.

Use JULIA_NUM_THREADS, JULIA_NUM_PRECOMPILE_TASKS and JULIA_HEAP_SIZE_HINT to override the defaults. The wrapper translates the heap setting to a Julia option. Explicit command-line flags take precedence. The SciML runner already supplies its own heap flag, so use its --heap option there.

From this directory, run `bash verify.sh` to check fresh processes, regenerate the wrapper in a temporary directory and exercise CPU detection. Use `python3 configure.py undo` to remove the defaults from both launchers or `python3 configure.py apply` to restore them. These operations preserve the current Julia version. Original copies are in logs/.

## CPU access

Include cpu.jl and call `cpu_report()` for the CPU target, logical count, current Linux affinity list and availability of per-core statistics. Android denied access to /proc/stat here. The helper handles EACCES locally and propagates unrelated errors. It leaves Base, libuv and third-party packages unchanged. Keep the existing LuxLib workaround.

## Synthetic benchmark

Run `bash run.sh` from this directory with the local SciML workbench installed. Each invocation records a CSV and separate logs under logs/. The default order is 2, 1, 4, 8, 2 threads. Supply counts as arguments to change it. The runner acquires a wake lock per process. Package versions were resolved offline from a local research manifest.

The model is u′ = −ku with u(0) = 1. The target at t = 2 is exp(−1.4). Each batch fits 256 independent rates using 16 gradient steps per fit. Tsit5 and ForwardDiff are checked against the analytic endpoint and loss derivative at k = 0.5. Every solution must succeed and remain finite. Each fit must recover 0.7 within 0.001. The separate 512 by 512 matrix product uses one BLAS thread.

Batch and matrix times are medians of five measurements after warm-up. Peak RSS covers the Julia process, excluding separate precompilation workers. The first timed endpoint and gradient check can exclude compilation of the enclosing function. Use the runner's elapsed time for end-to-end costs. CPU affinity is sampled at the end of each process. Temperature sensors were inaccessible, so these short runs cannot establish thermal behaviour.

## Observed results for the synthetic workload

See baseline.csv for the unrounded measurements on Julia 1.13.6. The main thread reported CPUs 6–7 in every process. The worker threads were not individually sampled.

| Julia threads | Load (s) | First check (s) | 256 fits (ms) | Matrix (ms) | Peak MiB | Total (s) |
|---:|---:|---:|---:|---:|---:|---:|
| 2 with precompilation | 125.04 | 9.55 | 225.9 | 18.6 | 436 | 140.24 |
| 1 | 1.73 | 12.09 | 447.1 | 20.8 | 499 | 21.44 |
| 4 | 1.74 | 11.00 | 212.9 | 24.2 | 500 | 18.97 |
| 8 | 1.41 | 9.93 | 156.5 | 25.0 | 488 | 16.26 |
| 2 cached | 1.67 | 16.12 | 275.5 | 29.7 | 506 | 24.30 |

Eight threads had the fastest batch in this sequence. Even the fixed one-thread BLAS control varied considerably. The sequential order, background activity including a Julia session restart, and limited replication make this insufficient evidence to raise the global default. These runs used the new launcher throughout and do not measure its effect on performance or memory pressure.

## Reusing a Julia process

From this directory, start an interactive session with `julia --project=. -i warmup.jl`. The script imports the solvers and runs one checked batch of synthetic fits. In that session, use `DecayLab.fit(0.6)` for a single fit or `DecayLab.check();` for another checked batch. Reuse the session for successive experiments. Redefining the model or changing argument types may trigger more compilation.

To reproduce the timing comparison, run `julia --project=. scripts/session_latency.jl`. In one two-thread run on this phone, the first checked batch of 256 synthetic fits took 19.89 s including imports, loading the model and compilation. Five subsequent batches in that process took 0.392–0.457 s with a median of 0.410 s. Peak process RSS was 493 MiB. See [the measured times](session_latency.csv).

The timer starts inside Julia, excluding process launch. Another Julia workload was active on the phone, so timings are illustrative. Reusing a process avoids repeating setup work. This example does not establish a speedup for an already compiled solver or for other projects.

## Optional SciML system image

The image targets this phone's native CPU and Julia installation. It embeds the pinned OrdinaryDiffEqTsit5, SciMLBase and ForwardDiff packages and the DecayLab module. The compiler uses a separate environment under `sysimage/`. The build selects the AArch64 Linux target for Clang and LLD so that the image links to the glibc Julia runtime. It requires the Termux wake-lock commands and the local Julia wrapper.

Run these commands from the repository root to build the image, open an interactive session and compare startup times. The build runs a checked batch before replacing an existing image.

```sh
mkdir -p logs
bash sysimage/build.sh > logs/image-build.log 2>&1
bash sysimage/start.sh
```

Inside the session, run `DecayLab.check();` or `DecayLab.fit(0.6)`. Exit Julia before running `python3 sysimage/compare.py` from the shell. Results go to `logs/image-comparison.csv`.

Keep this image specific to this project. Embedded versions take precedence over a different project's package selections. Rebuild after changing Julia, the CPU target, dependencies or model. The launcher checks the wrapper, project files and model source against build-time checksums. It cannot detect every change to an underlying runtime. Ordinary `julia` sessions still use the stock image.

The comparison starts six independent two-thread Julia processes with startup files disabled and one BLAS thread. The timer starts before process launch and stops when Julia signals that the analytic checks and 256 synthetic fits succeeded. Each process repeats that batch five times. The script compares all fitted rates against the first stock process with an absolute tolerance of 1e-8. It reports the peak RSS for each process, excluding image construction.
