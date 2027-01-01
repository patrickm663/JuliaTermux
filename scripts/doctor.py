#!/usr/bin/env python3
"""Health check for Termux Julia defaults, ~/.agents patches, LuxLib, and runtime state."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
AGENTS = Path.home() / ".agents"
PATCHES_ROOT = ROOT / "patches" / "agent-skills"
WRAPPER = Path.home() / ".local" / "bin" / "julia"
HOME_UPDATER = Path.home() / "update-julia.sh"
REPO_UPDATER = ROOT / "launcher" / "update-julia.sh"
DEFAULTS_FILE = ROOT / "launcher" / "defaults.sh"

FAILS = 0
WARNS = 0


def report(level: str, label: str, detail: str = "") -> None:
    global FAILS, WARNS
    if level == "FAIL":
        FAILS += 1
    elif level == "WARN":
        WARNS += 1
    suffix = f" — {detail}" if detail else ""
    print(f"[{level}] {label}{suffix}")


def check_launcher() -> None:
    if not WRAPPER.is_file() or not os.access(WRAPPER, os.X_OK):
        report("FAIL", "julia wrapper", f"missing or not executable: {WRAPPER}")
        return
    defaults = DEFAULTS_FILE.read_text(encoding="utf-8")
    wrapper_text = WRAPPER.read_text(encoding="utf-8")
    if defaults in wrapper_text:
        report("OK", "julia wrapper defaults", str(WRAPPER))
    else:
        report("FAIL", "julia wrapper defaults", "does not match launcher/defaults.sh (run launcher/configure.py apply)")

    if not HOME_UPDATER.is_file():
        report("WARN", "home update-julia.sh", f"not found at {HOME_UPDATER}")
    elif HOME_UPDATER.read_bytes() == REPO_UPDATER.read_bytes():
        report("OK", "update-julia.sh sync", "repo matches ~/update-julia.sh")
    else:
        report("WARN", "update-julia.sh sync", "differs from ~/update-julia.sh")


def check_agent_patches() -> None:
    patches = sorted(PATCHES_ROOT.glob("*.patch"))
    if not patches:
        report("FAIL", "agent-skills patches", f"none found in {PATCHES_ROOT}")
        return
    if not (AGENTS / ".git").exists():
        report("WARN", "agent-skills repo", f"not found at {AGENTS}")
        return
    for patch in patches:
        rev = subprocess.run(
            ["git", "-C", str(AGENTS), "apply", "--reverse", "--check", str(patch)],
            capture_output=True, text=True, check=False,
        )
        if rev.returncode == 0:
            report("OK", f"patch {patch.name}", "applied in ~/.agents")
        else:
            fwd = subprocess.run(
                ["git", "-C", str(AGENTS), "apply", "--check", str(patch)],
                capture_output=True, text=True, check=False,
            )
            if fwd.returncode == 0:
                report("FAIL", f"patch {patch.name}", "not applied (run scripts/apply_agent_skills.py apply)")
            else:
                report("FAIL", f"patch {patch.name}", "conflict against ~/.agents")


def check_luxlib() -> None:
    dev_dir = Path.home() / ".julia" / "dev"
    copies = sorted(dev_dir.glob("LuxLib*")) if dev_dir.is_dir() else []
    if not copies:
        report("WARN", "LuxLib dev copy", f"none under {dev_dir}")
        return
    call_re = re.compile(r"\bSys\s*\.\s*cpu_info\s*\(")
    guarded_re = re.compile(r"const\s+CPU_MODEL\s*=\s*try\b.*?catch\b.*?\"unknown\".*?end", re.DOTALL)
    for copy in copies:
        src_dir = copy / "src"
        if not src_dir.is_dir():
            report("WARN", f"LuxLib {copy.name}", "missing src/")
            continue
        unguarded = []
        for jl in src_dir.rglob("*.jl"):
            text = jl.read_text(encoding="utf-8", errors="replace")
            if call_re.search(text) and not guarded_re.search(text):
                unguarded.append(str(jl.relative_to(copy)))
        if unguarded:
            report("FAIL", f"LuxLib {copy.name}", f"unguarded Sys.cpu_info in {', '.join(unguarded)}")
        else:
            report("OK", f"LuxLib {copy.name}", "CPU fallback guarded or absent")


def _read_meminfo_mib() -> dict[str, float]:
    out: dict[str, float] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(":"):
                out[parts[0][:-1]] = int(parts[1]) / 1024.0
    except OSError:
        pass
    return out


def check_system_and_locks(fix_stale_locks: bool) -> None:
    mem = _read_meminfo_mib()
    if mem:
        avail = mem.get("MemAvailable", 0.0)
        total = mem.get("MemTotal", 0.0)
        swap_free = mem.get("SwapFree", 0.0)
        swap_total = mem.get("SwapTotal", 0.0)
        level = "OK" if avail >= 1024.0 else "WARN"
        report(
            level,
            "memory",
            f"MemAvailable {avail:.0f}/{total:.0f} MiB, SwapFree {swap_free:.0f}/{swap_total:.0f} MiB",
        )
    try:
        status = Path("/proc/self/status").read_text(encoding="utf-8")
        m = re.search(r"^Cpus_allowed_list:\s*(\S+)", status, re.MULTILINE)
        mask = m.group(1) if m else "unknown"
        report("OK", "CPU affinity", f"Cpus_allowed_list={mask}")
    except OSError:
        report("WARN", "CPU affinity", "unreadable /proc/self/status")

    lock_dir = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()) / "termux-wake-lock.pids"
    if not lock_dir.is_dir():
        report("OK", "wake-lock pids", "none")
        return
    live = 0
    stale: list[Path] = []
    for entry in sorted(lock_dir.iterdir()):
        if entry.name.isdecimal() and Path("/proc", entry.name).exists():
            live += 1
        else:
            stale.append(entry)
    if stale and fix_stale_locks:
        for entry in stale:
            entry.unlink(missing_ok=True)
        report("OK", "wake-lock pids", f"live={live}, cleaned {len(stale)} stale entry(ies)")
    elif stale:
        report("WARN", "wake-lock pids", f"live={live}, stale={len(stale)} (use --fix-stale-locks)")
    else:
        report("OK", "wake-lock pids", f"live={live}, stale=0")


def check_shared_daemon() -> None:
    daemon_dir = Path.home() / ".cache" / "julia-mcp"
    socks = sorted(daemon_dir.glob("d-*.sock")) if daemon_dir.is_dir() else []
    if not socks:
        report("OK", "shared MCP daemon", "none (starts on demand)")
        return
    probe_bin = Path.home() / ".local" / "bin" / "julia-daemon-probe"
    if probe_bin.is_file() and os.access(probe_bin, os.X_OK):
        res = subprocess.run(
            [str(probe_bin)],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            report("OK", "shared MCP daemon", res.stdout.strip())
            return
    mcp_script = AGENTS / "julia-sciml" / "scripts" / "julia_mcp_server.py"
    if not mcp_script.is_file():
        report("WARN", "shared MCP daemon", f"{len(socks)} socket(s) present, script missing")
        return
    res = subprocess.run(
        [sys.executable, "-B", str(mcp_script), "--daemon-status"],
        capture_output=True, text=True, timeout=5, check=False,
    )
    if res.returncode == 0 and res.stdout.strip():
        report("OK", "shared MCP daemon", res.stdout.strip())
    else:
        report("WARN", "shared MCP daemon", f"{len(socks)} socket(s) present, status check failed")


def check_zig_shim() -> None:
    so = Path.home() / ".local" / "lib" / "libtermux_uv_cpuinfo.so"
    if so.is_file():
        report("OK", "Zig uv_cpu_info shim", f"built at {so} (opt-in: JULIA_TERMUX_CPUINFO_SHIM=1)")
    else:
        report("OK", "Zig uv_cpu_info shim", "not built (optional: bash shim/build.sh)")
    probe = Path.home() / ".local" / "bin" / "julia-daemon-probe"
    if probe.is_file():
        report("OK", "Zig daemon probe", f"built at {probe}")
    else:
        report("OK", "Zig daemon probe", "not built (optional: bash zig/build_daemon_probe.sh)")
    mem_so = Path.home() / ".local" / "lib" / "libtermux_mem.so"
    if mem_so.is_file():
        report("OK", "Zig mem probe", f"built at {mem_so}")
    else:
        report("OK", "Zig mem probe", "not built (optional: bash zig/build_mem_probe.sh)")


def check_live_julia() -> None:
    procs: list[tuple[str, float, str]] = []
    for entry in sorted(Path("/proc").iterdir()):
        if not entry.name.isdecimal():
            continue
        try:
            cmd_raw = (entry / "cmdline").read_bytes()
            if not cmd_raw:
                continue
            args = [a.decode("utf-8", errors="replace") for a in cmd_raw.split(b"\x00") if a]
            exe_name = Path(args[0]).name
            if exe_name != "julia":
                continue
            status = (entry / "status").read_text(encoding="utf-8")
            m = re.search(r"^VmRSS:\s*(\d+)\s*kB", status, re.MULTILINE)
            rss_mib = int(m.group(1)) / 1024.0 if m else 0.0
            procs.append((entry.name, rss_mib, " ".join(args[1:])))
        except OSError:
            continue
    if not procs:
        report("OK", "live julia processes", "none")
        return
    total_rss = sum(r for _, r, _ in procs)
    report("OK", "live julia processes", f"count={len(procs)}, total VmRSS={total_rss:.0f} MiB")
    for pid, rss, cmdline in procs:
        if "worker.jl" in cmdline:
            report("WARN", f"jwarm worker pid={pid}", f"VmRSS={rss:.0f} MiB — {cmdline[:90]}")
        else:
            report("OK", f"julia pid={pid}", f"VmRSS={rss:.0f} MiB — {cmdline[:90]}")


def check_depot(measure_size: bool) -> None:
    depot = Path.home() / ".julia"
    compiled = depot / "compiled"
    if compiled.is_dir():
        versions = sorted(p.name for p in compiled.iterdir() if p.is_dir())
        active = "v1.13"
        stale = [v for v in versions if v != active]
        active_count = sum(1 for _ in (compiled / active).iterdir()) if (compiled / active).is_dir() else 0
        if stale:
            report("WARN", "compiled caches", f"active {active} ({active_count} pkgs); stale: {', '.join(stale)}")
        else:
            report("OK", "compiled caches", f"{active} ({active_count} pkgs), no stale minor dirs")
    if measure_size and depot.is_dir():
        res = subprocess.run(["du", "-sm", str(depot)], capture_output=True, text=True, timeout=60, check=False)
        if res.returncode == 0 and res.stdout.strip():
            size_mib = int(res.stdout.split()[0])
            size_gib = size_mib / 1024.0
            level = "WARN" if size_gib > 4.0 else "OK"
            hint = " (consider running quiet_pkg.jl gc)" if size_gib > 4.0 else ""
            report(level, "julia depot size", f"{size_gib:.2f} GiB at {depot}{hint}")
        else:
            report("WARN", "julia depot size", "du failed")

        for sub in ("compiled", "artifacts", "packages"):
            sub_dir = depot / sub
            if not sub_dir.is_dir():
                continue
            sr = subprocess.run(["du", "-sm", str(sub_dir)], capture_output=True, text=True, timeout=60, check=False)
            if sr.returncode == 0 and sr.stdout.strip():
                mib = int(sr.stdout.split()[0])
                report("OK", f"depot {sub}", f"{mib} MiB")

        for label, target in (("artifacts", depot / "artifacts"), ("compiled/v1.13", depot / "compiled" / "v1.13")):
            if not target.is_dir():
                continue
            children = [p for p in target.iterdir() if p.is_dir()]
            if not children:
                continue
            dr = subprocess.run(
                ["du", "-sm", *map(str, children)],
                capture_output=True, text=True, timeout=60, check=False,
            )
            if dr.returncode == 0 and dr.stdout.strip():
                entries = []
                for line in dr.stdout.splitlines():
                    parts = line.split("\t", 1)
                    if len(parts) == 2 and parts[0].strip().isdigit():
                        entries.append((int(parts[0].strip()), Path(parts[1]).name))
                entries.sort(reverse=True)
                top = ", ".join(f"{name[:16]}={mib}M" for mib, name in entries[:5])
                if top:
                    report("OK", f"top {label}", top)

        research_dir = Path.home() / "research"
        if research_dir.is_dir():
            manifests = sorted(
                list(research_dir.glob("*/Manifest.toml"))
                + list(research_dir.glob("*/*/Manifest.toml"))
            )
            report("OK", "reusable local manifests", f"{len(manifests)} under {research_dir}")


def probe_julia() -> None:
    if not WRAPPER.is_file():
        report("FAIL", "julia probe", "wrapper missing")
        return
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in (
            "JULIA_NUM_THREADS",
            "JULIA_NUM_PRECOMPILE_TASKS",
            "OPENBLAS_NUM_THREADS",
            "JULIA_IMAGE_THREADS",
            "JULIA_HEAP_SIZE_HINT",
            "MALLOC_ARENA_MAX",
            "JULIA_GC_THREADS",
        )
    }
    code = (
        "using LinearAlgebra; "
        "opts = Base.JLOptions(); "
        'println(join((VERSION, Threads.nthreads(), BLAS.get_num_threads(), '
        'get(ENV, "JULIA_IMAGE_THREADS", "unset"), '
        'get(ENV, "JULIA_NUM_PRECOMPILE_TASKS", "unset"), '
        'get(ENV, "MALLOC_ARENA_MAX", "unset"), '
        'opts.nmarkthreads, opts.nsweepthreads, '
        'Int(opts.heap_size_hint ÷ (1024^2)), '
        'Base.find_package("Revise") !== nothing), "|"))'
    )
    has_wake = bool(shutil.which("termux-wake-lock") and shutil.which("termux-wake-unlock"))
    if has_wake:
        subprocess.run(["termux-wake-lock"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    try:
        res = subprocess.run(
            [str(WRAPPER), "--startup-file=no", "-e", code],
            env=env, capture_output=True, text=True, timeout=60, check=False,
        )
    finally:
        if has_wake:
            subprocess.run(["termux-wake-unlock"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if res.returncode != 0:
        report("FAIL", "julia probe", res.stderr.strip()[-200:])
        return
    line = res.stdout.strip().splitlines()[-1]
    ver, threads, blas, img, pre, arena, nmark, nsweep, heap, revise = line.split("|")
    expected = ("2", "1", "1", "1", "2", "2", "0", "1500")
    actual = (threads, blas, img, pre, arena, nmark, nsweep, heap)
    detail = (
        f"Julia={ver} threads={threads} blas={blas} img={img} precompile={pre} "
        f"arena={arena} gc={nmark},{nsweep} heap={heap}MiB revise={revise}"
    )
    report("OK" if actual == expected else "FAIL", "julia probe", detail)
    if revise != "true":
        report("WARN", "Revise.jl", "not installed in default environment (optional for warm MCP sessions)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-julia", action="store_true", help="launch one cold Julia check")
    parser.add_argument("--check-depot", action="store_true", help="measure ~/.julia size with du")
    parser.add_argument("--fix-stale-locks", action="store_true", help="remove dead wake-lock PID files")
    args = parser.parse_args()

    check_launcher()
    check_agent_patches()
    check_luxlib()
    check_depot(measure_size=args.check_depot)
    check_system_and_locks(fix_stale_locks=args.fix_stale_locks)
    check_shared_daemon()
    check_zig_shim()
    check_live_julia()
    if args.probe_julia:
        probe_julia()

    print(f"Summary: {FAILS} fail(s), {WARNS} warning(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
