#!/data/data/com.termux/files/usr/bin/bash
set -eu
# cold-gate
probe() {
  "$HOME/.local/bin/julia" --startup-file=no -e '
  using LinearAlgebra
  opts = Base.JLOptions()
  actual=(
      Threads.nthreads(),
      opts.heap_size_hint,
      get(ENV,"JULIA_NUM_PRECOMPILE_TASKS","unset"),
      BLAS.get_num_threads(),
      ENV["JULIA_IMAGE_THREADS"],
      get(ENV,"MALLOC_ARENA_MAX","unset"),
      opts.nmarkthreads,
      opts.nsweepthreads,
  )
  println(actual)
  @assert actual == (
      parse(Int,ARGS[1]),
      parse(Int,ARGS[2])*1024^2,
      ARGS[3],
      parse(Int,ARGS[4]),
      ARGS[5],
      ARGS[6],
      parse(Int,ARGS[7]),
      parse(Int,ARGS[8]),
  )
  ' "$@"
}
unset JULIA_NUM_THREADS JULIA_HEAP_SIZE_HINT JULIA_NUM_PRECOMPILE_TASKS OPENBLAS_NUM_THREADS JULIA_IMAGE_THREADS MALLOC_ARENA_MAX JULIA_GC_THREADS
probe 2 1500 1 1 2 2 2 0
JULIA_NUM_THREADS=1 JULIA_HEAP_SIZE_HINT=768M JULIA_NUM_PRECOMPILE_TASKS=2 OPENBLAS_NUM_THREADS=2 JULIA_IMAGE_THREADS=1 MALLOC_ARENA_MAX=4 JULIA_GC_THREADS=1,0 probe 1 768 2 2 1 4 1 0
