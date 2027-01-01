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

OUT="${1:-$HOME/.local/lib/libtermux_mem.so}"
mkdir -p "$(dirname "$OUT")"
TMP="${OUT}.tmp.$$"
trap 'rm -f "$TMP"' EXIT

TARGET_ARGS=()
if [[ -n "${TERMUX_VERSION:-}" || "${PREFIX:-}" == /data/data/com.termux* ]]; then
  TARGET_ARGS=(-target aarch64-linux-gnu.2.33)
fi

"$ZIG" build-lib -dynamic -O ReleaseSmall -fstrip \
  "${TARGET_ARGS[@]}" -lc --name termux_mem -femit-bin="$TMP" zig/mem_probe.zig

chmod 0755 "$TMP"
mv "$TMP" "$OUT"
echo "Built $OUT ($("$ZIG" version))"
