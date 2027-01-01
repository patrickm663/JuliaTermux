"""Check an already running jwarm worker, leaving its lifecycle to the caller."""
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
cli = root / "scripts" / "jwarm"


def call(*args, cwd=None, expected=0):
    result = subprocess.run([cli, "--project", root / "benchmarks", *args], capture_output=True, text=True,
                            cwd=cwd, timeout=90)
    assert result.returncode == expected, result
    return result


status = call("status").stdout
pid = status.split("pid=")[1].split()[0]
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    (folder / "helper.jl").write_text('marker = "included"\n')
    script = folder / "test job.jl"
    script.write_text('''include("helper.jl")
@assert realpath(pwd()) == realpath(@__DIR__)
@assert PROGRAM_FILE == @__FILE__
@assert ARGS == ["one two", "", "λ"]
println(getpid(), " ", marker)
println(stderr, "diagnostic")
''')
    result = call("run", script.name, "one two", "", "λ", cwd=tmp)
    assert result.stdout == f"{pid} included\n" and result.stderr == "diagnostic\n", result
failure = call("-e", 'error("deliberate test failure")', expected=1)
assert "deliberate test failure" in failure.stderr
assert call("-e", '''@assert !isdefined(@__MODULE__, :marker)
@assert isempty(ARGS) && isempty(PROGRAM_FILE)
println(pwd())''').stdout.strip() == str(Path.cwd())

times = []
for _ in range(5):
    start = time.monotonic()
    result = call("-e", 'println(getpid(), " ", length(DecayLab.check()))')
    times.append(time.monotonic() - start)
    assert result.stdout == f"{pid} 256\n", result
assert call("status").stdout == status
print(status.strip(), "checked synthetic batches, client elapsed seconds", times,
      "median", statistics.median(times))
