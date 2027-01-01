# Review of JuliaTermux Proposals (v2 — Agentic Workflow)

**Date:** 2027-01-01  
**Supersedes:** [REVIEW.md](REVIEW.md)

This revision reframes the evaluation in [REVIEW.md](REVIEW.md) around two explicit constraints:

1. **The workflow is primarily agentic.** Antigravity, Claude Code, and Codex drive Julia through the persistent `Revise.jl`-backed MCP harness in `~/.agents/julia-sciml/`, rather than through an interactive human REPL.
2. **This repository is the Termux source of truth.** `research/JuliaTermux` should hold the canonical patches, appliers, benchmarks, and verification scripts that get applied outward to host files (`~/.local/bin/julia`, `~/update-julia.sh`), local package overrides (`~/.julia/dev/`), and `~/.agents` (`patrickm663/agent-skills`).

## 1. Ecosystem boundaries (two-repo model)

Treating `research/JuliaTermux` and `patrickm663/agent-skills` as distinct, cleanly interfaced repositories avoids drift across the Termux phone and the Arch Linux laptop:

- **`research/JuliaTermux` (this repo — Termux source of truth):** Holds Android/Termux-specific runtime defaults, installers, `LuxLib` workarounds, upstream watch CI, synthetic benchmarks, verification scripts, and the versioned patch sets applied outward to the host and agent harness.
- **`~/.agents` (`patrickm663/agent-skills` — cross-platform agent harness):** Shared across Antigravity, Claude Code, and Codex on both the Termux phone (`aarch64`, ~7.6 GiB RAM, CPU-only) and the Arch Linux laptop (4 GB VRAM GPU). Changes live under `~/.agents` and are linked into each agent's config directory via `bash ~/.agents/sync-skills.sh`.

Key components already present in `~/.agents` that directly shape what `JuliaTermux` should (and should not) build:

- `~/.agents/julia-sciml/scripts/julia_mcp_server.py` — zero-dependency stdio MCP server exposing `julia_eval`, `julia_restart`, and `julia_list_sessions`, with auto-loaded `Revise.jl`, PID-refcounted `termux-wake-lock` / `termux-wake-unlock`, keep-alive heartbeats, and `--startup-file=no`.
- `~/.agents/julia-sciml/antigravity/mcp_config.json` — launches `julia_mcp_server.py` with `--threads=2 --startup-file=no`, `JULIA_PKG_PRECOMPILE_AUTO=0`, and `JULIA_NUM_PRECOMPILE_TASKS=1`.
- `~/.agents/julia-sciml/codex/.codex/config.toml` — launches the same server using `DEFAULT_JULIA_ARGS` (`("--threads=2", "--startup-file=no")`), with `tool_timeout_sec = 240` and the same precompile env vars.
- `~/.agents/julia-sciml/rules/AGENTS.md` — shared Julia & SciML engineering rules (warm session discipline, `quiet_pkg.jl`, `cold-gate` verification).
- `~/.agents/skills/sciml-termux-workbench/` — Termux SciML skill, including `scripts/julia-sciml-run.sh` (which already enforces `JULIA_NUM_THREADS=2`, `JULIA_NUM_PRECOMPILE_TASKS=1`, `--heap-size-hint=1500M`, and PID-refcounted wake locks).
- `~/.agents/skills/julia-cold-gate/` — fresh-process verification gate (`Pkg.test`, `ReTestItems`, `Aqua`).

In addition, the default `@v1.13` environment already provides `Revise`, `TestEnv`, `ReTestItems`, `JET`, `Aqua`, `Chairmarks`, `DifferentiationInterface`, `FiniteDifferences`, and `Pluto`.

## 2. Re-evaluating GPT's five tracks for an agentic workflow

| Track | Files in `JuliaTermux` | Disposition | Rationale in an agentic workflow |
|---|---|---|---|
| Installer & launcher defaults | [update-julia.sh](update-julia.sh), [defaults.sh](defaults.sh), [configure.py](configure.py), [verify.sh](verify.sh) | **Keep & extend** | Already live in `~/.local/bin/julia`. Protects every Julia invocation (MCP workers, `julia-sciml-run.sh`, and `julia-cold-gate`). Missing `OPENBLAS_NUM_THREADS` and `JULIA_IMAGE_THREADS=1`. |
| `LuxLib` `/proc/stat` `EACCES` patcher + weekly CI | [apply_luxlib.py](apply_luxlib.py), [patches/LuxLib-1.16.0/](patches/LuxLib-1.16.0/), [.github/workflows/upstream-watch.yml](.github/workflows/upstream-watch.yml) | **Keep as patch source of truth** | Needed whenever agents resolve `Lux` stacks on Termux. `SKILL.md` should stay aligned with versioned `~/.julia/dev/LuxLib-<version>` copies. An upstream `LuxDL/LuxLib.jl` PR remains the long-term exit ramp. |
| Synthetic SciML thread & `-O1` benchmarks | [bench.jl](bench.jl), [baseline.csv](baseline.csv), [opt-comparison.csv](opt-comparison.csv), [sysimage/compare.py](sysimage/compare.py) | **Keep evidence** | Shows `-O1 --compiled-modules=existing` cuts cold launch-to-first-result from 19.33 s to 16.39 s (−15.2%) with no repeat-batch regression. Note the `Cpus_allowed_list: 6-7` vs `0-7` skew on the 6×2.0 GHz + 2×2.2 GHz CPU. |
| `PackageCompiler` system image | [sysimage/build.sh](sysimage/build.sh), [sysimage/build.jl](sysimage/build.jl), [sysimage/start.sh](sysimage/start.sh) | **Retire / archive** | [logs/image-build.log](logs/image-build.log) shows precompilation took 517 s across 118 dependencies, then stalled past 5 minutes without producing `build/sciml.so`. Wrong fit for Julia 1.13 native package images and fragile to maintain across dependency bumps. |
| `jwarm` warm worker *(uncommitted)* | [jwarm](jwarm), [scripts/worker.jl](scripts/worker.jl) | **Retire as standalone CLI** | Duplicates `julia_mcp_server.py` without `Revise.jl`, idle eviction, or PID-refcounted wake locks, hardcodes `DecayLab` and [warmup.jl](warmup.jl), and leaves ~500 MiB resident indefinitely. Revisit the Unix-socket concept only later if integrated directly into `julia_mcp_server.py` for cross-conversation sharing. |

**Human-REPL items deprioritised from [REVIEW.md](REVIEW.md):**

- **`~/.julia/config/startup.jl`:** `julia_mcp_server.py` deliberately passes `--startup-file=no`, so REPL startup ergonomics provide no benefit to agentic runs.
- **`DaemonMode.jl`:** Redundant alongside the persistent `Revise.jl`-backed MCP server, and introduces another resident Julia process competing for mobile RAM.

## 3. High-impact agentic bottlenecks and patch map

Because `patrickm663/agent-skills` is shared with the Arch Linux laptop, any patch originating here and applied to `~/.agents` must remain **env-configurable and cross-platform safe**—preserving sensible Arch defaults when Termux environment variables are unset.

| ID | Source in `JuliaTermux` | External target | Cross-platform safety for Arch |
|---|---|---|---|
| P1 | `defaults.sh`, `configure.py`, `update-julia.sh` | `~/.local/bin/julia`, `~/update-julia.sh` | Termux-only host wrapper; never applied to Arch. |
| P2 | `patches/agent-skills/julia-mcp-*.patch` *(proposed)* | `~/.agents/julia-sciml/scripts/julia_mcp_server.py`, `antigravity/mcp_config.json`, `codex/.codex/config.toml` | All limits and `-O1` flags controlled via environment variables (`JULIA_MCP_*`, `JULIA_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `JULIA_IMAGE_THREADS`) with neutral defaults on Arch. |
| P3 | `patches/agent-skills/sciml-termux-workbench-*.patch` *(proposed)* | `~/.agents/skills/sciml-termux-workbench/scripts/julia-sciml-run.sh`, `SKILL.md` | Skill is already Termux-scoped. |
| P4 | `benchmarks/precompile_tools/` *(proposed)* | Local experiment inside `JuliaTermux` (informs project templates) | Standard Julia 1.13 `PrecompileTools.jl`; works identically on Arch. |
| P5 | `bench.jl`, `cpu.jl` | Local verification inside `JuliaTermux` | Guard `/proc/self/status` and `UV_EACCES` checks cleanly. |

### Patch 1 — Host launcher defaults (`~/.local/bin/julia`, `~/update-julia.sh`)

- Add two missing defaults to [defaults.sh](defaults.sh) (and mirror them in [update-julia.sh](update-julia.sh) via [configure.py](configure.py) so `update-julia.sh` stays canonical rather than drifting from `~/update-julia.sh`):
  - `export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"` — prevents OpenBLAS from defaulting to 8 threads alongside `JULIA_NUM_THREADS=2` on the asymmetric 6×2.0 GHz + 2×2.2 GHz CPU.
  - `export JULIA_IMAGE_THREADS="${JULIA_IMAGE_THREADS:-1}"` — currently only set inside [sysimage/build.sh](sysimage/build.sh); moving it to the default launcher caps parallel LLVM code-generation memory spikes during agent-triggered `Pkg.precompile()`.

### Patch 2 — MCP server Termux resilience (`julia_mcp_server.py` and client configs)

- **Idle TTL and LRU session cap (highest impact):** Currently each agent conversation launches its own `julia_mcp_server.py`, and `SessionManager` keeps every `env_path` (`repo`, `repo/test`, temporary environments) alive indefinitely with no eviction. On ~7.6 GiB RAM, 2–3 concurrent SciML Julia processes invite silent `SIGKILL`s from Android's Low Memory Killer (LMK). Add env-configurable limits (for example, `JULIA_MCP_MAX_SESSIONS=2` and `JULIA_MCP_IDLE_TTL` seconds) to evict idle workers cleanly.
- **Graceful timeout handling:** `DEFAULT_TIMEOUT = 60.0` in `julia_mcp_server.py` hard-kills the Julia process if first-time SciML/AD/Makie compilation exceeds 60 s, discarding all JIT work and triggering restart loops. Make the default configurable (for example, `JULIA_MCP_DEFAULT_TIMEOUT=180` on Termux, aligned with Codex's `tool_timeout_sec = 240`), and send `SIGINT` first to interrupt runaway code before falling back to `SIGKILL`.
- **Crash and memory diagnostics:** Report child `returncode`/signal on unexpected termination (flagging `-9` / `137` as a probable Android LMK/OOM kill so agents do not blindly retry the same heavy call) and include `VmRSS` in `julia_list_sessions`.
- **Optional `-O1` for warm iterative MCP sessions:** Passing `-O1` via MCP server configuration captures the ~15% faster startup measured in [opt-comparison.csv](opt-comparison.csv) plus quicker JIT recompilation during edit-and-eval loops, while keeping default `-O2` for `julia-cold-gate` and `julia-perf-audit`.
- **Consistent client configuration:** Align `JULIA_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, and `JULIA_IMAGE_THREADS` between `antigravity/mcp_config.json` (which currently hardcodes `--threads=2`) and `codex/.codex/config.toml` (which relies on `DEFAULT_JULIA_ARGS`).

### Patch 3 — `sciml-termux-workbench` alignment

- Update `scripts/julia-sciml-run.sh` in `~/.agents/skills/sciml-termux-workbench/` to export `OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"` and `JULIA_IMAGE_THREADS="${JULIA_IMAGE_THREADS:-1}"` alongside its existing `JULIA_NUM_THREADS=2` and `JULIA_NUM_PRECOMPILE_TASKS=1` defaults.
- Update `SKILL.md` so its `LuxLib` guidance matches [apply_luxlib.py](apply_luxlib.py) (versioned `~/.julia/dev/LuxLib-<version>` copies vs the legacy `~/.julia/dev/LuxLib` path) and accurately documents the launcher defaults.

### Patch 4 — Native Julia 1.13 cold-start acceleration (`PrecompileTools.jl`)

- Replace the unfinished `PackageCompiler` experiment with a small `PrecompileTools.jl` `@compile_workload` benchmark inside `JuliaTermux`.
- Measure cold-start time-to-first-execution across stock `-O2`, `-O1`, and native Julia 1.13 package images. Unlike `PackageCompiler`, this directly accelerates **both** new MCP sessions / `julia_restart` calls and fresh `julia-cold-gate` runs with no custom linker flags.

### Patch 5 — Android cpuset and wake-lock measurement

- Update [bench.jl](bench.jl) and [cpu.jl](cpu.jl) checks to record and compare foreground (`Cpus_allowed_list: 0-7`) versus background (`6-7`) runs explicitly. This separates genuine optimisation wins from Android scheduler placement skew.

### Future option — Shared per-project worker inside `julia_mcp_server.py`

- Starting a new agent conversation or a `julia-reviewer` subagent currently spawns a separate `julia_mcp_server.py` and re-pays ~20 s of warm-up. If cross-conversation startup latency proves painful in practice, reuse the Unix-socket idea from [jwarm](jwarm) **inside** `julia_mcp_server.py`—backed by `Revise.jl`, idle TTL, LRU eviction, and the existing PID-refcounted wake locks—rather than maintaining a separate CLI daemon.

## 4. Proposed source-of-truth layout and apply workflow

Consolidate patches in `research/JuliaTermux` under clear targets so changes remain inspectable and reversible:

```text
JuliaTermux/
├── patches/
│   ├── host/                  # defaults.sh, configure.py, update-julia.sh diffs
│   ├── luxlib/                # LuxLib patches (migrated from patches/LuxLib-1.16.0/)
│   └── agent-skills/          # diffs targeting ~/.agents (patrickm663/agent-skills)
├── scripts/
│   ├── apply_host.sh          # apply/verify ~/.local/bin/julia and ~/update-julia.sh
│   └── apply_agent_skills.sh  # apply/verify patches in ~/.agents + sync-skills.sh
├── benchmarks/                # bench.jl, decay.jl, PrecompileTools.jl comparison
├── logs/                      # ignored run logs and backups
└── archived/                  # retired PackageCompiler sysimage/ and jwarm experiment
```

**Apply workflow when changing `~/.agents` (`patrickm663/agent-skills`):**

1. Edit or regenerate the patch and verification script in `research/JuliaTermux/patches/agent-skills/`.
2. Apply cleanly to `~/.agents` (never to agent config symlink targets directly).
3. Run `bash ~/.agents/sync-skills.sh` whenever skills, rules, or layout change.
4. Follow the `~/.agents` repository hygiene checks: remove stray `__pycache__`/`.pyc` files under `~/.agents/skills/`, run `python3 -B ~/.agents/tools/skills.py check` and `python3 -B ~/.agents/tools/skills.py readme --check`, commit atomically per skill/component (`clean-commits`), validate with `check_commit_msg.py`, and push to `origin main`.
5. Keep Termux-specific defaults gated behind environment variables or runtime checks so Arch Linux behaviour is unchanged.

## 5. Recommended execution order

1. **Triage and clean up `JuliaTermux`:** Decide whether to commit or archive the uncommitted `-O1` benchmark files ([opt-comparison.csv](opt-comparison.csv), [sysimage/compare.py](sysimage/compare.py)), archive `sysimage/` and `jwarm` as retired experiments, and stop the idle `jwarm` worker if it is no longer needed.
2. **Apply Patch 1 (host launcher defaults):** Add `OPENBLAS_NUM_THREADS=1` and `JULIA_IMAGE_THREADS=1` to [defaults.sh](defaults.sh) and [update-julia.sh](update-julia.sh), apply to `~/.local/bin/julia` and `~/update-julia.sh`, and run [verify.sh](verify.sh).
3. **Apply Patch 2 & Patch 3 (`~/.agents` resilience and alignment):** Author and apply the env-configurable MCP server limits/timeouts/diagnostics, `-O1` warm-session option, `julia-sciml-run.sh` defaults, and `SKILL.md` alignment, then verify in both a warm MCP call and a cold-gate run.
4. **Run Patch 4 (`PrecompileTools.jl` benchmark):** Compare native Julia 1.13 package images against stock `-O2` and `-O1` to establish a repeatable pattern for project packages.
5. **Run Patch 5 (cpuset-aware verification) & upstream `LuxLib`:** Re-measure foreground (`0-7`) versus background (`6-7`) performance if tuning thread counts further, and consider submitting the small `Sys.cpu_info()` fallback upstream to `LuxDL/LuxLib.jl` so [apply_luxlib.py](apply_luxlib.py) and the weekly watch workflow can eventually be retired.
