"""Compare checked synthetic fits in fresh Julia processes with optional startup settings."""
import argparse
import csv
import os
from pathlib import Path
import statistics
import struct
import subprocess
import tempfile
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--opt-level", action="store_true",
                    help="compare stock Julia with -O1 using existing caches only")
opt = parser.parse_args().opt_level
variant = "O1" if opt else "image"
prefix = "opt" if opt else "compare"
report = "opt-comparison.csv" if opt else "image-comparison.csv"

root = Path(__file__).resolve().parents[1]
os.chdir(root)
julia = Path.home()/".local/bin/julia"
image = root/"build/sciml.so"
if not opt and not image.is_file():
    raise SystemExit("Build the image with bash sysimage/build.sh first")
logs = root/"logs"
logs.mkdir(exist_ok=True)
env = dict(os.environ, JULIA_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
rows = []
reference = None
subprocess.run(["termux-wake-lock"], check=True)
try:
    with tempfile.TemporaryDirectory() as tmp:
        for index, mode in enumerate(["stock", variant, variant, "stock", "stock", variant], 1):
            output = Path(tmp)/f"fits-{index}"
            cmd = [julia, "--startup-file=no", "--project=."]
            if opt:
                cmd.insert(1, "--compiled-modules=existing")
                if mode == variant:
                    cmd.append("-O1")
            elif mode == "image":
                cmd.append(f"-J{image}")
            cmd.extend(["sysimage/measure.jl", output])
            log = logs/f"{prefix}-{index}.log"
            with log.open("w") as err:
                start = time.monotonic()
                with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE,
                                      stderr=err, text=True) as proc:
                    line = proc.stdout.readline()
                    first = time.monotonic() - start
                    rest = proc.stdout.read()
                    if proc.wait() or not line.startswith("ready "):
                        raise SystemExit(f"{mode} failed, see {log}")
            _, version, threads = line.split()
            repeated, peak = map(float, rest.split())
            values = struct.unpack("=256d", output.read_bytes())
            if reference is None:
                reference = values
            diff = max(abs(a-b) for a,b in zip(values,reference))
            if diff > 1e-8 or threads != "2":
                raise SystemExit(f"Unexpected fit difference {diff} or thread count {threads}")
            rows.append([index, mode, version, threads, first, repeated, peak, diff])
            print(f"{index} {mode} first {first:.3f}s, warm {repeated:.3f}s", flush=True)
finally:
    subprocess.run(["termux-wake-unlock"], check=True)
with (logs/report).open("w", newline="") as file:
    writer = csv.writer(file)
    writer.writerow("run,mode,julia,threads,launch_to_result_s,median_repeat_s,peak_mib,max_abs_diff".split(","))
    writer.writerows(rows)
for mode in ("stock", variant):
    print(mode, "median seconds to first checked batch",
          statistics.median(row[4] for row in rows if row[1] == mode))
