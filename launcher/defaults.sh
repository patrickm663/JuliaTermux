# Termux defaults. Later Julia command-line options take precedence.
export JULIA_NUM_THREADS="${JULIA_NUM_THREADS:-2}"
export JULIA_NUM_PRECOMPILE_TASKS="${JULIA_NUM_PRECOMPILE_TASKS:-1}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"
export JULIA_IMAGE_THREADS="${JULIA_IMAGE_THREADS:-1}"
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
set -- "--heap-size-hint=${JULIA_HEAP_SIZE_HINT:-1500M}" "--gcthreads=${JULIA_GC_THREADS:-2,0}" "$@"
if [ "${JULIA_TERMUX_CPUINFO_SHIM:-0}" = "1" ] && [ -r "$HOME/.local/lib/libtermux_uv_cpuinfo.so" ]; then
    export LD_PRELOAD="$HOME/.local/lib/libtermux_uv_cpuinfo.so"
fi
