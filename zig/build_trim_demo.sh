#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

OUT="${1:-logs/trim-demo}"
mkdir -p "$OUT"

./zig/juliac-termux --exe --trim "${JULIA_TRIM_MODE:-safe}" --keep-archive \
  -o "$OUT/trim_demo" zig/trim_demo.jl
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
