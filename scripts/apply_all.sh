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

echo "==> Applying host launcher defaults"
python3 -B configure.py apply

echo "==> Applying ~/.agents patches"
python3 -B scripts/apply_agent_skills.py apply

echo "==> Running doctor"
python3 -B scripts/doctor.py

if [[ "$VERIFY" -eq 1 ]]; then
  mkdir -p logs
  echo "==> Verifying host launcher (verify.sh)"
  bash verify.sh > logs/verify-all.log 2>&1
  tail -n 10 logs/verify-all.log

  echo "==> Verifying ~/.agents patch round-trip"
  python3 -B scripts/apply_agent_skills.py verify

  echo "==> Running LuxLib patcher tests"
  python3 -B -m unittest -v test_luxlib > logs/test-luxlib.log 2>&1
  tail -n 5 logs/test-luxlib.log

  echo "==> Running agent-skills patch tests"
  python3 -B -m unittest -v scripts/test_agent_skills_patches.py > logs/test-agent-skills.log 2>&1
  tail -n 10 logs/test-agent-skills.log
fi

echo "==> Done"
