#!/data/data/com.termux/files/usr/bin/env bash
set -euo pipefail

VERSIONS_URL="https://julialang-s3.julialang.org/bin/versions.json"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
GLIBC_LIB="$PREFIX/glibc/lib"
CA_CERT="$PREFIX/etc/tls/cert.pem"
OPT_DIR="$HOME/.local/opt"
BIN_DIR="$HOME/.local/bin"
WRAPPER_PATH="$BIN_DIR/julia"

REQUESTED_VERSION=""
CHECK_ONLY=0
KEEP_OLD=0
FORCE=0
STAGING_DIR=""

usage() {
  cat <<'EOF'
Usage: ~/update-julia.sh [OPTIONS] [VERSION]
       update-julia.sh [OPTIONS] [VERSION]

Update or install official Julia binaries on Termux (glibc + patchelf).

Options:
  --version <X.Y.Z>   Install or switch to a specific Julia version
  --check             Check installed version against target version without modifying anything
  --keep-old          Keep older ~/.local/opt/julia-* installations after updating
  --force             Re-download and reinstall even if already on the target version
  -h, --help          Show this help message

Examples:
  ~/update-julia.sh                  # Update to the latest stable Julia release
  ~/update-julia.sh --check          # Check if a newer stable release is available
  ~/update-julia.sh --keep-old       # Update and retain previous Julia versions
  ~/update-julia.sh --version 1.13.6 # Install or switch to Julia 1.13.6
EOF
}

cleanup() {
  if [[ -n "$STAGING_DIR" && -d "$STAGING_DIR" ]]; then
    rm -rf "$STAGING_DIR"
  fi
}
trap cleanup EXIT

die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

log() {
  printf '[update-julia] %s\n' "$*"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)
      [[ $# -ge 2 ]] || die "--version requires a version argument (e.g. 1.13.6)"
      REQUESTED_VERSION="$2"
      shift 2
      ;;
    --check)
      CHECK_ONLY=1
      shift
      ;;
    --keep-old)
      KEEP_OLD=1
      shift
      ;;
    --force)
      FORCE=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      die "Unknown option: $1 (use --help for usage)"
      ;;
    *)
      if [[ -n "$REQUESTED_VERSION" ]]; then
        die "Unexpected extra argument: $1"
      fi
      REQUESTED_VERSION="$1"
      shift
      ;;
  esac
done

# Preflight checks
TERMUX_PREREQ_HINT="On Termux, run: pkg update && pkg install -y glibc-repo && pkg install -y glibc-runner patchelf curl tar python util-linux git"
for cmd in curl tar sha256sum patchelf python3; do
  command -v "$cmd" >/dev/null 2>&1 || die "Required command not found: $cmd ($TERMUX_PREREQ_HINT)"
done

MACHINE="$(uname -m)"
case "$MACHINE" in
  aarch64)
    JULIA_ARCH="aarch64"
    JULIA_TRIPLET="aarch64-linux-gnu"
    GLIBC_LOADER="$GLIBC_LIB/ld-linux-aarch64.so.1"
    ;;
  x86_64)
    JULIA_ARCH="x86_64"
    JULIA_TRIPLET="x86_64-linux-gnu"
    GLIBC_LOADER="$GLIBC_LIB/ld-linux-x86-64.so.2"
    ;;
  *)
    die "Unsupported architecture: $MACHINE"
    ;;
esac

[[ -d "$GLIBC_LIB" ]] || die "Termux glibc library directory not found: $GLIBC_LIB ($TERMUX_PREREQ_HINT)"
[[ -x "$GLIBC_LOADER" ]] || die "Termux glibc loader not found or not executable: $GLIBC_LOADER ($TERMUX_PREREQ_HINT)"

# Fetch release metadata
log "Fetching Julia release metadata..."
METADATA="$(
  curl -fsSL "$VERSIONS_URL" | python3 -c '
import json, re, sys

arch, triplet, requested = sys.argv[1], sys.argv[2], sys.argv[3]
data = json.load(sys.stdin)

def find_file(info):
    for f in info.get("files", []):
        if (
            f.get("os") == "linux"
            and f.get("arch") == arch
            and f.get("triplet") == triplet
            and f.get("kind") == "archive"
            and f.get("extension") == "tar.gz"
        ):
            return f
    return None

def semver_key(ver):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(.*)$", ver)
    if not m:
        return (-1, -1, -1, "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4))

if requested:
    info = data.get(requested)
    if not info:
        sys.stderr.write(f"Version {requested!r} not found in versions.json\n")
        sys.exit(1)
    f = find_file(info)
    if not f:
        sys.stderr.write(f"No {triplet} tar.gz archive found for Julia {requested}\n")
        sys.exit(1)
    target_ver = requested
    target_file = f
else:
    candidates = []
    for ver, info in data.items():
        if not info.get("stable"):
            continue
        f = find_file(info)
        if f:
            candidates.append((semver_key(ver), ver, f))
    if not candidates:
        sys.stderr.write(f"No stable {triplet} tar.gz releases found in versions.json\n")
        sys.exit(1)
    candidates.sort(key=lambda x: x[0])
    _, target_ver, target_file = candidates[-1]

url = target_file.get("url", "")
sha256 = target_file.get("sha256", "")
if not url or not sha256:
    sys.stderr.write(f"Incomplete metadata for Julia {target_ver}\n")
    sys.exit(1)

print(f"{target_ver}\t{url}\t{sha256}")
' "$JULIA_ARCH" "$JULIA_TRIPLET" "$REQUESTED_VERSION"
)"

IFS=$'\t' read -r TARGET_VERSION DOWNLOAD_URL EXPECTED_SHA256 <<< "$METADATA"
[[ -n "$TARGET_VERSION" && -n "$DOWNLOAD_URL" && -n "$EXPECTED_SHA256" ]] || die "Failed to parse release metadata"

# Detect currently installed version
CURRENT_VERSION=""
if [[ -x "$WRAPPER_PATH" ]]; then
  if raw_ver="$("$WRAPPER_PATH" --version 2>/dev/null)"; then
    CURRENT_VERSION="$(printf '%s\n' "$raw_ver" | sed -n 's/^julia version //p')"
  fi
fi

TARGET_DIR="$OPT_DIR/julia-$TARGET_VERSION"

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  printf 'Installed: %s\n' "${CURRENT_VERSION:-none}"
  printf 'Target:    %s\n' "$TARGET_VERSION"
  if [[ "$CURRENT_VERSION" == "$TARGET_VERSION" && -x "$TARGET_DIR/bin/julia" ]]; then
    printf 'Status:    Up to date\n'
  else
    printf 'Status:    Update available\n'
  fi
  exit 0
fi

if [[ "$FORCE" -eq 0 && "$CURRENT_VERSION" == "$TARGET_VERSION" && -x "$TARGET_DIR/bin/julia" ]]; then
  log "Already up to date (Julia $TARGET_VERSION)."
  exit 0
fi

mkdir -p "$OPT_DIR" "$BIN_DIR"

patch_julia_tree() {
  local root="$1"
  local patched=0
  local search_dirs=()
  [[ -d "$root/bin" ]] && search_dirs+=("$root/bin")
  [[ -d "$root/libexec" ]] && search_dirs+=("$root/libexec")
  [[ ${#search_dirs[@]} -gt 0 ]] || die "Expected bin/ or libexec/ not found in $root"

  while IFS= read -r -d '' bin; do
    if ! patchelf --print-interpreter "$bin" >/dev/null 2>&1; then
      continue
    fi
    patchelf --set-interpreter "$GLIBC_LOADER" "$bin"
    local cur_rpath
    cur_rpath="$(patchelf --print-rpath "$bin" 2>/dev/null || true)"
    if [[ ":$cur_rpath:" != *":$GLIBC_LIB:"* ]]; then
      patchelf --set-rpath "${cur_rpath:+$cur_rpath:}$GLIBC_LIB" "$bin"
    fi
    patched=$((patched + 1))
  done < <(find "${search_dirs[@]}" -type f -print0)

  [[ "$patched" -ge 1 ]] || die "No ELF executables were patched under $root"
  log "Patched $patched ELF executable(s) for Termux glibc."
}

if [[ "$FORCE" -eq 0 && -d "$TARGET_DIR" && -x "$TARGET_DIR/bin/julia" ]]; then
  log "Reusing existing installation at $TARGET_DIR"
  patch_julia_tree "$TARGET_DIR"
else
  STAGING_DIR="$(mktemp -d "$OPT_DIR/.julia-staging.XXXXXX")"
  TARBALL="$STAGING_DIR/julia-$TARGET_VERSION.tar.gz"

  log "Downloading Julia $TARGET_VERSION ($JULIA_TRIPLET)..."
  if [[ -t 1 ]]; then
    curl_progress=(--progress-bar)
  else
    curl_progress=(-sS)
  fi
  curl -fL --retry 3 --retry-delay 2 "${curl_progress[@]}" -o "$TARBALL" "$DOWNLOAD_URL"

  log "Verifying SHA-256 checksum..."
  printf '%s  %s\n' "$EXPECTED_SHA256" "$TARBALL" | sha256sum -c -

  log "Extracting archive..."
  tar -xzf "$TARBALL" -C "$STAGING_DIR"

  EXTRACTED_DIR="$STAGING_DIR/julia-$TARGET_VERSION"
  if [[ ! -d "$EXTRACTED_DIR" ]]; then
    EXTRACTED_DIR="$(find "$STAGING_DIR" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
  fi
  [[ -n "$EXTRACTED_DIR" && -x "$EXTRACTED_DIR/bin/julia" ]] || die "Could not locate extracted Julia directory in $STAGING_DIR"

  log "Patching ELF binaries for Termux glibc..."
  patch_julia_tree "$EXTRACTED_DIR"

  log "Pre-testing staged binary..."
  STAGED_VER="$(env -u LD_PRELOAD -u LD_LIBRARY_PATH JULIA_SSL_CA_ROOTS_PATH="$CA_CERT" "$EXTRACTED_DIR/bin/julia" --version)"
  [[ "$STAGED_VER" == "julia version $TARGET_VERSION" ]] || die "Unexpected staged version output: $STAGED_VER"

  if [[ -d "$TARGET_DIR" ]]; then
    mv "$TARGET_DIR" "$STAGING_DIR/replaced-julia-$TARGET_VERSION"
  fi
  mv "$EXTRACTED_DIR" "$TARGET_DIR"
  log "Installed Julia $TARGET_VERSION to $TARGET_DIR"
fi

# Atomically update wrapper script
TMP_WRAPPER="$(mktemp "$BIN_DIR/.julia-wrapper.XXXXXX")"
cat > "$TMP_WRAPPER" <<EOF
#!$PREFIX/bin/sh
# Julia uses glibc. Keep Android's native preload libraries out of its process.
unset LD_PRELOAD LD_LIBRARY_PATH
# Termux defaults. Later Julia command-line options take precedence.
export JULIA_NUM_THREADS="\${JULIA_NUM_THREADS:-2}"
export JULIA_NUM_PRECOMPILE_TASKS="\${JULIA_NUM_PRECOMPILE_TASKS:-1}"
export OPENBLAS_NUM_THREADS="\${OPENBLAS_NUM_THREADS:-1}"
export JULIA_IMAGE_THREADS="\${JULIA_IMAGE_THREADS:-2}"
export MALLOC_ARENA_MAX="\${MALLOC_ARENA_MAX:-2}"
set -- "--heap-size-hint=\${JULIA_HEAP_SIZE_HINT:-1500M}" "--gcthreads=\${JULIA_GC_THREADS:-2,0}" "\$@"
if [ "\${JULIA_TERMUX_CPUINFO_SHIM:-0}" = "1" ] && [ -r "\$HOME/.local/lib/libtermux_uv_cpuinfo.so" ]; then
    export LD_PRELOAD="\$HOME/.local/lib/libtermux_uv_cpuinfo.so"
fi
export JULIA_SSL_CA_ROOTS_PATH="\${JULIA_SSL_CA_ROOTS_PATH:-$CA_CERT}"
exec "\$HOME/.local/opt/julia-$TARGET_VERSION/bin/julia" "\$@"
EOF
chmod 0755 "$TMP_WRAPPER"
mv "$TMP_WRAPPER" "$WRAPPER_PATH"
log "Updated wrapper: $WRAPPER_PATH"

# Post-install verification
log "Verifying installed Julia..."
"$WRAPPER_PATH" --version
"$WRAPPER_PATH" -e 'using Downloads, Pkg; @assert string(VERSION) == ARGS[1]; println("Verified Julia ", VERSION, " (", Sys.MACHINE, ")")' -- "$TARGET_VERSION"

# Prune older Julia versions only after verification succeeds
if [[ "$KEEP_OLD" -eq 0 ]]; then
  shopt -s nullglob
  for dir in "$OPT_DIR"/julia-[0-9]*; do
    [[ -d "$dir" ]] || continue
    base="$(basename "$dir")"
    if [[ "$base" != "julia-$TARGET_VERSION" ]]; then
      log "Removing old installation: $dir"
      rm -rf "$dir"
    fi
  done
  shopt -u nullglob
fi

log "Done! Active Julia is now $TARGET_VERSION."
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    log "Note: $BIN_DIR is not on PATH. Add this to ~/.bashrc or ~/.zshrc:"
    printf '  export PATH="$HOME/.local/bin:$PATH"\n'
    ;;
esac
