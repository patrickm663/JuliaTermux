"""Tests for zig-glibc-cc/c++, juliac-termux, daemon_probe, and --trim=safe AOT demos."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
ZIG_DIR = ROOT / "zig"
JULIA = Path.home() / ".local" / "bin" / "julia"
PROBE_BIN = Path.home() / ".local" / "bin" / "julia-daemon-probe"
MEM_SO = Path.home() / ".local" / "lib" / "libtermux_mem.so"


def _find_zig() -> str | None:
    zig = shutil.which("zig")
    if zig:
        return zig
    candidate = Path.home() / ".zvm" / "bin" / "zig"
    return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None


ZIG = _find_zig()


@unittest.skipUnless(ZIG is not None, "zig not installed")
class ZigToolsTests(unittest.TestCase):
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

    def test_juliac_termux_help_and_validation(self) -> None:
        cli = ZIG_DIR / "juliac-termux"
        help_proc = subprocess.run([str(cli), "--help"], capture_output=True, text=True, check=True)
        self.assertIn("--exe", help_proc.stdout)
        self.assertIn("--lib", help_proc.stdout)

        bad_proc = subprocess.run(
            [str(cli), "-o", "/tmp/out", "/nonexistent/file.jl"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(bad_proc.returncode, 0)
        self.assertIn("not found", bad_proc.stderr)

    def test_daemon_probe_unix_socket_and_mem(self) -> None:
        src = ZIG_DIR / "daemon_probe.zig"
        if not PROBE_BIN.is_file() or PROBE_BIN.stat().st_mtime < src.stat().st_mtime:
            subprocess.run(["bash", str(ZIG_DIR / "build_daemon_probe.sh"), str(PROBE_BIN)], check=True)

        with tempfile.TemporaryDirectory() as tmp:
            # Empty dir -> empty default output, valid --json and --mem
            empty_out = subprocess.run(
                [str(PROBE_BIN), "--dir", tmp], capture_output=True, text=True, check=True
            )
            self.assertEqual(empty_out.stdout.strip(), "")

            mem_out = subprocess.run(
                [str(PROBE_BIN), "--dir", tmp, "--mem", "--json"],
                capture_output=True, text=True, check=True,
            )
            mem_data = json.loads(mem_out.stdout)
            self.assertEqual(mem_data["alive"], 0)
            self.assertEqual(mem_data["sessions"], 0)
            self.assertGreater(mem_data["mem_total_mib"], 0)

            # Live AF_UNIX mock daemon returning 2 sessions
            sock_path = Path(tmp) / "d-test.sock"
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(sock_path))
            srv.listen(2)
            stop = threading.Event()

            def serve() -> None:
                srv.settimeout(0.2)
                while not stop.is_set():
                    try:
                        conn, _ = srv.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        break
                    with conn:
                        req = conn.recv(1024)
                        if b'"list"' in req:
                            payload = {
                                "ok": True,
                                "sessions": [
                                    {"env_path": "/home/u/research/alpha", "rss_mib": 320.5},
                                    {"env_path": "/home/u/research/beta", "rss_mib": 210.0},
                                ],
                            }
                            conn.sendall((json.dumps(payload) + "\n").encode("utf-8"))

            t = threading.Thread(target=serve, daemon=True)
            t.start()
            try:
                out = subprocess.run(
                    [str(PROBE_BIN), "--dir", tmp], capture_output=True, text=True, check=True
                )
                self.assertEqual(out.stdout.strip(), "2 warm sessions (531 MiB: alpha, beta)")

                jout = subprocess.run(
                    [str(PROBE_BIN), "--dir", tmp, "--json"], capture_output=True, text=True, check=True
                )
                jdata = json.loads(jout.stdout)
                self.assertEqual(jdata["alive"], 1)
                self.assertEqual(jdata["sessions"], 2)
                self.assertAlmostEqual(jdata["rss_mib"], 530.5, places=1)
            finally:
                stop.set()
                srv.close()
                t.join(timeout=2.0)

    def test_mem_probe_mallinfo2_and_smart_trim(self) -> None:
        src = ZIG_DIR / "mem_probe.zig"
        if not MEM_SO.is_file() or MEM_SO.stat().st_mtime < src.stat().st_mtime:
            subprocess.run(["bash", str(ZIG_DIR / "build_mem_probe.sh"), str(MEM_SO)], check=True)
        code = (
            f'using Libdl; h = dlopen("{MEM_SO}"); '
            'rss = Ref{Int64}(0); ar = Ref{UInt64}(0); uo = Ref{UInt64}(0); fo = Ref{UInt64}(0); kc = Ref{UInt64}(0); '
            'rc = ccall(dlsym(h, :termux_mem_stats), Int32, (Ptr{Int64}, Ptr{UInt64}, Ptr{UInt64}, Ptr{UInt64}, Ptr{UInt64}), rss, ar, uo, fo, kc); '
            '@assert rc == 0 && rss[] > 0 && ar[] > 0; '
            'b = Ref{UInt64}(0); a = Ref{UInt64}(0); '
            'r0 = ccall(dlsym(h, :termux_trim_if_fragmented), Int32, (UInt64, Ptr{UInt64}, Ptr{UInt64}), UInt64(10)^12, b, a); '
            '@assert r0 == 0 && b[] == a[]; '
            'r1 = ccall(dlsym(h, :termux_trim_if_fragmented), Int32, (UInt64, Ptr{UInt64}, Ptr{UInt64}), UInt64(0), b, a); '
            '@assert r1 == 1; dlclose(h); println("ok")'
        )
        proc = subprocess.run(
            [str(JULIA), "--startup-file=no", "--compile=min", "-e", code],
            capture_output=True, text=True, timeout=60, check=True,
        )
        self.assertEqual(proc.stdout.strip(), "ok")

    @unittest.skipUnless(os.environ.get("JULIA_RUN_TRIM_TEST") == "1", "set JULIA_RUN_TRIM_TEST=1 to run AOT trim demo")
    def test_trim_safe_aot_demo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                ["bash", str(ZIG_DIR / "build_trim_demo.sh"), tmp],
                cwd=ROOT, capture_output=True, text=True, timeout=300, check=True,
            )
            self.assertIn("rk4_decay=", proc.stdout)

            lib_so = Path(tmp) / "libtrim_demo.so"
            subprocess.run(
                [str(ZIG_DIR / "juliac-termux"), "--lib", "--trim", "safe", "-o", str(lib_so), str(ZIG_DIR / "trim_lib_demo.jl")],
                cwd=ROOT, capture_output=True, text=True, timeout=300, check=True,
            )
            self.assertTrue(lib_so.is_file())
            prefix = os.environ.get("PREFIX", "/data/data/com.termux/files/usr")
            glibc_lib = f"{prefix}/glibc/lib"
            glibc_loader = f"{glibc_lib}/ld-linux-aarch64.so.1"
            c_src = Path(tmp) / "call_lib.c"
            c_exe = Path(tmp) / "call_lib"
            c_src.write_text(
                "#include <math.h>\n"
                "#include <stdint.h>\n"
                "#include <stdio.h>\n"
                "extern double rk4_decay_c(double k, double t_end, int64_t steps);\n"
                "int main(void) {\n"
                "    double v = rk4_decay_c(0.7, 2.0, 2000);\n"
                "    double err = fabs(v - exp(-1.4));\n"
                '    printf("lib_ok=%.15f err=%.3e\\n", v, err);\n'
                "    return (err < 1e-9) ? 0 : 1;\n"
                "}\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    str(ZIG_DIR / "zig-glibc-cc"), "-O2", str(c_src),
                    f"-L{tmp}", f"-Wl,-rpath,{tmp}:{glibc_lib}",
                    "-ltrim_demo", "-lm", "-o", str(c_exe),
                ],
                check=True,
            )
            subprocess.run(["patchelf", "--set-interpreter", glibc_loader, str(c_exe)], check=True)
            env = {k: v for k, v in os.environ.items() if k not in ("LD_PRELOAD", "LD_LIBRARY_PATH")}
            lproc = subprocess.run([str(c_exe)], env=env, capture_output=True, text=True, timeout=60, check=True)
            self.assertIn("lib_ok=", lproc.stdout)


if __name__ == "__main__":
    unittest.main()
