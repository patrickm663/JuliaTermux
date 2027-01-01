#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

ZIG="${ZIG:-$(command -v zig || true)}"
if [[ -z "$ZIG" && -x "$HOME/.zvm/bin/zig" ]]; then
  ZIG="$HOME/.zvm/bin/zig"
fi
if [[ -z "$ZIG" ]]; then
  echo "Error: zig not found on PATH or at ~/.zvm/bin/zig" >&2
  exit 1
fi

OUT="${1:-$HOME/.local/lib/libtermux_fast_csv.so}"
mkdir -p "$(dirname "$OUT")"
TMP="${OUT}.tmp.$$"
trap 'rm -f "$TMP"' EXIT

"$ZIG" build-lib -dynamic -O ReleaseFast -fstrip \
  -target aarch64-linux-gnu.2.28 -mcpu=cortex_a76 \
  -lc --name termux_fast_csv -femit-bin="$TMP" zig/fast_csv.zig

chmod 0755 "$TMP"
mv "$TMP" "$OUT"
echo "Built $OUT ($("$ZIG" version))"
