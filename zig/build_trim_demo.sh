#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

OUT="${1:-logs/trim-demo}"
mkdir -p "$OUT"
JULIA="$HOME/.local/bin/julia"
JULIA_DIR="$(dirname "$(readlink -f "$HOME/.local/opt"/julia-*/bin/julia | head -n 1)")/.."
JULIA_ROOT="$(cd "$JULIA_DIR" && pwd)"
GLIBC_LIB="${PREFIX:-/data/data/com.termux/files/usr}/glibc/lib"
GLIBC_LOADER="$GLIBC_LIB/ld-linux-aarch64.so.1"
CC="$PWD/zig/zig-glibc-cc"
BUILDSCRIPT="$JULIA_ROOT/share/julia/test/trimming/juliac-buildscript.jl"

export JULIA_IMAGE_THREADS=1
export JULIA_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1

WAKE_DIR="${TMPDIR:-/data/data/com.termux/files/usr/tmp}/termux-wake-lock.pids"
if command -v termux-wake-lock >/dev/null 2>&1; then
  mkdir -p "$WAKE_DIR"
  : > "$WAKE_DIR/$$"
  termux-wake-lock >/dev/null 2>&1 || true
fi
cleanup() {
  if command -v termux-wake-unlock >/dev/null 2>&1; then
    rm -f "$WAKE_DIR/$$"
    live=0
    for f in "$WAKE_DIR"/*; do
      [[ -e "$f" ]] || continue
      pid="${f##*/}"
      if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
        live=$((live + 1))
      else
        rm -f "$f"
      fi
    done
    [[ "$live" -eq 0 ]] && termux-wake-unlock >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

echo "==> Compiling trimmed Julia archive (--trim=${JULIA_TRIM_MODE:-safe})"
"$JULIA" -t 1 -J "$JULIA_ROOT/lib/julia/sys.so" \
  --startup-file=no --history-file=no \
  --output-o "$OUT/trim_demo-o.a" --output-incremental=no \
  --strip-ir --strip-metadata --experimental --trim="${JULIA_TRIM_MODE:-safe}" \
  "$BUILDSCRIPT" "$PWD/zig/trim_demo.jl" --output-exe true > "$OUT/compile.log" 2>&1 || {
    tail -n 30 "$OUT/compile.log"
    exit 1
  }

echo "==> Linking standalone trim_demo executable via zig-glibc-cc"
"$CC" -o "$OUT/trim_demo" \
  -Wl,--whole-archive "$OUT/trim_demo-o.a" -Wl,--no-whole-archive \
  -Wl,--export-dynamic \
  -L"$JULIA_ROOT/lib" -L"$JULIA_ROOT/lib/julia" \
  -Wl,-rpath,"$JULIA_ROOT/lib:$JULIA_ROOT/lib/julia:$GLIBC_LIB" \
  -ljulia -ljulia-internal -lm -ldl -lpthread

patchelf --set-interpreter "$GLIBC_LOADER" "$OUT/trim_demo"
ls -lh "$OUT/trim_demo-o.a" "$OUT/trim_demo"

echo "==> Running trimmed AOT executable"
python3 -B - "$OUT/trim_demo" <<'PY'
import os, subprocess, sys, time
exe = sys.argv[1]
env = {k: v for k, v in os.environ.items() if k not in ("LD_PRELOAD", "LD_LIBRARY_PATH")}
t0 = time.perf_counter()
proc = subprocess.run([exe], env=env, capture_output=True, text=True, check=True)
ms = (time.perf_counter() - t0) * 1000.0
print(proc.stdout.strip(), f"elapsed_ms={ms:.2f}")
PY
