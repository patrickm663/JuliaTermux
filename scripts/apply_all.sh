#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

VERIFY=0
for arg in "$@"; do
  case "$arg" in
    --verify) VERIFY=1 ;;
    -h|--help)
      echo "Usage: scripts/apply_all.sh [--verify]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

HAS_AGENTS=0
if [[ -d "$HOME/.agents/.git" ]]; then
  HAS_AGENTS=1
fi

echo "==> Applying host launcher defaults"
python3 -B launcher/configure.py apply

if [[ "$HAS_AGENTS" -eq 1 ]]; then
  echo "==> Applying ~/.agents patches"
  python3 -B scripts/apply_agent_skills.py apply
else
  echo "==> Skipping ~/.agents patches (~/.agents git repo not present)"
fi

echo "==> Running doctor"
python3 -B scripts/doctor.py

if [[ "$VERIFY" -eq 1 ]]; then
  mkdir -p logs
  echo "==> Verifying host launcher (launcher/verify.sh)"
  bash launcher/verify.sh > logs/verify-all.log 2>&1
  tail -n 10 logs/verify-all.log

  echo "==> Running LuxLib patcher tests"
  python3 -B -m unittest discover -s luxlib -p 'test_*.py' -v > logs/test-luxlib.log 2>&1
  tail -n 5 logs/test-luxlib.log

  echo "==> Running new_project scaffolder tests"
  python3 -B -m unittest -v scripts/test_new_project.py > logs/test-new-project.log 2>&1
  tail -n 5 logs/test-new-project.log

  if command -v zig >/dev/null 2>&1 || [[ -x "$HOME/.zvm/bin/zig" ]]; then
    echo "==> Running optional Zig shim tests"
    python3 -B -m unittest discover -s shim -p 'test_*.py' -v > logs/test-shim.log 2>&1
    tail -n 5 logs/test-shim.log

    echo "==> Running optional Zig tools tests"
    python3 -B -m unittest discover -s zig -p 'test_*.py' -v > logs/test-zig-tools.log 2>&1
    tail -n 5 logs/test-zig-tools.log
  fi

  if [[ "$HAS_AGENTS" -eq 1 ]]; then
    echo "==> Verifying ~/.agents patch round-trip"
    python3 -B scripts/apply_agent_skills.py verify

    echo "==> Running agent-skills patch tests"
    python3 -B -m unittest -v scripts/test_agent_skills_patches.py > logs/test-agent-skills.log 2>&1
    tail -n 10 logs/test-agent-skills.log
  fi
fi

echo "==> Done"
