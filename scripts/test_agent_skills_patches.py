"""Tests for the JuliaTermux patches applied to ~/.agents."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

AGENTS = Path.home() / ".agents"
MCP_PATH = AGENTS / "julia-sciml" / "scripts" / "julia_mcp_server.py"
GUARD_PATH = AGENTS / "julia-sciml" / "scripts" / "guard_bash.py"
QUIET_PKG_PATH = AGENTS / "julia-sciml" / "scripts" / "quiet_pkg.jl"
SESSION_CTX_PATH = AGENTS / "julia-sciml" / "scripts" / "session_context.py"
RUNNER_PATH = AGENTS / "skills" / "sciml-termux-workbench" / "scripts" / "julia-sciml-run.sh"
JULIA_BIN = Path.home() / ".local" / "bin" / "julia"


def _load_mcp():
    spec = importlib.util.spec_from_file_location("julia_mcp_server_test", MCP_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class DummySession:
    def __init__(self, env_dir: str, last_used: float, *, busy: bool = False, alive: bool = True):
        self.env_dir = env_dir
        self.last_used = last_used
        self._busy = busy
        self._alive = alive
        self._trimmed_since_use = False
        self.trim_calls = 0
        self.killed = False
        self.is_temp = False
        self.julia_cmd = None

    def is_alive(self) -> bool:
        return self._alive and not self.killed

    def is_busy(self) -> bool:
        return self._busy

    def rss_mib(self) -> float | None:
        return 123.4

    async def trim_memory(self) -> tuple[float | None, float | None]:
        self.trim_calls += 1
        self._trimmed_since_use = True
        return (200.0, 150.0)

    async def kill(self) -> None:
        self.killed = True
        self._alive = False


class ConfigAndEvictionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mcp = _load_mcp()

    def test_runtime_config_defaults_and_overrides(self) -> None:
        termux = self.mcp.resolve_runtime_config(env={}, is_termux=True)
        self.assertEqual(termux["default_timeout"], 180.0)
        self.assertEqual(termux["max_sessions"], 2)
        self.assertEqual(termux["idle_ttl"], 900.0)
        self.assertEqual(termux["idle_trim_ttl"], 120.0)
        self.assertEqual(termux["trim_rss_mib"], 900.0)
        self.assertEqual(termux["sigint_grace"], 3.0)
        self.assertEqual(termux["heap_size_hint"], "1200M")
        self.assertEqual(termux["opt_level"], "1")
        self.assertTrue(termux["big_cores"])
        self.assertTrue(termux["shared_daemon"])

        arch = self.mcp.resolve_runtime_config(env={}, is_termux=False)
        self.assertEqual(arch["default_timeout"], 60.0)
        self.assertEqual(arch["max_sessions"], 0)
        self.assertEqual(arch["idle_ttl"], 0.0)
        self.assertEqual(arch["idle_trim_ttl"], 0.0)
        self.assertEqual(arch["trim_rss_mib"], 0.0)
        self.assertEqual(arch["sigint_grace"], 3.0)
        self.assertIsNone(arch["heap_size_hint"])
        self.assertIsNone(arch["opt_level"])
        self.assertFalse(arch["big_cores"])
        self.assertFalse(arch["shared_daemon"])

        over = self.mcp.resolve_runtime_config(
            env={
                "JULIA_MCP_DEFAULT_TIMEOUT": "0",
                "JULIA_MCP_MAX_SESSIONS": "0",
                "JULIA_MCP_IDLE_TTL": "120",
                "JULIA_MCP_IDLE_TRIM_TTL": "0",
                "JULIA_MCP_TRIM_RSS_MIB": "0",
                "JULIA_MCP_SIGINT_GRACE": "5",
                "JULIA_MCP_HEAP_SIZE_HINT": "off",
                "JULIA_MCP_OPT_LEVEL": "",
                "JULIA_MCP_BIG_CORES": "0",
                "JULIA_MCP_SHARED_DAEMON": "0",
            },
            is_termux=True,
        )
        self.assertIsNone(over["default_timeout"])
        self.assertEqual(over["max_sessions"], 0)
        self.assertEqual(over["idle_ttl"], 120.0)
        self.assertEqual(over["idle_trim_ttl"], 0.0)
        self.assertEqual(over["trim_rss_mib"], 0.0)
        self.assertEqual(over["sigint_grace"], 5.0)
        self.assertIsNone(over["heap_size_hint"])
        self.assertIsNone(over["opt_level"])
        self.assertFalse(over["big_cores"])
        self.assertFalse(over["shared_daemon"])

        opt_off = self.mcp.resolve_runtime_config(
            env={"JULIA_MCP_OPT_LEVEL": "off"}, is_termux=True
        )
        self.assertIsNone(opt_off["opt_level"])
        opt_flag = self.mcp.resolve_runtime_config(
            env={"JULIA_MCP_OPT_LEVEL": "-O2"}, is_termux=False
        )
        self.assertEqual(opt_flag["opt_level"], "2")

        with self.assertRaises(ValueError):
            self.mcp.resolve_runtime_config(
                env={"JULIA_MCP_OPT_LEVEL": "9"}, is_termux=True
            )

    def test_lru_eviction_skips_busy_sessions(self) -> None:
        async def run() -> None:
            mgr = self.mcp.SessionManager(max_sessions=2, idle_ttl=0.0, is_termux=True)
            now = time.monotonic()
            busy_old = DummySession("/busy", now - 300, busy=True)
            idle_mid = DummySession("/idle", now - 100, busy=False)
            mgr._sessions = {"/busy": busy_old, "/idle": idle_mid}

            evicted = await mgr._evict_lru_if_needed("/new")
            self.assertEqual(evicted, ["/idle"])
            self.assertFalse(busy_old.killed)
            self.assertTrue(idle_mid.killed)
            self.assertEqual(list(mgr._sessions.keys()), ["/busy"])

        asyncio.run(run())

    def test_idle_ttl_reaper(self) -> None:
        async def run() -> None:
            mgr = self.mcp.SessionManager(max_sessions=0, idle_ttl=60.0, is_termux=True)
            now = time.monotonic()
            stale_idle = DummySession("/stale", now - 120, busy=False)
            stale_busy = DummySession("/busy", now - 120, busy=True)
            fresh = DummySession("/fresh", now - 10, busy=False)
            dead = DummySession("/dead", now - 1, alive=False)
            mgr._sessions = {
                "/stale": stale_idle,
                "/busy": stale_busy,
                "/fresh": fresh,
                "/dead": dead,
            }

            evicted = await mgr.reap_idle()
            self.assertEqual(set(evicted), {"/stale", "/dead"})
            self.assertTrue(stale_idle.killed)
            self.assertFalse(stale_busy.killed)
            self.assertFalse(fresh.killed)
            self.assertEqual(set(mgr._sessions.keys()), {"/busy", "/fresh"})

        asyncio.run(run())

    def test_idle_trim_runs_once_without_resetting_ttl(self) -> None:
        async def run() -> None:
            mgr = self.mcp.SessionManager(
                max_sessions=0, idle_ttl=300.0, idle_trim_ttl=60.0, is_termux=True
            )
            now = time.monotonic()
            orig_used = now - 90
            s = DummySession("/trim", orig_used, busy=False)
            mgr._sessions = {"/trim": s}

            evicted = await mgr.reap_idle()
            self.assertEqual(evicted, [])
            self.assertEqual(s.trim_calls, 1)
            self.assertTrue(s._trimmed_since_use)
            self.assertEqual(s.last_used, orig_used)

            # Second sweep must not trim again.
            await mgr.reap_idle()
            self.assertEqual(s.trim_calls, 1)

            # Full idle_ttl still evicts the trimmed session.
            s.last_used = now - 350
            evicted = await mgr.reap_idle()
            self.assertEqual(evicted, ["/trim"])
            self.assertTrue(s.killed)

        asyncio.run(run())

    def test_cpu_list_and_big_core_detection(self) -> None:
        self.assertEqual(self.mcp._parse_cpu_list("0-3,6-7"), {0, 1, 2, 3, 6, 7})
        self.assertEqual(self.mcp._requested_threads(("--threads=2",), {}), 2)
        self.assertEqual(self.mcp._requested_threads(("-t", "4"), {}), 4)
        self.assertEqual(self.mcp._requested_threads(("--threads=auto",), {}), 999)
        self.assertEqual(self.mcp._requested_threads((), {"JULIA_NUM_THREADS": "1,1"}), 2)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cpu"
            status = Path(tmp) / "status"
            for i in range(8):
                freq_dir = root / f"cpu{i}" / "cpufreq"
                freq_dir.mkdir(parents=True)
                (freq_dir / "cpuinfo_max_freq").write_text("2200000\n" if i >= 6 else "2000000\n")
            status.write_text("Cpus_allowed_list:\t0-7\n")
            self.assertEqual(self.mcp._detect_big_cores(root, status), [6, 7])

            status.write_text("Cpus_allowed_list:\t0-6\n")
            self.assertEqual(self.mcp._detect_big_cores(root, status), [6])

            for i in range(8):
                (root / f"cpu{i}" / "cpufreq" / "cpuinfo_max_freq").write_text("3000000\n")
            self.assertEqual(self.mcp._detect_big_cores(root, status), [])

    def test_guard_bash_pkg_gc_and_quiet_pkg_hint(self) -> None:
        deny_payload = json.dumps({
            "tool_name": "Bash",
            "tool_input": {"command": "julia -e 'using Pkg; Pkg.gc()'"},
        })
        denied = subprocess.run(
            [sys.executable, "-B", str(GUARD_PATH), "--agent", "claude"],
            input=deny_payload, capture_output=True, text=True, check=True,
        )
        data = json.loads(denied.stdout)
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("--compile=min", data["hookSpecificOutput"]["permissionDecisionReason"])

        allow_payload = json.dumps({
            "tool_name": "Bash",
            "tool_input": {"command": f"julia --compile=min --startup-file=no {QUIET_PKG_PATH} gc"},
        })
        allowed = subprocess.run(
            [sys.executable, "-B", str(GUARD_PATH), "--agent", "claude"],
            input=allow_payload, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(allowed.stdout), {})


class LiveJuliaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mcp = _load_mcp()

    def test_runner_exports_thread_defaults(self) -> None:
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("OPENBLAS_NUM_THREADS", "JULIA_IMAGE_THREADS", "MALLOC_ARENA_MAX")
        }
        proc = subprocess.run(
            [
                "bash",
                str(RUNNER_PATH),
                "--wake-lock",
                "--eval",
                'println(ENV["OPENBLAS_NUM_THREADS"], ",", ENV["JULIA_IMAGE_THREADS"], ",", ENV["MALLOC_ARENA_MAX"])',
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        self.assertEqual(proc.stdout.strip(), "1,1,2")
        self.assertIn("blas_threads=1", proc.stderr)
        self.assertIn("image_threads=1", proc.stderr)
        self.assertIn("malloc_arena=2", proc.stderr)

    def test_runner_big_cores_and_compile_min(self) -> None:
        proc = subprocess.run(
            [
                "bash",
                str(RUNNER_PATH),
                "--big-cores",
                "--compile-min",
                "--wake-lock",
                "--eval",
                'println(match(r"Cpus_allowed_list:\\s*(\\S+)", read("/proc/self/status", String)).captures[1])',
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        self.assertEqual(proc.stdout.strip(), "6-7")
        self.assertIn("cpus=6,7", proc.stderr)

    def test_quiet_pkg_status_compile_min(self) -> None:
        proc = subprocess.run(
            [str(JULIA_BIN), "--compile=min", "--startup-file=no", str(QUIET_PKG_PATH), "status"],
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        self.assertIn("Project deps", proc.stdout)

    def test_shared_daemon_multi_client_and_local_temp(self) -> None:
        has_wake = bool(shutil.which("termux-wake-lock") and shutil.which("termux-wake-unlock"))
        if has_wake:
            subprocess.run(["termux-wake-lock"], check=False, timeout=5)
        try:
            async def run() -> None:
                with tempfile.TemporaryDirectory(prefix="jmcp-d-") as dtmp, \
                     tempfile.TemporaryDirectory(prefix="jmcp-p-") as ptmp:
                    daemon_dir = Path(dtmp)
                    julia_args = ("--threads=1", "--startup-file=no")
                    env_over = {
                        "JULIA_MCP_DAEMON_DIR": str(daemon_dir),
                        "JULIA_MCP_SHARED_DAEMON": "1",
                        "JULIA_MCP_DAEMON_IDLE_TTL": "60",
                        "JULIA_MCP_MAX_SESSIONS": "2",
                    }
                    c1 = self.mcp.SharedDaemonClient(daemon_dir, julia_args, env_overrides=env_over)
                    c2 = self.mcp.SharedDaemonClient(daemon_dir, julia_args, env_overrides=env_over)
                    local_mgr = self.mcp.SessionManager(
                        julia_args=julia_args, max_sessions=2, idle_ttl=0.0, is_termux=True
                    )
                    try:
                        # Client 1 warms project session and sets a marker.
                        r1 = await c1.eval({
                            "env_path": ptmp,
                            "julia_cmd": str(JULIA_BIN),
                            "code": "global SHARED_MARKER = 42; println(getpid())",
                            "timeout": 60.0,
                        })
                        pid1 = r1.strip()
                        self.assertTrue(pid1.isdigit(), r1)

                        # Client 2 reuses the exact same warm Julia process quickly.
                        t0 = time.monotonic()
                        r2 = await c2.eval({
                            "env_path": ptmp,
                            "julia_cmd": str(JULIA_BIN),
                            "code": "println(getpid(), \",\", SHARED_MARKER)",
                            "timeout": 30.0,
                        })
                        dt = time.monotonic() - t0
                        self.assertEqual(r2.strip(), f"{pid1},42")
                        self.assertLess(dt, 2.0)

                        # list_sessions reports the shared session with RSS.
                        listing = await self.mcp.call_julia_list_sessions(local_mgr, daemon=c2)
                        self.assertIn("(shared)", listing)
                        self.assertIn("rss=", listing)
                        shared = await c2.list_sessions()
                        self.assertEqual(len(shared), 1)
                        self.assertGreater(shared[0]["rss_mib"], 0.0)

                        # session_context.py reports the running shared daemon.
                        (Path(ptmp) / "Project.toml").write_text("[deps]\n", encoding="utf-8")
                        ctx_env = dict(os.environ, JULIA_MCP_DAEMON_DIR=str(daemon_dir))
                        ctx_proc = subprocess.run(
                            [sys.executable, "-B", str(SESSION_CTX_PATH), "--agent", "agy"],
                            input=json.dumps({"cwd": ptmp}),
                            env=ctx_env, capture_output=True, text=True, check=True,
                        )
                        ctx_text = json.loads(ctx_proc.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
                        self.assertIn("Shared daemon: 1 warm session", ctx_text)

                        # Local temp session (env_path=None) stays outside shared daemon.
                        temp_out = await self.mcp.call_julia_eval(
                            local_mgr,
                            {"env_path": None, "julia_cmd": str(JULIA_BIN), "code": "println(getpid())", "timeout": 60.0},
                        )
                        temp_pid = temp_out.strip()
                        self.assertTrue(temp_pid.isdigit(), temp_out)
                        self.assertNotEqual(temp_pid, pid1)
                        self.assertEqual(len(await c1.list_sessions()), 1)

                        # Client 2 restarting the shared session forces a new Julia PID.
                        restart_msg = await c2.restart({"env_path": ptmp})
                        self.assertIn("Restarted Julia session", restart_msg)
                        r3 = await c1.eval({
                            "env_path": ptmp,
                            "julia_cmd": str(JULIA_BIN),
                            "code": "println(getpid())",
                            "timeout": 60.0,
                        })
                        pid3 = r3.strip()
                        self.assertTrue(pid3.isdigit(), r3)
                        self.assertNotEqual(pid3, pid1)
                    finally:
                        await local_mgr.shutdown()
                        await c1.shutdown()
                        self.assertFalse(c1.sock_path.exists())

            asyncio.run(run())
        finally:
            if has_wake:
                subprocess.run(["termux-wake-unlock"], check=False, timeout=5)

    def test_mcp_live_opt_env_sigint_rss_and_sigkill(self) -> None:
        has_wake = bool(shutil.which("termux-wake-lock") and shutil.which("termux-wake-unlock"))
        if has_wake:
            subprocess.run(["termux-wake-lock"], check=False, timeout=5)
        try:
            async def run() -> None:
                old_openblas = os.environ.pop("OPENBLAS_NUM_THREADS", None)
                old_image = os.environ.pop("JULIA_IMAGE_THREADS", None)
                old_arena = os.environ.pop("MALLOC_ARENA_MAX", None)
                mgr = self.mcp.SessionManager(
                    julia_args=("--threads=1", "--startup-file=no"),
                    max_sessions=2,
                    idle_ttl=900.0,
                    idle_trim_ttl=120.0,
                    trim_rss_mib=1.0,
                    sigint_grace=5.0,
                    heap_size_hint="1200M",
                    opt_level="1",
                    big_cores=True,
                    is_termux=True,
                )
                try:
                    with tempfile.TemporaryDirectory() as tmp:
                        session = await mgr.get_or_create(tmp, julia_cmd=str(JULIA_BIN))
                        info = await session.execute(
                            'println(getpid(), ",", Base.JLOptions().opt_level, ",", '
                            'Int(Base.JLOptions().heap_size_hint ÷ (1024^2)), ",", '
                            'get(ENV, "OPENBLAS_NUM_THREADS", ""), ",", '
                            'get(ENV, "JULIA_IMAGE_THREADS", ""), ",", '
                            'get(ENV, "MALLOC_ARENA_MAX", ""), ",", '
                            'match(r"Cpus_allowed_list:\\s*(\\S+)", read("/proc/self/status", String)).captures[1])',
                            timeout=60.0,
                        )
                        pid_s, opt_s, heap_s, blas_s, img_s, arena_s, mask_s = info.strip().split(",")
                        self.assertEqual(opt_s, "1")
                        self.assertEqual(heap_s, "1200")
                        self.assertEqual(blas_s, "1")
                        self.assertEqual(img_s, "1")
                        self.assertEqual(arena_s, "2")
                        self.assertEqual(mask_s, "6-7")

                        # High-watermark auto-trim fires automatically after execute().
                        self.assertTrue(session._trimmed_since_use)

                        # Allocate and release ~80 MiB, then run idle trim_memory().
                        await session.execute(
                            "let buf = [fill(1.0, 1_310_720) for _ in 1:8]; println(length(buf)); end",
                            timeout=30.0,
                        )
                        rss_before, rss_after = await session.trim_memory()
                        self.assertIsNotNone(rss_before)
                        self.assertIsNotNone(rss_after)
                        self.assertTrue(session.is_alive())
                        self.assertTrue(session._trimmed_since_use)

                        listing = await self.mcp.call_julia_list_sessions(mgr)
                        self.assertIn("rss=", listing)
                        self.assertIn("idle=", listing)
                        listed = mgr.list_sessions()
                        self.assertEqual(len(listed), 1)
                        self.assertGreater(listed[0]["rss_mib"], 0.0)
                        self.assertGreaterEqual(listed[0]["idle_s"], 0.0)

                        # SIGINT soft timeout preserves the warm Julia process.
                        interrupted = await session.execute("sleep(30)", timeout=1.5)
                        self.assertIn("SIGINT", interrupted)
                        self.assertIn("warm session preserved", interrupted)
                        self.assertTrue(session.is_alive())
                        after = await session.execute(
                            'println(getpid(), ",", 1 + 1)', timeout=30.0
                        )
                        self.assertEqual(after.strip(), f"{pid_s},2")

                        # SIGKILL reports probable Android LMK / OOM kill.
                        assert session.process is not None

                        async def kill_soon() -> None:
                            await asyncio.sleep(0.5)
                            os.kill(session.process.pid, signal.SIGKILL)

                        killer = asyncio.create_task(kill_soon())
                        with self.assertRaises(RuntimeError) as ctx:
                            await session.execute("sleep(30)", timeout=15.0)
                        await killer
                        msg = str(ctx.exception)
                        self.assertIn("SIGKILL", msg)
                        self.assertIn("returncode=-9", msg)
                        self.assertIn("OOM", msg)
                finally:
                    await mgr.shutdown()
                    if old_openblas is not None:
                        os.environ["OPENBLAS_NUM_THREADS"] = old_openblas
                    if old_image is not None:
                        os.environ["JULIA_IMAGE_THREADS"] = old_image
                    if old_arena is not None:
                        os.environ["MALLOC_ARENA_MAX"] = old_arena

            asyncio.run(run())
        finally:
            if has_wake:
                subprocess.run(["termux-wake-unlock"], check=False, timeout=5)


if __name__ == "__main__":
    unittest.main()
