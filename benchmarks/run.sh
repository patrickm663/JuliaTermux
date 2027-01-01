#!/data/data/com.termux/files/usr/bin/bash
# cold-gate
set -eu
cd "$(dirname "$0")/.."
mkdir -p logs
runner="$HOME/.agents/skills/sciml-termux-workbench/scripts/julia-sciml-run.sh"
out="logs/bench-$(date +%s).csv"
echo 'julia,threads,allowed_cpus,blas_threads,load_s,first_s,fit256_ms,gemm_ms,peak_mib' > "$out"
echo "$out"
if [ "$#" -eq 0 ]; then set -- 2 1 4 8 2; fi
for n in "$@"; do
    log="$out.$(wc -l < "$out").log"
    bash "$runner" --project "$PWD/benchmarks" --threads "$n" --wake-lock benchmarks/bench.jl >"$log" 2>&1 || { tail -15 "$log" | cut -c1-180; exit 1; }
    grep -E '^[0-9]+\.[0-9]+\.[0-9]+,' "$log" | tee -a "$out"
    tail -1 "$log"
done
