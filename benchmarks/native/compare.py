"""Cold-gate for synthetic fits with existing caches and controlled CPU affinity."""
import argparse
from contextlib import contextmanager
import csv
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time

root = Path(__file__).resolve().parents[2]
julia = Path.home() / ".local/bin/julia"


@contextmanager
def awake():
    """Share Termux's single wake lock with julia-sciml-run, jwarm, and Julia MCP."""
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


def run(group, cases, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{group}.csv"
    with csv_path.open("w", newline="") as file, tempfile.TemporaryDirectory() as tmp:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow("run,mode,julia,threads,mask,launch_s,warm_s,peak_mib,max_abs_diff".split(","))
        reference = None
        total = len(cases)
        for i, (mode, threads, mask) in enumerate(cases, 1):
            output = Path(tmp) / str(i)
            project = "benchmarks/native" if mode == "native" else "benchmarks"
            cmd = [
                "taskset", "-c", mask, str(julia), "--startup-file=no",
                "--compiled-modules=existing", f"--project={project}",
                f"--threads={threads}",
            ]
            if mode == "O1":
                cmd.append("-O1")
            cmd.extend(["benchmarks/native/measure.jl", mode, str(output)])
            env = dict(os.environ, OPENBLAS_NUM_THREADS="1", JULIA_IMAGE_THREADS="1")
            start = time.monotonic()
            with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, text=True) as proc:
                ready = proc.stdout.readline().split()
                first = time.monotonic() - start
                rest = proc.stdout.read().split()
                if proc.wait() or not ready or ready[0] != "ready":
                    raise RuntimeError((group, i, mode, threads, mask))
            warm, peak, masks = rest
            if int(ready[2]) != threads or masks.split(";") != [mask] * threads:
                raise RuntimeError((ready, masks))
            values = struct.unpack("=256d", output.read_bytes())
            if reference is None:
                reference = values
            diff = max(abs(a - b) for a, b in zip(values, reference))
            if not diff <= 1e-8:
                raise ValueError(diff)
            writer.writerow([i, mode, ready[1], threads, mask, first, warm, peak, diff])
            file.flush()
            print(f"[{group} {i}/{total}] mode={mode} t={threads} mask={mask} "
                  f"launch={first:.2f}s warm={float(warm)*1000:.0f}ms "
                  f"rss={float(peak):.0f}MiB diff={diff:.1e}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launch-only", action="store_true")
    parser.add_argument("--affinity-only", action="store_true")
    parser.add_argument("--repeats", type=int, default=None,
                        help="repeats per configuration (default: 3 launch, 2 affinity)")
    parser.add_argument("--out-dir", type=Path, default=root / "logs")
    args = parser.parse_args()
    if args.launch_only and args.affinity_only:
        parser.error("Choose at most one of --launch-only or --affinity-only")
    if args.repeats is not None and args.repeats < 1:
        parser.error("--repeats must be >= 1")

    os.chdir(root)
    out_dir = args.out_dir if args.out_dir.is_absolute() else (root / args.out_dir)
    launch_reps = args.repeats if args.repeats is not None else 3
    affinity_reps = args.repeats if args.repeats is not None else 2

    modes = ["stock", "O1", "native"]
    launches = [
        (mode, 2, "0-7")
        for i in range(launch_reps)
        for mode in (modes[i % 3:] + modes[:i % 3])
    ]
    pairs = [(n, mask) for n in (1, 2, 4, 8) for mask in ("0-7", "6-7")]
    affinity = [
        ("native", n, mask)
        for i in range(affinity_reps)
        for n, mask in (pairs if i % 2 == 0 else pairs[::-1])
    ]

    with awake():
        if not args.affinity_only:
            run("native-launch", launches, out_dir)
        if not args.launch_only:
            run("native-affinity", affinity, out_dir)


if __name__ == "__main__":
    main()
