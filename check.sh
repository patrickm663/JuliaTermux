#!/data/data/com.termux/files/usr/bin/bash
set -eu
# cold-gate
probe() {
  "$HOME/.local/bin/julia" --startup-file=no -e '
  using LinearAlgebra
  actual=(Threads.nthreads(),Base.JLOptions().heap_size_hint, get(ENV,"JULIA_NUM_PRECOMPILE_TASKS","unset"),BLAS.get_num_threads(), ENV["JULIA_IMAGE_THREADS"])
  println(actual)
  @assert actual == (parse(Int,ARGS[1]),parse(Int,ARGS[2])*1024^2,ARGS[3],parse(Int,ARGS[4]),ARGS[5])
  ' "$@"
}
unset JULIA_NUM_THREADS JULIA_HEAP_SIZE_HINT JULIA_NUM_PRECOMPILE_TASKS OPENBLAS_NUM_THREADS JULIA_IMAGE_THREADS
probe 2 1500 1 1 1
JULIA_NUM_THREADS=1 JULIA_HEAP_SIZE_HINT=768M JULIA_NUM_PRECOMPILE_TASKS=2 OPENBLAS_NUM_THREADS=2 JULIA_IMAGE_THREADS=2 probe 1 768 2 2 2
