"""Tests for the opt-in Zig glibc uv_cpu_info shim and aarch64-linux-gnu ccall."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
JULIA = Path.home() / ".local" / "bin" / "julia"
BUILD_SH = ROOT / "shim" / "build.sh"
DEFAULT_SO = Path.home() / ".local" / "lib" / "libtermux_uv_cpuinfo.so"


def _find_zig() -> str | None:
    zig = shutil.which("zig")
    if zig:
        return zig
    candidate = Path.home() / ".zvm" / "bin" / "zig"
    return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None


ZIG = _find_zig()


@unittest.skipUnless(ZIG is not None, "zig not installed")
class ZigShimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        src = ROOT / "shim" / "uv_cpu_info.zig"
        if not DEFAULT_SO.is_file() or DEFAULT_SO.stat().st_mtime < src.stat().st_mtime:
            subprocess.run(["bash", str(BUILD_SH), str(DEFAULT_SO)], check=True)

    def test_default_disabled_preserves_eacces(self) -> None:
        env = dict(os.environ)
        env.pop("JULIA_TERMUX_CPUINFO_SHIM", None)
        proc = subprocess.run(
            [
                str(JULIA),
                "--startup-file=no",
                "--compile=min",
                "-e",
                'include("luxlib/cpu.jl"); r = cpu_report(); println(r.per_core)',
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        self.assertEqual(proc.stdout.strip(), "permission_denied")

    def test_opt_in_shim_fixes_sys_cpu_info_and_frees_cleanly(self) -> None:
        env = dict(os.environ, JULIA_TERMUX_CPUINFO_SHIM="1")
        code = (
            'include("luxlib/cpu.jl"); '
            'stat_txt = read("/proc/stat", String); '
            '@assert occursin("cpu0 0 0 0", stat_txt); '
            'cpus = Sys.cpu_info(); '
            '@assert length(cpus) == Sys.CPU_THREADS; '
            '@assert !isempty(cpus[1].model); '
            '@assert all(c -> getfield(c, Symbol("cpu_times!user")) == 0 && getfield(c, Symbol("cpu_times!idle")) == 0, cpus); '
            'for _ in 1:100; Sys.cpu_info(); end; '
            'r = cpu_report(); '
            '@assert r.per_core == length(cpus); '
            'println(length(cpus), "|", cpus[1].model, "|", cpus[1].speed, "|", '
            'cpus[end].model, "|", cpus[end].speed, "|", r.per_core)'
        )
        proc = subprocess.run(
            [str(JULIA), "--startup-file=no", "--compile=min", "-e", code],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        parts = proc.stdout.strip().split("|")
        self.assertEqual(len(parts), 6, proc.stdout)
        count, m0, s0, m_last, s_last, per_core = parts
        self.assertEqual(int(count), 8)
        self.assertEqual(int(per_core), 8)
        self.assertGreater(int(s0), 0)
        self.assertGreater(int(s_last), 0)

    def test_zig_glibc_ccall_kernel(self) -> None:
        assert ZIG is not None
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "kern.zig"
            so = Path(tmp) / "libkern.so"
            src.write_text(
                "export fn dot_f64(a: [*]const f64, b: [*]const f64, n: usize) callconv(.c) f64 {\n"
                "    var acc: f64 = 0.0;\n"
                "    var i: usize = 0;\n"
                "    while (i < n) : (i += 1) acc += a[i] * b[i];\n"
                "    return acc;\n"
                "}\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    ZIG, "build-lib", "-dynamic", "-O", "ReleaseFast",
                    "-target", "aarch64-linux-gnu.2.28", "-mcpu=cortex_a76",
                    "--name", "kern", f"-femit-bin={so}", str(src),
                ],
                check=True,
            )
            code = (
                f'using Libdl; h = dlopen("{so}"); '
                'f = dlsym(h, :dot_f64); '
                'a = [1.0, 2.0, 3.0, 4.0]; b = [10.0, 20.0, 30.0, 40.0]; '
                'println(ccall(f, Float64, (Ptr{Float64}, Ptr{Float64}, Csize_t), a, b, length(a))); '
                'dlclose(h)'
            )
            proc = subprocess.run(
                [str(JULIA), "--startup-file=no", "--compile=min", "-e", code],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
            self.assertEqual(float(proc.stdout.strip()), 300.0)


if __name__ == "__main__":
    unittest.main()
