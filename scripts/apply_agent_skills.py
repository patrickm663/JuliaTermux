#!/usr/bin/env python3
"""Inspect, apply, undo, or round-trip verify JuliaTermux patches for ~/.agents."""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches" / "agent-skills"
DEFAULT_TARGET = Path.home() / ".agents"


def list_patches() -> list[Path]:
    patches = sorted(PATCH_DIR.glob("*.patch"))
    if not patches:
        raise SystemExit(f"No patches found in {PATCH_DIR}")
    return patches


def parse_patch_paths(patch_path: Path) -> list[str]:
    paths: list[str] = []
    for line in patch_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^diff --git a/(.+?) b/(.+?)$", line)
        if match:
            rel = match.group(2)
            if rel not in paths:
                paths.append(rel)
    return paths


def git_apply(target: Path, patch_path: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(target), "apply", *extra, str(patch_path)],
        capture_output=True,
        text=True,
        check=False,
    )


def patch_status(target: Path, patch_path: Path) -> str:
    if git_apply(target, patch_path, "--reverse", "--check").returncode == 0:
        return "applied"
    if git_apply(target, patch_path, "--check").returncode == 0:
        return "not applied"
    return "conflict"


def run_checks(target: Path, sync: bool) -> None:
    mcp_server = target / "julia-sciml" / "scripts" / "julia_mcp_server.py"
    runner = target / "skills" / "sciml-termux-workbench" / "scripts" / "julia-sciml-run.sh"
    if mcp_server.is_file():
        subprocess.run(
            [sys.executable, "-B", "-m", "py_compile", str(mcp_server)],
            check=True,
        )
    if runner.is_file():
        subprocess.run(["bash", "-n", str(runner)], check=True)
    skills_tool = target / "tools" / "skills.py"
    if skills_tool.is_file():
        subprocess.run([sys.executable, "-B", str(skills_tool), "check"], check=True)
        subprocess.run([sys.executable, "-B", str(skills_tool), "readme", "--check"], check=True)
    sync_script = target / "sync-skills.sh"
    if sync and sync_script.is_file():
        subprocess.run(["bash", str(sync_script)], check=True)


def cmd_status(target: Path, patches: list[Path]) -> int:
    had_conflict = False
    for patch in patches:
        state = patch_status(target, patch)
        print(f"{state:11s} {patch.name}")
        if state == "conflict":
            had_conflict = True
    return 1 if had_conflict else 0


def cmd_apply(target: Path, patches: list[Path], sync: bool) -> int:
    applied_any = False
    for patch in patches:
        state = patch_status(target, patch)
        if state == "applied":
            print(f"already applied: {patch.name}")
            continue
        if state == "conflict":
            res = git_apply(target, patch, "--check")
            print(f"conflict: {patch.name}\n{res.stderr}", file=sys.stderr)
            return 1
        res = git_apply(target, patch)
        if res.returncode != 0:
            print(f"failed to apply {patch.name}:\n{res.stderr}", file=sys.stderr)
            return 1
        print(f"applied: {patch.name}")
        applied_any = True
    if applied_any:
        run_checks(target, sync=sync)
    return 0


def cmd_undo(target: Path, patches: list[Path]) -> int:
    for patch in reversed(patches):
        state = patch_status(target, patch)
        if state == "not applied":
            print(f"not applied: {patch.name}")
            continue
        if state == "conflict":
            res = git_apply(target, patch, "--reverse", "--check")
            print(f"conflict reversing {patch.name}:\n{res.stderr}", file=sys.stderr)
            return 1
        res = git_apply(target, patch, "--reverse")
        if res.returncode != 0:
            print(f"failed to reverse {patch.name}:\n{res.stderr}", file=sys.stderr)
            return 1
        print(f"reversed: {patch.name}")
    return 0


def cmd_verify(target: Path, patches: list[Path]) -> int:
    all_paths: list[str] = []
    for patch in patches:
        for rel in parse_patch_paths(patch):
            if rel not in all_paths:
                all_paths.append(rel)
    if not all_paths:
        print("No target file paths found in patches.", file=sys.stderr)
        return 1

    originals: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="verify-agent-skills-") as tmp:
        scratch = Path(tmp) / "repo"
        scratch.mkdir()
        subprocess.run(["git", "init", "-q", str(scratch)], check=True)
        for rel in all_paths:
            src = target / rel
            if not src.is_file():
                print(f"Missing target file: {src}", file=sys.stderr)
                return 1
            dst = scratch / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            data = src.read_bytes()
            dst.write_bytes(data)
            shutil.copymode(src, dst)
            originals[rel] = data

        states = {patch.name: patch_status(scratch, patch) for patch in patches}
        if "conflict" in states.values():
            for name, state in states.items():
                print(f"{state:11s} {name}", file=sys.stderr)
            return 1

        # If patches are currently applied, round-trip undo -> apply; else apply -> undo.
        if all(state == "applied" for state in states.values()):
            for patch in reversed(patches):
                res = git_apply(scratch, patch, "--reverse")
                assert res.returncode == 0, res.stderr
                assert patch_status(scratch, patch) == "not applied", patch.name
            for patch in patches:
                res = git_apply(scratch, patch)
                assert res.returncode == 0, res.stderr
                assert patch_status(scratch, patch) == "applied", patch.name
        else:
            for patch in patches:
                if patch_status(scratch, patch) == "not applied":
                    res = git_apply(scratch, patch)
                    assert res.returncode == 0, res.stderr
                    assert patch_status(scratch, patch) == "applied", patch.name
            for patch in reversed(patches):
                res = git_apply(scratch, patch, "--reverse")
                assert res.returncode == 0, res.stderr
                assert patch_status(scratch, patch) == "not applied", patch.name

        for rel, expected in originals.items():
            actual = (scratch / rel).read_bytes()
            if actual != expected:
                print(f"Round-trip mismatch for {rel}", file=sys.stderr)
                return 1

    print(f"OK: {len(patches)} patch(es) verified byte-for-byte across {len(all_paths)} file(s).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "apply", "undo", "verify"))
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--no-sync", action="store_true", help="skip sync-skills.sh after apply")
    args = parser.parse_args()

    target = args.target.expanduser().resolve()
    patches = list_patches()
    if args.action == "status":
        return cmd_status(target, patches)
    if args.action == "apply":
        return cmd_apply(target, patches, sync=not args.no_sync)
    if args.action == "undo":
        return cmd_undo(target, patches)
    return cmd_verify(target, patches)


if __name__ == "__main__":
    raise SystemExit(main())
