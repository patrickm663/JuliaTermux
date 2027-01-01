#!/data/data/com.termux/files/usr/bin/bash
# cold-gate
set -euo pipefail
cd "$(dirname "$0")/.."
bash launcher/check.sh
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export TMP_WRAPPER="$tmp/launcher" TARGET_VERSION="$(sed -n 's|.*opt/julia-\([^/]*\)/bin/julia.*|\1|p' ~/.local/bin/julia)" CA_CERT="$PREFIX/etc/tls/cert.pem"
sed -n '/^cat > "\$TMP_WRAPPER" <<EOF$/,/^EOF$/p' ~/update-julia.sh | bash -eu
cmp "$TMP_WRAPPER" ~/.local/bin/julia
mkdir -p "$tmp/.local/bin"
cp ~/.local/bin/julia "$tmp/.local/bin/"
cp ~/update-julia.sh "$tmp/"
HOME="$tmp" python3 launcher/configure.py undo
if grep -q '^# Termux defaults' "$tmp/.local/bin/julia"; then exit 1; fi
HOME="$tmp" python3 launcher/configure.py apply
cmp "$tmp/.local/bin/julia" ~/.local/bin/julia
cmp "$tmp/update-julia.sh" ~/update-julia.sh
~/.local/bin/julia --startup-file=no --heap-size-hint=512M --threads=1 --gcthreads=1,0 -e '
    opts = Base.JLOptions()
    @assert opts.heap_size_hint == 512*1024^2
    @assert Threads.nthreads() == 1
    @assert (opts.nmarkthreads, opts.nsweepthreads) == (1, 0)
    include("luxlib/cpu.jl")
    @assert cpu_report(()->[1,2]).per_core == 2
    @assert cpu_report(()->throw(Base.IOError("test",Base.UV_EACCES))).per_core == :permission_denied
    @assert try cpu_report(()->error("unrelated")); false catch e; e isa ErrorException end
    println(cpu_report())
'
