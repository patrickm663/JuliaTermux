#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
if [[ ! -s "$root/build/sciml.so" || ! -f "$root/build/inputs.sha256" ]] ||
   ! (cd "$root" && sha256sum --check --status build/inputs.sha256); then
    echo "Missing or outdated SciML image. Run bash $root/sysimage/build.sh first." >&2
    exit 1
fi
exec "$HOME/.local/bin/julia" --project="$root" -J"$root/build/sciml.so" "$@"
