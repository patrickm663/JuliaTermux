# Archived Experiments

These files are kept for historical reference and are no longer part of the active Termux Julia workflow:

- **`sysimage/`** — An opt-in `PackageCompiler.jl` incremental system-image experiment linking against Termux's glibc toolchain. On Julia 1.13.6 it precompiled 118 dependencies in 517 s and then stalled past 5 minutes without producing `build/sciml.so`. It is superseded by native Julia 1.13 `PrecompileTools.jl` package images under [../native/](../native/), which build in ~34 s and cut cold start from 14.10 s to 3.58 s.
- **`startup.jl`** — A minimal interactive REPL helper for lazily loading `Revise.jl`. It is unused in the primary agentic workflow because `julia_mcp_server.py` launches Julia with `--startup-file=no` and loads `Revise.jl` directly.
