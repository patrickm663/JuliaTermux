#!/data/data/com.termux/files/usr/bin/bash
# cold-gate
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p logs build
export JULIA_NUM_THREADS=1 JULIA_IMAGE_THREADS=1 JULIA_NUM_PRECOMPILE_TASKS=1
export JULIA_PKG_PRECOMPILE_AUTO=0 OPENBLAS_NUM_THREADS=1
export JULIA_CC="${JULIA_CC:-clang --target=aarch64-linux-gnu -fuse-ld=lld -nostdlib -L$PREFIX/glibc/lib}"
julia="$HOME/.local/bin/julia"
termux-wake-lock
trap 'termux-wake-unlock' EXIT
candidate="$PWD/build/sciml-$$.so"
"$julia" --startup-file=no --project=sysimage sysimage/setup.jl
"$julia" --startup-file=no --project=sysimage sysimage/build.jl "$candidate"
"$julia" --startup-file=no --project=. -J"$candidate" -e '
    @assert isdefined(Main, :DecayLab)
    @assert length(DecayLab.check()) == 256
    println("Image smoke test passed on Julia ", VERSION)
'
mv "$candidate" build/sciml.so
sha256sum "$julia" Project.toml Manifest.toml DecayLab.jl decay.jl \
    sysimage/{Project.toml,Manifest.toml,workload.jl,build.jl} > build/inputs.sha256
