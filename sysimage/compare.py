"""Compare checked synthetic fits in fresh stock and custom Julia processes."""
import csv
import os
from pathlib import Path
import statistics
import struct
import subprocess
import tempfile
import time

root = Path(__file__).resolve().parents[1]
os.chdir(root)
julia = Path.home()/".local/bin/julia"
image = root/"build/sciml.so"
if not image.is_file():
    raise SystemExit("Build the image with bash sysimage/build.sh first")
logs = root/"logs"
logs.mkdir(exist_ok=True)
env = dict(os.environ, JULIA_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
rows = []
reference = None
subprocess.run(["termux-wake-lock"], check=True)
try:
    with tempfile.TemporaryDirectory() as tmp:
        for index, mode in enumerate(["stock","image","image","stock","stock","image"], 1):
            output = Path(tmp)/f"fits-{index}"
            cmd = [julia, "--startup-file=no", "--project=."]
            if mode == "image":
                cmd.append(f"-J{image}")
            cmd.extend(["sysimage/measure.jl", output])
            log = logs/f"compare-{index}.log"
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
with (logs/"image-comparison.csv").open("w", newline="") as file:
    writer = csv.writer(file)
    writer.writerow("run,mode,julia,threads,launch_to_result_s,median_repeat_s,peak_mib,max_abs_diff".split(","))
    writer.writerows(rows)
for mode in ("stock", "image"):
    print(mode, "median seconds to first checked batch",
          statistics.median(row[4] for row in rows if row[1] == mode))
