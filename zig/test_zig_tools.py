"""Tests for FastCSV, zig-glibc-cc / zig-glibc-c++, and optional --trim=safe AOT demo."""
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
ZIG_DIR = ROOT / "zig"
JULIA = Path.home() / ".local" / "bin" / "julia"
FAST_CSV_SO = Path.home() / ".local" / "lib" / "libtermux_fast_csv.so"


def _find_zig() -> str | None:
    zig = shutil.which("zig")
    if zig:
        return zig
    candidate = Path.home() / ".zvm" / "bin" / "zig"
    return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None


ZIG = _find_zig()


@unittest.skipUnless(ZIG is not None, "zig not installed")
class ZigToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        src = ZIG_DIR / "fast_csv.zig"
        if not FAST_CSV_SO.is_file() or FAST_CSV_SO.stat().st_mtime < src.stat().st_mtime:
            subprocess.run(["bash", str(ZIG_DIR / "build.sh"), str(FAST_CSV_SO)], check=True)

    def test_zig_glibc_cc_and_cxx_wrappers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c_src = Path(tmp) / "add.c"
            c_so = Path(tmp) / "libadd.so"
            c_src.write_text("double add_mul(double a, double b) { return (a + b) * 2.0; }\n", encoding="utf-8")
            subprocess.run(
                [str(ZIG_DIR / "zig-glibc-cc"), "-O2", "-shared", "-fPIC", str(c_src), "-o", str(c_so)],
                check=True,
            )

            cpp_src = Path(tmp) / "scale.cpp"
            cpp_so = Path(tmp) / "libscale.so"
            cpp_src.write_text(
                'extern "C" double cpp_scale(double x) { auto f = [](double v) { return v * 3.5; }; return f(x); }\n',
                encoding="utf-8",
            )
            subprocess.run(
                [str(ZIG_DIR / "zig-glibc-c++"), "-O2", "-shared", "-fPIC", str(cpp_src), "-o", str(cpp_so)],
                check=True,
            )

            code = (
                f'using Libdl; '
                f'hc = dlopen("{c_so}"); '
                'fc = dlsym(hc, :add_mul); '
                'r1 = ccall(fc, Float64, (Float64, Float64), 3.0, 4.0); '
                f'hp = dlopen("{cpp_so}"); '
                'fp = dlsym(hp, :cpp_scale); '
                'r2 = ccall(fp, Float64, (Float64,), 2.0); '
                'println(r1, ",", r2); dlclose(hc); dlclose(hp)'
            )
            proc = subprocess.run(
                [str(JULIA), "--startup-file=no", "--compile=min", "-e", code],
                capture_output=True, text=True, timeout=60, check=True,
            )
            self.assertEqual(proc.stdout.strip(), "14.0,7.0")

    def test_fast_csv_edge_cases_and_exactness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "edge.csv"
            p.write_bytes(b"a; b; c\r\n1.5; 2.5e-3; NA\r\n-4; nan; 3.25\r\n\r\n")
            ragged = Path(tmp) / "ragged.csv"
            ragged.write_text("a,b\n1,2\n3\n", encoding="utf-8")

            code = (
                f'include("{ZIG_DIR / "FastCSV.jl"}"); '
                f'mat, names = FastCSV.read_matrix("{p}"; delim=\';\', header=true); '
                '@assert names == ["a", "b", "c"]; '
                '@assert size(mat) == (2, 3); '
                '@assert mat[1, 1] == 1.5 && mat[1, 2] == 2.5e-3 && isnan(mat[1, 3]); '
                '@assert mat[2, 1] == -4.0 && isnan(mat[2, 2]) && mat[2, 3] == 3.25; '
                f'cols = FastCSV.read_columns("{p}"; delim=\';\', header=true); '
                '@assert cols["a"] == [1.5, -4.0]; '
                f'bad = try FastCSV.read_matrix("{ragged}"); false catch e; occursin("ragged", sprint(showerror, e)) end; '
                '@assert bad; println("ok")'
            )
            proc = subprocess.run(
                [str(JULIA), "--startup-file=no", "--compile=min", "-e", code],
                capture_output=True, text=True, timeout=60, check=True,
            )
            self.assertEqual(proc.stdout.strip(), "ok")

    def test_zig_glibc_cc_embeds_libjulia(self) -> None:
        prefix = os.environ.get("PREFIX", "/data/data/com.termux/files/usr")
        glibc_lib = f"{prefix}/glibc/lib"
        glibc_loader = f"{glibc_lib}/ld-linux-aarch64.so.1"
        julia_roots = sorted((Path.home() / ".local" / "opt").glob("julia-*"))
        self.assertTrue(julia_roots, "No Julia installation under ~/.local/opt")
        julia_root = julia_roots[-1]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "embed.c"
            exe = Path(tmp) / "embed"
            src.write_text(
                "#include <julia.h>\n"
                "int main(void) {\n"
                "    jl_init();\n"
                '    jl_eval_string("println(round(exp(-1.4); digits=6))");\n'
                "    jl_atexit_hook(0);\n"
                "    return 0;\n"
                "}\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    str(ZIG_DIR / "zig-glibc-cc"), "-O2", "-Wno-nullability-completeness",
                    f"-I{julia_root / 'include' / 'julia'}", str(src),
                    f"-L{julia_root / 'lib'}", f"-L{julia_root / 'lib' / 'julia'}",
                    f"-Wl,-rpath,{julia_root / 'lib'}:{julia_root / 'lib' / 'julia'}:{glibc_lib}",
                    "-ljulia", "-o", str(exe),
                ],
                check=True,
            )
            subprocess.run(["patchelf", "--set-interpreter", glibc_loader, str(exe)], check=True)
            env = {k: v for k, v in os.environ.items() if k not in ("LD_PRELOAD", "LD_LIBRARY_PATH")}
            proc = subprocess.run([str(exe)], env=env, capture_output=True, text=True, timeout=60, check=True)
            self.assertEqual(proc.stdout.strip(), "0.246597")

    @unittest.skipUnless(os.environ.get("JULIA_RUN_TRIM_TEST") == "1", "set JULIA_RUN_TRIM_TEST=1 to run AOT trim demo")
    def test_trim_safe_aot_demo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                ["bash", str(ZIG_DIR / "build_trim_demo.sh"), tmp],
                cwd=ROOT, capture_output=True, text=True, timeout=300, check=True,
            )
            self.assertIn("rk4_decay=", proc.stdout)


if __name__ == "__main__":
    unittest.main()
