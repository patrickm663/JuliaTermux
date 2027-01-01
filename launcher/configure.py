"""Apply or undo just the Termux defaults, preserving the installed version."""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

block = Path(__file__).with_name("defaults.sh").read_text()
assert sys.argv[1:] in (["apply"], ["undo"])

BLOCK_RE = re.compile(
    r"(?<=unset LD_PRELOAD LD_LIBRARY_PATH\n)"
    r"(?:# Termux defaults\..*?\n)?"
    r"(?=export JULIA_SSL_CA_ROOTS_PATH=)",
    re.DOTALL,
)

changes = []
wrapper_path = Path.home() / ".local/bin/julia"
if not wrapper_path.is_file():
    raise SystemExit(
        f"Julia wrapper not found at {wrapper_path}. Run ./launcher/update-julia.sh first."
    )

for name, shell in [("update-julia.sh", "bash"), (".local/bin/julia", "sh")]:
    path = Path.home() / name
    if not path.is_file():
        print(f"Skipping absent {path}")
        continue
    content = path.read_text()
    snippet = block.replace("$", r"\$") if shell == "bash" else block
    if len(BLOCK_RE.findall(content)) != 1:
        raise SystemExit(f"Unexpected wrapper in {path}")
    if sys.argv[1] == "apply":
        new = BLOCK_RE.sub(lambda _: snippet, content, count=1)
    else:
        new = BLOCK_RE.sub("", content, count=1)
    if new == content:
        continue
    subprocess.run([shell, "-n"], input=new, text=True, check=True)
    changes.append((path, new))

for path, new in changes:
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        f.write(new)
    os.chmod(f.name, path.stat().st_mode & 0o777)
    os.replace(f.name, path)
    print("Updated", path)
