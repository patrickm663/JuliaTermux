#!/usr/bin/env python3
"""Compare MALLOC_ARENA_MAX, --gcthreads, and malloc_trim(0) on Termux."""
from __future__ import annotations

from contextlib import contextmanager
import csv
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
JULIA = Path.home() / ".local" / "bin" / "julia"
HEADER = [
    "config", "repeat", "elapsed_s", "gc_s", "gc_pct", "peak_mib",
    "rss_before_gc_mib", "rss_after_gc_mib", "rss_after_trim_mib",
    "trim_reclaimed_mib", "nmark", "nsweep", "arena_max",
]
CONFIGS = [
    ("baseline", None, None),
    ("arena2_auto", "2", None),
    ("arena2_gc2_0", "2", "2,0"),
    ("arena2_gc2_1", "2", "2,1"),
    ("arena2_gc1_0", "2", "1,0"),
]


@contextmanager
def awake():
    if not (shutil.which("termux-wake-lock") and shutil.which("termux-wake-unlock")):
        yield
        return
    directory = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()) / "termux-wake-lock.pids"
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / str(os.getpid())
    marker.touch()
    try:
        subprocess.run(["termux-wake-lock"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False, timeout=5)
        yield
    finally:
        marker.unlink(missing_ok=True)
        live = False
        for entry in list(directory.iterdir()):
            if entry.name.isdecimal():
                if Path("/proc", entry.name).exists():
                    live = True
                else:
                    entry.unlink(missing_ok=True)
        if not live:
            subprocess.run(["termux-wake-unlock"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False, timeout=5)


def main() -> int:
    os.chdir(ROOT)
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    out_csv = logs / "gc-comparison.csv"
    rows: list[list[str]] = []
    schedule = [
        (rep, cfg)
        for rep in range(1, 3)
        for cfg in (CONFIGS if rep % 2 == 1 else list(reversed(CONFIGS)))
    ]

    with awake(), out_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(HEADER)
        for idx, (rep, (name, arena, gcthreads)) in enumerate(schedule, 1):
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("MALLOC_ARENA_MAX", "JULIA_GC_THREADS")
            }
            env["OPENBLAS_NUM_THREADS"] = "1"
            env["JULIA_IMAGE_THREADS"] = "1"
            env["JULIA_NUM_THREADS"] = "2"
            if arena is not None:
                env["MALLOC_ARENA_MAX"] = arena
            cmd = [
                str(JULIA),
                "--startup-file=no",
                "--compiled-modules=existing",
                "--project=benchmarks/native",
                "--threads=2",
                "--heap-size-hint=1500M",
            ]
            if gcthreads is not None:
                cmd.append(f"--gcthreads={gcthreads}")
            cmd.extend(["benchmarks/gc_bench.jl", name, str(rep)])
            proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=180, check=False)
            if proc.returncode != 0:
                print(f"FAILED {name} rep={rep}: {proc.stderr}", flush=True)
                return 1
            line = proc.stdout.strip().splitlines()[-1]
            parts = line.split(",")
            writer.writerow(parts)
            fh.flush()
            rows.append(parts)
            print(
                f"[{idx}/{len(schedule)}] {name:12s} rep={rep} "
                f"elapsed={float(parts[2]):.2f}s gc={float(parts[4]):.1f}% "
                f"peak={float(parts[5]):.0f}MiB trim={float(parts[7]):.0f}->{float(parts[8]):.0f}MiB "
                f"(reclaimed {float(parts[9]):.0f}MiB)",
                flush=True,
            )

    print("\n--- Median Summary ---")
    print("config,elapsed_s,gc_pct,peak_mib,rss_after_gc_mib,rss_after_trim_mib,trim_reclaimed_mib")
    for name, _, _ in CONFIGS:
        subset = [r for r in rows if r[0] == name]
        med = lambda col: statistics.median(float(r[col]) for r in subset)
        print(
            f"{name},{med(2):.3f},{med(4):.1f},{med(5):.1f},"
            f"{med(7):.1f},{med(8):.1f},{med(9):.1f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
